"""Price-only research simulator: signal at previous close, fills next session open."""

from __future__ import annotations
import math
import numpy as np
from pydantic import BaseModel, Field, model_validator
from .data import adapter, CUTOFF, CATALOG


class BacktestConfig(BaseModel):
    symbols: list[str] = Field(
        default_factory=lambda: ["TCS", "INFY", "HCLTECH"], min_length=1, max_length=12
    )
    start: str = "2024-01-02"
    end: str = CUTOFF
    capital: float = Field(default=1_000_000, ge=1000, le=1_000_000_000)
    lookback: int = Field(default=63, ge=5, le=252)
    rebalance: str = Field(default="monthly", pattern="^(weekly|monthly)$")
    top_n: int = Field(default=2, ge=1, le=12)
    max_exposure: float = Field(default=0.9, gt=0, le=1)
    participation: float = Field(default=0.01, gt=0, le=0.1)
    fee_bps: float = Field(default=15, ge=0, le=200)
    slippage_bps: float = Field(default=5, ge=0, le=200)
    spread_bps: float = Field(default=3, ge=0, le=200)

    @model_validator(mode="after")
    def check(self):
        from datetime import date

        date.fromisoformat(self.start)
        date.fromisoformat(self.end)
        if self.start >= self.end or self.end > CUTOFF:
            raise ValueError("Dates must be ordered and within fixture cutoff")
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("Duplicate symbols")
        if not set(self.symbols).issubset({x[0] for x in CATALOG}):
            raise ValueError("Unknown symbol")
        return self


def run(config: BacktestConfig):
    from .market import state

    if state()["mode"] != "demo":
        raise ValueError(
            "Real-data backtests require independently reviewed point-in-time history and corporate-action adjustments"
        )
    allbars = {s: adapter.load(s).as_of(config.end).bars for s in config.symbols}
    dates = [b["date"] for b in next(iter(allbars.values()))]
    indexes = [
        i
        for i, d in enumerate(dates)
        if config.start <= d <= config.end and i > config.lookback
    ]
    if len(indexes) < 20:
        raise ValueError("Need at least 20 sessions after warm-up")
    cash = config.capital
    positions = {s: 0.0 for s in config.symbols}
    trades = []
    curve = []
    total_cost = 0.0
    traded = 0.0
    last_period = None
    equity_before = config.capital
    cost_rate = (config.fee_bps + config.slippage_bps + config.spread_bps / 2) / 10000
    diagnostics = []
    for i in indexes:
        d = dates[i]
        from datetime import date

        dt = date.fromisoformat(d)
        period = (
            (dt.year, dt.month)
            if config.rebalance == "monthly"
            else dt.isocalendar()[:2]
        )
        open_nav = cash + sum(positions[s] * allbars[s][i]["open"] for s in positions)
        if period != last_period:
            signal_date = dates[i - 1]
            momentum = {
                s: allbars[s][i - 1]["close"]
                / allbars[s][i - 1 - config.lookback]["close"]
                - 1
                for s in positions
            }
            selected = sorted(
                [s for s in positions if momentum[s] > 0],
                key=lambda s: momentum[s],
                reverse=True,
            )[: config.top_n]
            target = {
                s: (
                    open_nav
                    * config.max_exposure
                    / len(selected)
                    / allbars[s][i]["open"]
                    if s in selected
                    else 0.0
                )
                for s in positions
            }
            # Sells first, then buys; no credit or leverage. Capacity uses only prior-session volume.
            for s in sorted(positions, key=lambda s: target[s] - positions[s]):
                bar = allbars[s][i]
                price = bar["open"]
                delta = target[s] - positions[s]
                capacity = allbars[s][i - 1]["volume"] * config.participation
                delta = max(-capacity, min(capacity, delta))
                if delta > 0:
                    delta = min(delta, cash / (price * (1 + cost_rate)))
                delta = max(delta, -positions[s])
                if abs(delta) < 1e-8:
                    continue
                notional = abs(delta) * price
                cost = notional * cost_rate
                cash -= delta * price + cost
                positions[s] += delta
                total_cost += cost
                traded += notional
                trades.append(
                    {
                        "symbol": s,
                        "signal_date": signal_date,
                        "fill_date": d,
                        "fill_at": d + "T03:45:00+00:00",
                        "side": "BUY" if delta > 0 else "SELL",
                        "quantity": round(abs(delta), 6),
                        "price": round(price, 4),
                        "notional": round(notional, 2),
                        "cost": round(cost, 2),
                        "momentum_known_at_signal": momentum[s],
                    }
                )
            last_period = period
        nav = cash + sum(positions[s] * allbars[s][i]["close"] for s in positions)
        # Equal-weight buy-and-hold synthetic universe benchmark from the same first fill open.
        base = indexes[0]
        benchmark = config.capital * np.mean(
            [allbars[s][i]["close"] / allbars[s][base]["open"] for s in positions]
        )
        curve.append(
            {
                "date": d,
                "equity": round(nav, 4),
                "benchmark": round(float(benchmark), 4),
                "cash": round(cash, 4),
                "exposure": float((nav - cash) / nav) if nav else 0,
            }
        )
    navs = np.array([config.capital] + [c["equity"] for c in curve])
    r = np.diff(navs) / navs[:-1]
    years = len(r) / 252
    cagr = (navs[-1] / navs[0]) ** (1 / years) - 1
    dd = navs / np.maximum.accumulate(navs) - 1
    downside = np.sqrt(np.mean(np.minimum(r, 0) ** 2))
    vol = np.std(r, ddof=1)
    returns = navs[-1] / navs[0] - 1
    # Trade hit rate is intentionally absent: partial rebalances are not closed round trips.
    return {
        "configuration": config.model_dump(),
        "dataset_cutoff": config.end,
        "data_status": "simulated",
        "equity_curve": curve,
        "trades": trades,
        "metrics": {
            "absolute_return": round(float(returns * 100), 4),
            "cagr": round(float(cagr * 100), 4),
            "volatility": round(float(vol * np.sqrt(252) * 100), 4),
            "max_drawdown": round(float(min(dd) * 100), 4),
            "sharpe": round(float(np.mean(r) / vol * np.sqrt(252)), 4) if vol else None,
            "sortino": (
                round(float(np.mean(r) / downside * np.sqrt(252)), 4)
                if downside
                else None
            ),
            "turnover": round(traded / float(np.mean(navs)), 4),
            "average_exposure": round(
                float(np.mean([c["exposure"] for c in curve])), 4
            ),
            "benchmark_return": round(
                (curve[-1]["benchmark"] / config.capital - 1) * 100, 4
            ),
            "total_cost": round(total_cost, 2),
            "final_equity": round(float(navs[-1]), 2),
            "hit_rate": None,
            "payoff_ratio": None,
        },
        "assumptions": {
            "signal": "previous close, strictly before next open fill",
            "benchmark": "synthetic equal-weight buy-and-hold requested universe",
            "risk_free_rate": 0,
            "sessions_per_year": 252,
            "fractional_shares": True,
            "fees": "aggregate configurable assumptions, not a statutory India tax schedule",
            "cost_bps_each_side": (
                config.fee_bps + config.slippage_bps + config.spread_bps / 2
            ),
            "max_participation_previous_volume": config.participation,
        },
        "warnings": [
            "Synthetic weekday calendar omits exchange holidays.",
            "Fixed fixture universe; survivorship and delisting coverage unavailable.",
            "No claim of predictive or investable performance.",
            "No authorized NIFTY benchmark feed; comparison uses a synthetic universe index.",
            "Hit rate and payoff ratio require explicit round-trip matching and are unavailable.",
        ],
        "diagnostics": {
            "signal_precedes_every_fill": all(
                t["signal_date"] < t["fill_date"] for t in trades
            ),
            "cash_nonnegative": all(c["cash"] >= -0.01 for c in curve),
            "lookback": config.lookback,
        },
    }


def temporal_splits(start: str, end: str):
    from datetime import date, timedelta

    a, b = date.fromisoformat(start), date.fromisoformat(end)
    n = (b - a).days
    return {
        "train": [start, (a + timedelta(days=int(n * 0.6))).isoformat()],
        "validation": [
            (a + timedelta(days=int(n * 0.6) + 1)).isoformat(),
            (a + timedelta(days=int(n * 0.8))).isoformat(),
        ],
        "test": [(a + timedelta(days=int(n * 0.8) + 1)).isoformat(), end],
        "note": "Calendar boundaries only. No fitting or predictive accuracy is claimed.",
    }
