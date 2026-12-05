"""Long-only manual transaction accounting with moving-average cost and explicit cash flows."""

from __future__ import annotations
from datetime import date
import math
from pydantic import BaseModel, Field, model_validator
from .data import CATALOG, CUTOFF, adapter, current_cutoff


class Transaction(BaseModel):
    symbol: str
    side: str = Field(pattern="^(BUY|SELL|DIVIDEND)$")
    date: str = CUTOFF
    quantity: float = Field(gt=0, le=1e8)
    price: float = Field(ge=0, le=1e8)
    fees: float = Field(default=0, ge=0, le=1e7)

    @model_validator(mode="after")
    def validate_(self):
        day = date.fromisoformat(self.date)
        if self.symbol not in {x[0] for x in CATALOG}:
            raise ValueError("Unknown symbol")
        if (
            self.date > current_cutoff()
            or self.date < "2013-01-01"
            or day.weekday() > 4
        ):
            raise ValueError("Date outside synthetic trading calendar")
        if not all(math.isfinite(v) for v in (self.quantity, self.price, self.fees)):
            raise ValueError("Nonfinite amount")
        if self.side != "DIVIDEND" and self.price <= 0:
            raise ValueError("Trade price must be positive")
        return self


def xirr(flows):
    if (
        not flows
        or not any(v < 0 for _, v in flows)
        or not any(v > 0 for _, v in flows)
    ):
        return None
    first = min(d for d, v in flows)

    def npv(rate):
        return sum(v / (1 + rate) ** ((d - first).days / 365.25) for d, v in flows)

    low, high = -0.999, 10.0
    if npv(low) * npv(high) > 0:
        return None
    for _ in range(160):
        mid = (low + high) / 2
        if npv(low) * npv(mid) <= 0:
            high = mid
        else:
            low = mid
    return (low + high) / 2 * 100


def ledger(transactions: list[dict]):
    holdings = {}
    realized = 0.0
    dividends = 0.0
    fees = 0.0
    flows = []
    tx = sorted(transactions, key=lambda t: t["date"])
    for t in tx:
        Transaction(**t)
        s = t["symbol"]
        h = holdings.setdefault(s, {"quantity": 0.0, "cost": 0.0})
        q, p, fee = t["quantity"], t["price"], t.get("fees", 0)
        fees += fee
        cash = q * p
        if t["side"] == "BUY":
            h["quantity"] += q
            h["cost"] += cash + fee
            flow = -cash - fee
        elif t["side"] == "SELL":
            if q > h["quantity"] + 1e-8:
                raise ValueError("Sell quantity exceeds holdings")
            cost = h["cost"] * q / h["quantity"]
            realized += cash - fee - cost
            h["quantity"] -= q
            h["cost"] -= cost
            flow = cash - fee
        else:
            dividends += cash - fee
            flow = cash - fee
        flows.append((date.fromisoformat(t["date"]), flow))
    return {
        "holdings": holdings,
        "realized": realized,
        "dividends": dividends,
        "fees": fees,
        "flows": flows,
        "transactions": tx,
    }


def analyze(transactions: list[dict]):
    book = ledger(transactions)
    holdings, realized, dividends, fees, flows, tx = (
        book["holdings"],
        book["realized"],
        book["dividends"],
        book["fees"],
        book["flows"],
        book["transactions"],
    )
    positions = []
    nav = 0.0
    cost = 0.0
    exposure = {}
    for s, h in holdings.items():
        if h["quantity"] <= 1e-8:
            continue
        d = adapter.load(s)
        price = d.bars[-1]["close"]
        value = h["quantity"] * price
        nav += value
        cost += h["cost"]
        sector = d.instrument["sector"]
        exposure[sector] = exposure.get(sector, 0) + value
        positions.append(
            {
                "symbol": s,
                "name": d.instrument["name"],
                "sector": sector,
                **h,
                "average_cost": h["cost"] / h["quantity"],
                "price": price,
                "value": value,
                "unrealized_pnl": value - h["cost"],
            }
        )
    for h in positions:
        h["weight"] = h["value"] / nav if nav else 0
    flows.append((date.fromisoformat(current_cutoff()), nav))
    # TWR chains close-to-close returns with external flows assumed at session close.
    twr = None
    if tx:
        daily = {}
        prices = {
            s: {b["date"]: b["close"] for b in adapter.load(s).bars} for s in holdings
        }
        for t in tx:
            daily.setdefault(t["date"], []).append(t)
        shares = {s: 0.0 for s in holdings}
        prev = 0.0
        chain = 1.0
        has_return = False
        for d in [
            b["date"]
            for b in adapter.load(tx[0]["symbol"]).bars
            if tx[0]["date"] <= b["date"] <= current_cutoff()
        ]:
            external = 0.0
            distributions = 0.0
            for t in daily.get(d, []):
                q, p = t["quantity"], t["price"]
                fee = t.get("fees", 0)
                if t["side"] == "BUY":
                    shares[t["symbol"]] += q
                    external += q * p + fee
                elif t["side"] == "SELL":
                    shares[t["symbol"]] -= q
                    external -= q * p - fee
                else:
                    distributions += q * p - fee
            end = sum(shares[s] * prices[s][d] for s in shares)
            if prev > 0:
                chain *= max(0, (end - external + distributions) / prev)
                has_return = True
            prev = end
        if has_return:
            twr = (chain - 1) * 100
    return {
        "positions": positions,
        "transactions": tx,
        "nav": nav,
        "cost_basis": cost,
        "unrealized_pnl": nav - cost,
        "realized_pnl": realized,
        "dividends": dividends,
        "fees": fees,
        "xirr": xirr(flows),
        "twr": twr,
        "sector_exposure": {k: v / nav for k, v in exposure.items()} if nav else {},
        "concentration_hhi": sum(h["weight"] ** 2 for h in positions),
        "as_of": current_cutoff(),
        "warnings": [
            "Synthetic valuation prices.",
            "TWR assumes all transactions and external flows at session close.",
            "XIRR uses a bracketed root; no root in [-99.9%,1000%] returns null.",
        ],
    }
