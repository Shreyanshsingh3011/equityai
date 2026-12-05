"""Synthetic, coherent observations. No market feed or exchange calendar is implied."""

from __future__ import annotations

import csv
import hashlib
import io
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Protocol

import numpy as np
from .branding import PRODUCT_NAME

DATASET_VERSION = "synthetic-v1.0"
CUTOFF = "2026-11-10"
FIXTURE_CATALOG = [
    ("TCS", "Tata Consultancy Services", "Information Technology", 3448.60, 0.085),
    ("INFY", "Infosys", "Information Technology", 1812.35, 0.10),
    ("HCLTECH", "HCL Technologies", "Information Technology", 1785.10, 0.12),
    ("RELIANCE", "Reliance Industries", "Energy", 1295.75, 0.065),
    ("ONGC", "Oil and Natural Gas Corporation", "Energy", 268.40, 0.045),
    ("BPCL", "Bharat Petroleum Corporation", "Energy", 312.65, 0.07),
    ("HDFCBANK", "HDFC Bank", "Banking", 1742.30, 0.09),
    ("ICICIBANK", "ICICI Bank", "Banking", 1258.80, 0.115),
    ("SBIN", "State Bank of India", "Banking", 824.15, 0.08),
    ("SUNPHARMA", "Sun Pharmaceutical Industries", "Healthcare", 1865.45, 0.13),
    ("CIPLA", "Cipla", "Healthcare", 1510.25, 0.11),
    ("DRREDDY", "Dr. Reddy’s Laboratories", "Healthcare", 1248.30, 0.075),
    ("HINDUNILVR", "Hindustan Unilever", "Consumer Staples", 2398.70, 0.04),
    ("ITC", "ITC", "Consumer Staples", 448.25, 0.06),
    ("NESTLEIND", "Nestlé India", "Consumer Staples", 2235.40, 0.08),
    ("LT", "Larsen & Toubro", "Industrials", 3582.80, 0.14),
    ("SIEMENS", "Siemens India", "Industrials", 6812.20, 0.16),
    ("ABB", "ABB India", "Industrials", 6545.60, 0.15),
    ("TATAMOTORS", "Tata Motors", "Automobiles", 794.55, 0.09),
    ("MARUTI", "Maruti Suzuki India", "Automobiles", 12488.70, 0.105),
    ("M&M", "Mahindra & Mahindra", "Automobiles", 2895.25, 0.14),
    ("TATASTEEL", "Tata Steel", "Metals", 148.35, 0.035),
    ("JSWSTEEL", "JSW Steel", "Metals", 954.10, 0.07),
    ("HINDALCO", "Hindalco Industries", "Metals", 684.75, 0.08),
]


def stamp(day: str) -> str:
    return day + "T12:00:00+00:00"


def provenance(symbol: str, field: str, period: str, published: str) -> dict:
    from .market import state, load

    if state()["mode"] != "demo":
        instrument = load(symbol).instrument
        retrieved = instrument["retrieved_at"]
        ref = f"upstox:{instrument.get('snapshot_id',retrieved)}:{symbol}:{field}:{period}"
        return {
            "observation_id": hashlib.sha256(ref.encode()).hexdigest()[:24],
            "instrument_id": symbol,
            "source_name": "Upstox internal development",
            "source_id": "upstox",
            "raw_source_ref": ref,
            "period_end": period,
            "published_at": published,
            "retrieved_at": retrieved,
            "currency": "INR",
            "unit": "INR millions except per-share and counts",
            "licence_tag": "internal-development-only",
            "quality_flags": instrument["quality_flags"],
            "data_status": "end_of_day",
            "availability_policy": "retrieved_at_without_original_publication",
        }
    ref = f"{DATASET_VERSION}:{symbol}:{field}:{period}"
    return {
        "observation_id": hashlib.sha256(ref.encode()).hexdigest()[:24],
        "instrument_id": symbol,
        "source_name": f"{PRODUCT_NAME} synthetic fixture",
        "source_id": DATASET_VERSION,
        "raw_source_ref": ref,
        "period_end": period,
        "published_at": published,
        "retrieved_at": "2026-11-11T00:00:00+00:00",
        "currency": "INR" if field in ("ohlcv", "reported_financials") else None,
        "unit": "INR",
        "licence_tag": "synthetic-demo-only",
        "quality_flags": ["SIMULATED", "NOT_EXCHANGE_DATA"],
        "data_status": "simulated",
    }


@dataclass
class Dataset:
    instrument: dict
    bars: list[dict]
    financials: list[dict]
    ownership: list[dict]

    def as_of(self, cutoff: str) -> "Dataset":
        end = cutoff[:10] + "T23:59:59+00:00"

        def snapshots(rows, key):
            known = {}
            for row in rows:
                if row["published_at"] <= end and row[key] <= cutoff:
                    old = known.get(row[key])
                    if old is None or row["published_at"] > old["published_at"]:
                        known[row[key]] = row
            return [known[k] for k in sorted(known)]

        return Dataset(
            self.instrument,
            snapshots(self.bars, "date"),
            snapshots(self.financials, "period_end"),
            snapshots(self.ownership, "period_end"),
        )


class DataAdapter(Protocol):
    name: str

    def load(self, symbol: str) -> Dataset: ...


class FixtureAdapter:
    name = DATASET_VERSION

    @lru_cache(maxsize=256)
    def load(self, symbol: str) -> Dataset:
        idx = next((i for i, x in enumerate(FIXTURE_CATALOG) if x[0] == symbol), None)
        if idx is None:
            raise KeyError(symbol)
        symbol, name, sector, final, growth = FIXTURE_CATALOG[idx]
        instrument = {
            "symbol": symbol,
            "name": name,
            "sector": sector,
            "exchange": "NSE",
            "isin": f"DEMO{idx:08d}",
            "instrument_id": symbol,
            "asset_class": "equity",
            "status": "synthetic",
            "listing_date": "2013-01-01",
            "data_status": "simulated",
        }
        days, day = [], date(2013, 1, 1)
        while day <= date.fromisoformat(CUTOFF):
            if day.weekday() < 5:
                days.append(day.isoformat())
            day += timedelta(days=1)
        t = np.arange(len(days), dtype=float)
        # Smooth deterministic multi-frequency path. These are illustrative, not sampled observations.
        log_path = (
            growth * t / 252
            + 0.09 * np.sin(t / 63 + idx)
            + 0.025 * np.sin(t / 5.7 + idx * 0.5)
            + 0.009 * np.sin(t * 1.71 + idx)
        )
        closes = final * np.exp(log_path - log_path[-1])
        bars = []
        for j, (day, close) in enumerate(zip(days, closes)):
            open_ = float(closes[max(0, j - 1)] * (1 + 0.004 * math.sin(j * 0.7 + idx)))
            volume = int(
                (900000 + idx * 75000)
                * (1.3 + 0.45 * math.sin(j / 7 + idx) + 0.2 * math.sin(j * 0.87))
            )
            bars.append(
                {
                    "date": day,
                    "open": round(open_, 4),
                    "close": round(float(close), 4),
                    "high": round(max(open_, float(close)) * 1.009, 4),
                    "low": round(min(open_, float(close)) * 0.991, 4),
                    "volume": volume,
                    "published_at": stamp(day),
                    "adjustment_basis": "synthetic_total_return_no_actions",
                }
            )
        financials = []
        for year in range(2013, 2027):
            k = year - 2013
            revenue = (24000 + idx * 2300) * (1 + growth) ** k
            margin = 0.14 + (idx % 5) * 0.022 + 0.013 * math.sin(k / 2 + idx)
            ni = revenue * (margin - 0.055)
            equity = revenue * (0.65 + (idx % 3) * 0.16)
            assets = equity * (1.9 + (idx % 3) * 0.15)
            debt = equity * (0.12 + (idx % 6) * 0.12)
            cash = revenue * 0.12
            shares = (450 + idx * 130) * (1.002**k)
            f = {
                "year": year,
                "period_end": f"{year}-03-31",
                "published_at": f"{year}-05-25T12:00:00+00:00",
                "basis": "annual_consolidated",
                "revenue": revenue,
                "net_income": ni,
                "equity": equity,
                "assets": assets,
                "intangibles": assets * 0.04,
                "gross_profit": revenue * 0.48,
                "ebitda": revenue * margin,
                "ebit": revenue * (margin - 0.025),
                "pretax": ni / 0.75,
                "cfo": ni * (1.1 + 0.1 * math.sin(k)),
                "capex": revenue * 0.035,
                "debt": debt,
                "cash": cash,
                "receivables": revenue * 0.17,
                "inventory": revenue * 0.12,
                "payables": revenue * 0.10,
                "current_assets": revenue * 0.55,
                "current_liabilities": revenue * 0.29,
                "fixed_assets": assets * 0.48,
                "cogs": revenue * 0.52,
                "employees": 12000 + idx * 450 + k * 180,
                "shares": shares,
                "eps": ni / shares,
                "bvps": equity / shares,
                "dps": ni * 0.3 / shares,
                "interest": debt * 0.075,
                "dividends": ni * 0.3,
                "lease_liabilities": debt * 0.06,
                "cash_interest": debt * 0.07,
                "repayments": debt * 0.13,
                "contingent_liabilities": equity * 0.04,
            }
            f.update(
                fcf=f["cfo"] - f["capex"],
                invested_capital=equity + debt - cash,
                capital_employed=assets - f["current_liabilities"],
                nopat=f["ebit"] * 0.75,
            )
            financials.append(f)
        ownership = [
            {
                "period_end": f"{y}-06-30",
                "published_at": f"{y}-07-21T12:00:00+00:00",
                "promoter": 43 + idx % 12 + 0.2 * (y - 2022),
                "pledged": float(idx % 4),
                "dii": 17 + idx % 5,
                "fii": 15 - idx % 4,
                "mf": 8 + idx % 3,
                "retail": 20 - idx % 6,
                "board_independent": 6,
                "board_total": 10,
            }
            for y in range(2014, 2027)
        ]
        return Dataset(instrument, bars, financials, ownership)


class CSVAdapter:
    """Strict public OHLCV import validation; never silently turns user data into licensed data."""

    name = "user-csv"

    @staticmethod
    def parse(content: str) -> list[dict]:
        if len(content.encode()) > 2_000_000:
            raise ValueError("CSV exceeds 2 MB")
        reader = csv.DictReader(io.StringIO(content))
        required = {"date", "open", "high", "low", "close", "volume", "published_at"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(
                "Missing columns: "
                + ", ".join(sorted(required - set(reader.fieldnames or [])))
            )
        rows, seen = [], set()
        for row in reader:
            day = date.fromisoformat(row["date"]).isoformat()
            published = datetime.fromisoformat(
                row["published_at"].replace("Z", "+00:00")
            )
            if published.tzinfo is None or published.date().isoformat() < day:
                raise ValueError(
                    "Timezone-aware publication must be on or after the price date"
                )
            if day in seen:
                raise ValueError("Duplicate price date")
            values = {
                k: float(row[k]) for k in ["open", "high", "low", "close", "volume"]
            }
            if not all(math.isfinite(v) and v > 0 for v in values.values()):
                raise ValueError("OHLCV values must be finite and positive")
            if values["high"] < max(
                values["open"], values["close"], values["low"]
            ) or values["low"] > min(values["open"], values["close"]):
                raise ValueError("Invalid OHLC range")
            seen.add(day)
            rows.append(
                {
                    "date": day,
                    **values,
                    "published_at": published.astimezone(timezone.utc).isoformat(),
                    "adjustment_basis": "user_declared_unadjusted",
                }
            )
        if len(rows) > 10000 or not rows:
            raise ValueError("Expected 1–10,000 rows")
        return sorted(rows, key=lambda r: r["date"])


class ActiveAdapter:
    name = "configured_market_source"

    def load(self, symbol):
        from .market import load

        return load(symbol)


adapter = ActiveAdapter()


class ActiveCatalog:
    def __iter__(self):
        return iter(current_catalog())

    def __len__(self):
        return len(current_catalog())

    def __getitem__(self, key):
        return current_catalog()[key]


CATALOG = ActiveCatalog()


def current_cutoff(mode=None):
    from .market import state

    return (
        CUTOFF
        if (mode or state()["mode"]) == "demo"
        else datetime.now(timezone.utc).date().isoformat()
    )


def current_catalog():
    from .market import catalog

    return catalog()


def adjusted_for_split(bars: list[dict], ratio: float) -> list[dict]:
    if not math.isfinite(ratio) or ratio <= 0:
        raise ValueError("Split ratio must be positive")
    return [
        {
            **b,
            **{k: b[k] / ratio for k in ("open", "high", "low", "close")},
            "volume": b["volume"] * ratio,
        }
        for b in bars
    ]
