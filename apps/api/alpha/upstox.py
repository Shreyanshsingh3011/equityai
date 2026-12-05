"""Read-only Upstox adapter. All access is internal development; no order API exists."""

import calendar, gzip, hashlib, json, math, os, re, time
from datetime import datetime, date, timedelta, timezone
from functools import lru_cache
from urllib.parse import quote
import httpx
from .data import Dataset
from .store import db, ProviderCredential, now
from .security import decrypt

BASE = "https://api.upstox.com"
INSTRUMENTS = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"


def period_end(value):
    parsed = datetime.strptime(value, "%b %Y")
    return f"{parsed.year}-{parsed.month:02d}-{calendar.monthrange(parsed.year,parsed.month)[1]:02d}"


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Provider returned a non-finite observation")
    return number


class UpstoxClient:
    def __init__(self, token, transport=None):
        self.client = httpx.Client(
            base_url=BASE,
            headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
            timeout=20,
            transport=transport,
            follow_redirects=False,
        )
        self.last_request = 0

    def close(self):
        self.client.close()

    def get(self, path, params=None):
        # Conservative pacing, bounded retries. HTTP response bodies/tokens are not logged.
        for attempt in range(3):
            wait = 0.35 - (time.monotonic() - self.last_request)
            if wait > 0:
                time.sleep(wait)
            response = self.client.get(path, params=params)
            self.last_request = time.monotonic()
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < 2:
                    time.sleep(2**attempt)
                    continue
            if response.status_code in (401, 403):
                raise ValueError(
                    "Upstox token is invalid, expired or lacks this data entitlement"
                )
            if response.status_code != 200:
                raise ValueError(f"Upstox returned HTTP {response.status_code}")
            data = response.json()
            if data.get("status") != "success":
                raise ValueError("Upstox did not return a successful data response")
            return data["data"]
        raise ValueError("Upstox request retries exhausted")


@lru_cache(maxsize=1)
def instrument_master():
    with httpx.Client(timeout=45, follow_redirects=False) as client:
        response = client.get(INSTRUMENTS)
        response.raise_for_status()
    raw = gzip.decompress(response.content)
    if len(raw) > 100_000_000:
        raise ValueError("Instrument master exceeds safe size")
    return {
        r["trading_symbol"]: r
        for r in json.loads(raw)
        if r.get("segment") == "NSE_EQ"
        and r.get("instrument_type") == "EQ"
        and r.get("isin")
    }


def provider_token():
    configured = os.getenv("UPSTOX_ACCESS_TOKEN")
    if configured:
        return configured
    with db() as s:
        row = s.get(ProviderCredential, "upstox")
        if not row:
            raise ValueError("Connect an Upstox development token first")
        return decrypt(row.encrypted_secret)


def normalize(
    instrument, profile, income, balance, cash, ownership, candles, retrieved_at
):
    """Convert documented crore units to INR millions; preserve unknown line items as missing.

    Upstox statement samples do not provide original publication timestamps. Availability
    is conservatively the retrieval time, so history cannot leak into earlier backtests.
    """
    records = {}

    def set_value(period, key, value, scale=10):
        end = period_end(period)
        record = records.setdefault(
            end,
            {
                "period_end": end,
                "year": int(end[:4]),
                "published_at": retrieved_at,
                "basis": "annual_consolidated_as_retrieved",
                "source_id": "upstox",
                "availability_policy": "retrieved_at_without_original_publication",
            },
        )
        if value is not None:
            record[key] = finite(value) * scale

    for block in income.get("income_statement", []):
        key = {
            "revenue": "revenue",
            "operating_profit": "ebitda",
            "operating profit": "ebitda",
            "net_profit": "net_income",
            "net profit": "net_income",
        }.get(block.get("category", "").lower())
        if key:
            for h in block.get("history", []):
                set_value(h["period"], key, h.get("value"))
    mappings = {
        "revenue from operations": "revenue",
        "total revenue": "revenue",
        "ebitda": "ebitda",
        "ebit": "ebit",
        "profit before tax": "pretax",
        "profit after tax": "net_income",
        "total assets": "assets",
        "shareholders funds": "equity",
        "total equity": "equity",
        "current assets": "current_assets",
        "current liabilities": "current_liabilities",
        "inventories": "inventory",
        "trade receivables": "receivables",
        "trade payables": "payables",
        "cash and cash equivalents": "cash",
        "total debt": "debt",
        "finance costs": "interest",
        "intangible assets": "intangibles",
        "cash flow from operations": "cfo",
        "purchase of property plant and equipment": "capex",
        "capital expenditure": "capex",
        "dividend paid": "dividends",
    }
    for source in (income, balance, cash):
        if source.get("units_in", "crore").lower() not in ("crore", "crores"):
            raise ValueError("Unsupported provider financial units")
        for line in source.get("full_statement", []):
            key = mappings.get(
                re.sub(r"[^a-z0-9 ]", "", line.get("particular", "").lower()).strip()
            )
            if key:
                for h in line.get("history", []):
                    value = h.get("value")
                    if value is not None:
                        set_value(
                            h["period"],
                            key,
                            (
                                abs(finite(value))
                                if key in ("capex", "dividends")
                                else value
                            ),
                        )
    for h in balance.get("history", []):
        if "total_asset" in h:
            set_value(h["period"], "assets", h["total_asset"])
        if "total_asset" in h and "total_liability" in h:
            set_value(
                h["period"],
                "equity",
                finite(h["total_asset"]) - finite(h["total_liability"]),
            )
    for block in cash.get("cash_flow", []):
        if block.get("category") == "operating":
            for h in block.get("history", []):
                set_value(h["period"], "cfo", h.get("value"))
    for f in records.values():
        if "cfo" in f and "capex" in f:
            f["fcf"] = f["cfo"] - f["capex"]
        if all(k in f for k in ("equity", "debt", "cash")):
            f["invested_capital"] = f["equity"] + f["debt"] - f["cash"]
        if all(k in f for k in ("assets", "current_liabilities")):
            f["capital_employed"] = f["assets"] - f["current_liabilities"]
        if all(k in f for k in ("net_income", "pretax", "ebit")) and f["pretax"] > 0:
            tax = 1 - f["net_income"] / f["pretax"]
            if 0 <= tax <= 1:
                f["nopat"] = f["ebit"] * (1 - tax)
    own = {}
    for block in ownership:
        key = {
            "promoters": "promoter",
            "fii": "fii",
            "other_dii": "dii_ex_mf",
            "mutual_funds": "mf",
            "public": "public",
        }.get(block.get("category"))
        if key:
            for h in block.get("history", []):
                end = period_end(h["period"])
                row = own.setdefault(
                    end,
                    {
                        "period_end": end,
                        "published_at": retrieved_at,
                        "source_id": "upstox",
                    },
                )
                row[key] = finite(h["value"])
    for o in own.values():
        if "dii_ex_mf" in o and "mf" in o:
            o["dii"] = o["dii_ex_mf"] + o["mf"]
    bars = []
    for c in candles:
        ts = datetime.fromisoformat(c[0].replace("Z", "+00:00"))
        day = ts.date().isoformat()
        values = {
            k: finite(v)
            for k, v in zip(("open", "high", "low", "close", "volume"), c[1:6])
        }
        if (
            any(values[k] <= 0 for k in ("open", "high", "low", "close"))
            or values["volume"] < 0
            or values["high"] < max(values["open"], values["close"], values["low"])
            or values["low"] > min(values["open"], values["close"])
        ):
            raise ValueError("Invalid provider OHLCV observation")
        bars.append(
            {
                "date": day,
                **values,
                "published_at": retrieved_at,
                "source_id": "upstox",
                "adjustment_basis": "provider_history_adjustments_unverified",
            }
        )
    bars = sorted({b["date"]: b for b in bars}.values(), key=lambda b: b["date"])
    sector = profile.get("sector") or "Unclassified"
    sector = {
        "banks": "Banking",
        "banking": "Banking",
        "insurance": "Insurance",
        "finance - nbfc": "NBFC",
        "nbfc": "NBFC",
    }.get(sector.lower(), sector)
    company = {
        "symbol": instrument["trading_symbol"],
        "name": instrument["name"],
        "sector": sector,
        "exchange": "NSE",
        "isin": instrument["isin"],
        "instrument_id": instrument["instrument_key"],
        "asset_class": "equity",
        "status": "active",
        "listing_date": None,
        "data_status": "end_of_day",
        "source_id": "upstox",
        "allowed_use": "internal_development",
        "retrieved_at": retrieved_at,
        "description": profile.get("company_profile", ""),
        "quality_flags": [
            "ORIGINAL_PUBLICATION_TIMESTAMPS_UNAVAILABLE",
            "CORPORATE_ACTION_ADJUSTMENTS_REQUIRE_REVIEW",
            "NO_COMMERCIAL_DISPLAY_RIGHTS_ATTESTED",
        ],
    }
    return Dataset(
        company,
        bars,
        [records[k] for k in sorted(records)],
        [own[k] for k in sorted(own)],
    )


def sync(symbol, token=None, master=None, transport=None):
    master = master or instrument_master()
    if symbol not in master:
        raise ValueError("Symbol not found in the Upstox NSE equity master")
    instrument = master[symbol]
    isin = instrument["isin"]
    client = UpstoxClient(token or provider_token(), transport)
    prefix = f'/v2/fundamentals/{quote(isin,safe="")}'
    try:
        profile = client.get(prefix + "/profile")
        income = client.get(
            prefix + "/income-statement",
            {"type": "consolidated", "time_period": "yearly", "fs": "true"},
        )
        balance = client.get(
            prefix + "/balance-sheet", {"type": "consolidated", "fs": "true"}
        )
        cash = client.get(prefix + "/cash-flow", {"type": "consolidated", "fs": "true"})
        ownership = client.get(prefix + "/share-holdings")
        end = date.today()
        candles = []
        for _ in range(5):
            start = end - timedelta(days=364)
            candles.extend(
                client.get(
                    f'/v2/historical-candle/{quote(instrument["instrument_key"],safe="")}/day/{end.isoformat()}/{start.isoformat()}'
                )["candles"]
            )
            end = start - timedelta(days=1)
        retrieved = now()
        dataset = normalize(
            instrument, profile, income, balance, cash, ownership, candles, retrieved
        )
        if len(dataset.bars) < 2:
            raise ValueError("Provider returned fewer than two daily observations")
        refs = [
            {
                "endpoint": prefix + suffix,
                "retrieved_at": retrieved,
                "unit": "crore normalized to INR millions",
                "licence": "internal_development_only",
                "response": response,
            }
            for suffix, response in [
                ("/profile", profile),
                ("/income-statement", income),
                ("/balance-sheet", balance),
                ("/cash-flow", cash),
                ("/share-holdings", ownership),
            ]
        ]
        refs.append(
            {
                "endpoint": "/v2/historical-candle",
                "retrieved_at": retrieved,
                "response": {"candles": candles},
            }
        )
        return dataset, refs
    finally:
        client.close()
