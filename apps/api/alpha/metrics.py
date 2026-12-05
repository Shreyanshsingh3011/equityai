"""Auditable metric registry. Missing observations never become zeroes or model estimates."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Callable

import numpy as np

from .data import Dataset, DATASET_VERSION

CATEGORIES = [
    "Profitability & Business Quality",
    "Revenue & Earnings Growth",
    "Valuation",
    "Balance Sheet & Cash Flow",
    "Technical Indicators & Momentum",
    "Volume & Market Liquidity",
    "Shareholding & Governance",
    "Sector & Macroeconomics",
    "Volatility & Risk",
    "Corporate Events & Sentiment",
]
COUNTS = [40, 35, 30, 30, 50, 20, 20, 15, 20, 10]


class Missing(ValueError):
    pass


def ratio(a, b, scale=1.0):
    if not math.isfinite(float(a)) or not math.isfinite(float(b)):
        raise Missing("NON_FINITE_INPUT")
    if b <= 0:
        raise Missing("NON_POSITIVE_DENOMINATOR")
    return float(a / b * scale)


def require(a, n):
    if len(a) < n:
        raise Missing("INSUFFICIENT_HISTORY")
    return np.asarray(a[-n:], dtype=float)


@lru_cache(maxsize=256)
def decay_powers(alpha, length):
    values = (1 - alpha) ** np.arange(1, length + 1, dtype=float)
    values.setflags(write=False)
    return values


def smoothed(a, n, alpha):
    """Seeded exponential recurrence, vectorized in bounded blocks.

    For a block, y[k] = beta**(k+1) * (seed + alpha*cumsum(x/beta**(k+1))).
    Blocks cap inverse-decay growth so long series avoid underflow. Results match
    the scalar recurrence to floating-point precision without a Python loop per bar.
    """
    a = np.asarray(a, dtype=float)
    if n < 1 or len(a) < n:
        raise Missing("INSUFFICIENT_HISTORY")
    if alpha == 1:
        return a.copy()
    out = np.full(len(a), np.nan)
    previous = float(np.mean(a[:n]))
    out[n - 1] = previous
    for start in range(n, len(a), 128):
        stop = min(start + 128, len(a))
        decay = decay_powers(alpha, stop - start)
        values = decay * (previous + alpha * np.cumsum(a[start:stop] / decay))
        out[start:stop] = values
        previous = float(values[-1])
    return out


def ema(a, n):
    return smoothed(a, n, 2 / (n + 1))


def wilder(a, n):
    return smoothed(a, n, 1 / n)


def rsi(a, n):
    require(a, n + 1)
    delta = np.diff(a)
    gain, loss = wilder(np.maximum(delta, 0), n), wilder(np.maximum(-delta, 0), n)
    out = np.full(len(delta), np.nan)
    valid = np.isfinite(loss)
    np.divide(gain, loss, out=out, where=valid & (loss > 0))
    out = 100 - 100 / (1 + out)
    out[valid & (loss == 0)] = np.where(gain[valid & (loss == 0)] == 0, 50, 100)
    return out


def slope(a):
    require(a, 2)
    x = np.arange(len(a), dtype=float)
    return float(
        np.dot(x - x.mean(), a - np.mean(a)) / np.dot(x - x.mean(), x - x.mean())
    )


def max_drawdown(a):
    return float(np.min(a / np.maximum.accumulate(a) - 1) * 100)


@dataclass
class Context:
    data: Dataset
    benchmark: np.ndarray | None = None
    _derived: dict = field(default_factory=dict, repr=False)

    def ema_close(self, n):
        key = ("ema", n)
        if key not in self._derived:
            self._derived[key] = ema(self.c, n)
        return self._derived[key]

    def rsi_series(self, n):
        key = ("rsi", n)
        if key not in self._derived:
            self._derived[key] = rsi(self.c, n)
        return self._derived[key]

    def f(self, key, offset=0):
        if len(self.data.financials) <= offset:
            raise Missing("INSUFFICIENT_REPORTED_HISTORY")
        if offset and self.data.instrument.get("source_id") == "upstox":
            from datetime import date

            latest = date.fromisoformat(self.data.financials[-1]["period_end"])
            prior = date.fromisoformat(self.data.financials[-1 - offset]["period_end"])
            if abs((latest - prior).days - offset * 365.25) > 20:
                raise Missing("NON_COMPARABLE_ANNUAL_PERIODS")
        value = self.data.financials[-1 - offset].get(key)
        if value is None or not math.isfinite(float(value)):
            raise Missing("MISSING_INPUT:" + key)
        return float(value)

    def hist(self, key, n):
        return np.array([self.f(key, i) for i in reversed(range(n))])

    def avg(self, key, offset=0):
        return (self.f(key, offset) + self.f(key, offset + 1)) / 2

    @cached_property
    def c(self):
        return np.array([x["close"] for x in self.data.bars])

    @cached_property
    def h(self):
        return np.array([x["high"] for x in self.data.bars])

    @cached_property
    def l(self):
        return np.array([x["low"] for x in self.data.bars])

    @cached_property
    def o(self):
        return np.array([x["open"] for x in self.data.bars])

    @cached_property
    def v(self):
        return np.array([x["volume"] for x in self.data.bars], dtype=float)

    @cached_property
    def r(self):
        require(self.c, 2)
        return np.diff(self.c) / self.c[:-1]

    @cached_property
    def br(self):
        if self.benchmark is None:
            raise Missing("MISSING_ALIGNED_BENCHMARK")
        if len(self.benchmark) != len(self.c):
            raise Missing("UNALIGNED_BENCHMARK")
        return np.diff(self.benchmark) / self.benchmark[:-1]

    @property
    def price(self):
        return float(require(self.c, 1)[-1])

    @property
    def mcap(self):
        return self.price * self.f("shares")

    @property
    def ev(self):
        return self.mcap + self.f("debt") - self.f("cash")

    def own(self, key, offset=0):
        if len(self.data.ownership) <= offset:
            raise Missing("MISSING_OWNERSHIP_HISTORY")
        return self.data.ownership[-1 - offset][key]

    @cached_property
    def tr(self):
        require(self.c, 2)
        return np.maximum(
            self.h[1:] - self.l[1:],
            np.maximum(abs(self.h[1:] - self.c[:-1]), abs(self.l[1:] - self.c[:-1])),
        )

    @cached_property
    def macd(self):
        return self.ema_close(12) - self.ema_close(26)

    @cached_property
    def macd_hist(self):
        a = self.macd[25:]
        return a - ema(a, 9)

    @cached_property
    def directional(self):
        up, down = np.diff(self.h), -np.diff(self.l)
        atr = wilder(self.tr, 14)
        plus = 100 * wilder(np.where((up > down) & (up > 0), up, 0), 14) / atr
        minus = 100 * wilder(np.where((down > up) & (down > 0), down, 0), 14) / atr
        den = plus + minus
        dx = np.divide(
            100 * abs(plus - minus), den, out=np.zeros_like(den), where=den > 0
        )
        return plus, minus, wilder(dx[13:], 14)

    def ret(self, n):
        require(self.c, n + 1)
        return ratio(self.c[-1] - self.c[-n - 1], self.c[-n - 1], 100)

    def ma(self, n):
        return float(np.mean(require(self.c, n)))

    def std(self, n):
        return float(np.std(require(self.c, n), ddof=0))

    def band(self, upper):
        return self.ma(20) + (2 if upper else -2) * self.std(20)

    def stoch(self, offset=0):
        h = self.h[: len(self.h) - offset] if offset else self.h
        l = self.l[: len(self.l) - offset] if offset else self.l
        return ratio(
            self.c[-1 - offset] - min(require(l, 14)),
            max(require(h, 14)) - min(require(l, 14)),
            100,
        )


@dataclass
class Metric:
    id: str
    name: str
    category: str
    formula: str = ""
    inputs: tuple = ()
    unit: str = "ratio"
    direction: str = "contextual"
    horizon: str = "latest published observation"
    financial_basis: str = (
        "consolidated; monetary statement values in INR millions; latest reported fiscal 12 months"
    )
    source_classes: tuple = ("authorized_financial_statements",)
    applicable_sectors: str = "all; non-financial restrictions applied per metric"
    expected_range: tuple = (None, None)
    non_financial: bool = False
    calculate: Callable | None = field(default=None, repr=False)
    unavailable_reason: str = "SOURCE_REQUIRED"

    def spec(self):
        return {k: v for k, v in self.__dict__.items() if k != "calculate"} | {
            "description": self.name + ": " + self.formula,
            "economic_rationale": RATIONALE[int(self.id[:2]) - 1],
            "lag_policy": "Select only observations published on or before cutoff; never backfill later restatements.",
            "update_cadence": (
                "daily after close"
                if self.id[:2] in ("05", "06", "09")
                else "on publication"
            ),
            "missingness_rule": "null with explicit reason; exclude from scores",
            "outlier_treatment": "raw unchanged; peer scoring winsorizes at 5th/95th percentile",
            "normalization_rule": "peer midrank percentile where direction is defined; ties share rank",
            "weightability": self.direction != "contextual",
            "version": "1.0.0",
            "implementation_status": (
                "implemented" if self.calculate else "source_blocked"
            ),
            "calculation_code": f"apps/api/alpha/metrics.py::{self.id}",
            "test_reference": f"tests/test_metrics.py::{self.id}",
        }


RATIONALE = [
    "Measures operating economics, capital efficiency and conversion of earnings into cash.",
    "Measures expansion and persistence over explicitly distinct reporting horizons.",
    "Relates market capital invested to reported earnings, assets or distributions; negative denominators are not meaningful multiples.",
    "Measures liquidity, leverage and cash available to meet obligations; operating-company ratios exclude banks.",
    "Summarizes a specified historical price pattern; it does not predict returns.",
    "Measures observed trading activity and ease of trading; not a guarantee of executable liquidity.",
    "Measures disclosed ownership and governance facts without inferring undisclosed conduct.",
    "Places company performance in contemporaneous industry and macroeconomic context.",
    "Measures historical return dispersion and downside; tail losses can exceed historical estimates.",
    "Summarizes attributable published events; sentiment is a labelled interpretation, never a financial observation.",
]

catalog = json.loads(
    (Path(__file__).resolve().parent / "assets/catalog.json").read_text()
)
REGISTRY = {
    m["id"]: Metric(m["id"], m["name"], CATEGORIES[int(m["id"][:2]) - 1])
    for m in catalog
}


def add(
    id,
    formula,
    fn,
    inputs,
    unit="ratio",
    direction="contextual",
    non_financial=False,
    horizon="latest reported fiscal 12 months",
    bounds=(None, None),
):
    m = REGISTRY[id]
    m.formula, m.calculate, m.inputs, m.unit, m.direction = (
        formula,
        fn,
        tuple(inputs.split(",")),
        unit,
        direction,
    )
    m.non_financial, m.horizon, m.expected_range = non_financial, horizon, bounds
    if id[:2] in ("05", "06", "09"):
        m.source_classes = ("authorized_adjusted_daily_ohlcv",)
        m.financial_basis = "split/total-return consistent daily bars; synthetic weekdays in fixture mode"
    elif id[:2] == "07":
        m.source_classes = ("authorized_shareholding_and_governance_disclosures",)
        m.financial_basis = "published ownership percentages or disclosed board member counts; annual same-quarter fixture snapshots"


def block(id, formula, inputs, reason="SOURCE_REQUIRED", unit="ratio"):
    m = REGISTRY[id]
    m.formula, m.inputs, m.unavailable_reason, m.unit = (
        formula,
        tuple(inputs.split(",")),
        reason,
        unit,
    )
    m.source_classes = (
        "licensed_or_authorized_"
        + ("news_events" if id[:2] == "10" else "disclosures_or_reference_series"),
    )


def growth(x, key, n=1, cagr=False):
    a, b = x.f(key), x.f(key, n)
    if cagr:
        if a <= 0 or b <= 0:
            raise Missing("NON_POSITIVE_CAGR_ENDPOINT")
        return ((a / b) ** (1 / n) - 1) * 100
    return ratio(a - b, abs(b), 100)


def profitability(x, key, i=0):
    if key == "roe":
        return ratio(x.f("net_income", i), x.avg("equity", i), 100)
    if key == "roce":
        return ratio(x.f("ebit", i), x.avg("capital_employed", i), 100)
    return ratio(x.f("nopat", i), x.avg("invested_capital", i), 100)


for no, key, label in [
    (1, "roe", "net_income / average equity"),
    (3, "roce", "EBIT / average capital employed"),
    (5, "roic", "NOPAT / average invested capital"),
]:
    add(
        f"01-{no:02}",
        label + " * 100",
        lambda x, k=key: profitability(x, k),
        "net_income,ebit,nopat,equity,capital_employed,invested_capital",
        "%",
        "higher",
        key != "roe",
    )
for no, key in [(2, "roe"), (4, "roce")]:
    add(
        f"01-{no:02}",
        f"median({key} fiscal years t,t-1,t-2)",
        lambda x, k=key: float(np.median([profitability(x, k, i) for i in range(3)])),
        "net_income,ebit,equity,capital_employed",
        "%",
        "higher",
        key != "roe",
        "3 fiscal years",
    )
add(
    "01-06",
    "delta NOPAT / delta invested capital * 100",
    lambda x: ratio(
        x.f("nopat") - x.f("nopat", 1),
        x.f("invested_capital") - x.f("invested_capital", 1),
        100,
    ),
    "nopat,invested_capital",
    "%",
    "higher",
    True,
)
add(
    "01-07",
    "net income / average assets * 100",
    lambda x: ratio(x.f("net_income"), x.avg("assets"), 100),
    "net_income,assets",
    "%",
    "higher",
)
add(
    "01-08",
    "net income / average tangible assets * 100",
    lambda x: ratio(x.f("net_income"), x.avg("assets") - x.avg("intangibles"), 100),
    "net_income,assets,intangibles",
    "%",
    "higher",
)
for no, key in [
    (9, "gross_profit"),
    (11, "ebitda"),
    (13, "ebit"),
    (14, "pretax"),
    (15, "net_income"),
    (16, "cfo"),
    (17, "fcf"),
]:
    add(
        f"01-{no:02}",
        f"{key} / revenue * 100",
        lambda x, k=key: ratio(x.f(k), x.f("revenue"), 100),
        key + ",revenue",
        "%",
        "higher",
        key == "ebitda",
    )
add(
    "01-10",
    "gross margin t minus t-3 in percentage points",
    lambda x: ratio(x.f("gross_profit"), x.f("revenue"), 100)
    - ratio(x.f("gross_profit", 3), x.f("revenue", 3), 100),
    "gross_profit,revenue",
    "pp",
    "higher",
    False,
    "3 fiscal years",
)
add(
    "01-12",
    "population standard deviation of 3 annual EBITDA margins; lower is steadier",
    lambda x: float(np.std(x.hist("ebitda", 3) / x.hist("revenue", 3) * 100)),
    "ebitda,revenue",
    "pp",
    "lower",
    True,
    "3 fiscal years",
)
add(
    "01-18",
    "CFO / average invested capital * 100",
    lambda x: ratio(x.f("cfo"), x.avg("invested_capital"), 100),
    "cfo,invested_capital",
    "%",
    "higher",
    True,
)
for no, num, den in [
    (19, "revenue", "assets"),
    (20, "revenue", "fixed_assets"),
    (21, "revenue", "receivables"),
    (22, "cogs", "inventory"),
    (23, "cogs", "payables"),
]:
    add(
        f"01-{no:02}",
        f"{num} / average {den}",
        lambda x, a=num, b=den: ratio(x.f(a), x.avg(b)),
        num + "," + den,
        "x",
        "higher",
        True,
    )
add(
    "01-24",
    "revenue / average (current assets - current liabilities)",
    lambda x: ratio(
        x.f("revenue"), x.avg("current_assets") - x.avg("current_liabilities")
    ),
    "revenue,current_assets,current_liabilities",
    "x",
    "higher",
    True,
)
for no, key in [(25, "revenue"), (26, "net_income")]:
    add(
        f"01-{no:02}",
        f"{key} (INR millions) * 1e6 / employees",
        lambda x, k=key: ratio(x.f(k) * 1e6, x.f("employees")),
        key + ",employees",
        "INR/employee",
    )
for no, a, b in [
    (27, "revenue", "invested_capital"),
    (28, "ebitda", "capital_employed"),
    (29, "fcf", "net_income"),
    (30, "cfo", "net_income"),
    (33, "gross_profit", "assets"),
]:
    add(
        f"01-{no:02}",
        f"{a} / {b}",
        lambda x, a=a, b=b: ratio(x.f(a), x.f(b)),
        a + "," + b,
        "x",
        "higher",
        no in (27, 28),
    )
add(
    "01-31",
    "(net income - CFO) / average assets * 100",
    lambda x: ratio(x.f("net_income") - x.f("cfo"), x.avg("assets"), 100),
    "net_income,cfo,assets",
    "%",
    "lower",
)


def piotroski(x):
    roa = lambda i: ratio(x.f("net_income", i), x.f("assets", i + 1))
    return sum(
        [
            roa(0) > 0,
            x.f("cfo") > 0,
            roa(0) > roa(1),
            ratio(x.f("cfo"), x.f("assets", 1)) > roa(0),
            ratio(x.f("debt"), x.avg("assets"))
            < ratio(x.f("debt", 1), x.avg("assets", 1)),
            ratio(x.f("current_assets"), x.f("current_liabilities"))
            > ratio(x.f("current_assets", 1), x.f("current_liabilities", 1)),
            x.f("shares") <= x.f("shares", 1),
            ratio(x.f("gross_profit"), x.f("revenue"))
            > ratio(x.f("gross_profit", 1), x.f("revenue", 1)),
            ratio(x.f("revenue"), x.f("assets", 1))
            > ratio(x.f("revenue", 1), x.f("assets", 2)),
        ]
    )


add(
    "01-32",
    "Sum 9 Piotroski tests: positive ROA/CFO, improving ROA, cash quality, lower leverage, improving liquidity, no dilution, improving gross margin/turnover",
    piotroski,
    "net_income,cfo,assets,debt,current_assets,current_liabilities,shares,gross_profit,revenue",
    "0–9",
    "higher",
    True,
    bounds=(0, 9),
)


def persistence(x):
    a = x.hist("eps", 6)
    if np.std(a[:-1]) == 0 or np.std(a[1:]) == 0:
        raise Missing("ZERO_VARIANCE")
    return float(np.corrcoef(a[:-1], a[1:])[0, 1])


add(
    "01-34",
    "lag-one correlation of 6 annual adjusted EPS observations",
    persistence,
    "eps",
    "correlation",
    "contextual",
    False,
    "6 fiscal years",
    (-1, 1),
)
for no, k in [(35, "roe"), (36, "roce")]:
    add(
        f"01-{no:02}",
        f"population std of 5 annual {k} values",
        lambda x, k=k: float(np.std([profitability(x, k, i) for i in range(5)])),
        "net_income,ebit,equity,capital_employed",
        "pp",
        "lower",
        k == "roce",
        "5 fiscal years",
    )
add(
    "01-37",
    "population std of 5 annual EBIT margins",
    lambda x: float(np.std(x.hist("ebit", 5) / x.hist("revenue", 5) * 100)),
    "ebit,revenue",
    "pp",
    "lower",
    True,
    "5 fiscal years",
)
add(
    "01-38",
    "OLS slope of 5 annual net profit margins",
    lambda x: slope(x.hist("net_income", 5) / x.hist("revenue", 5) * 100),
    "net_income,revenue",
    "pp/year",
    "higher",
    False,
    "5 fiscal years",
)
add(
    "01-39",
    "EBIT annual growth / revenue annual growth; positive revenue growth required",
    lambda x: ratio(growth(x, "ebit"), growth(x, "revenue")),
    "ebit,revenue",
    "x",
    "contextual",
    True,
)


def cycle(x, i=0):
    return 365 * (
        ratio(x.avg("receivables", i), x.f("revenue", i))
        + ratio(x.avg("inventory", i), x.f("cogs", i))
        - ratio(x.avg("payables", i), x.f("cogs", i))
    )


add(
    "01-40",
    "population std of cash conversion cycle over 3 fiscal years",
    lambda x: float(np.std([cycle(x, i) for i in range(3)])),
    "receivables,inventory,payables,revenue,cogs",
    "days",
    "lower",
    True,
    "3 fiscal years",
)

growth_defs = {
    1: ("revenue", 1, False),
    3: ("revenue", 3, True),
    4: ("revenue", 5, True),
    5: ("revenue", 10, True),
    8: ("ebitda", 1, False),
    9: ("ebitda", 3, True),
    10: ("ebitda", 5, True),
    11: ("ebit", 1, False),
    12: ("ebit", 3, True),
    13: ("net_income", 1, False),
    15: ("net_income", 3, True),
    16: ("net_income", 5, True),
    17: ("eps", 1, False),
    18: ("eps", 3, True),
    19: ("eps", 5, True),
    20: ("cfo", 1, False),
    21: ("cfo", 3, True),
    22: ("fcf", 1, False),
    23: ("fcf", 3, True),
    24: ("bvps", 1, False),
    25: ("bvps", 5, True),
    26: ("dps", 5, True),
    27: ("gross_profit", 1, False),
    28: ("gross_profit", 3, True),
    34: ("shares", 1, False),
}
for no, (key, n, cagr) in growth_defs.items():
    formula = (
        f"(({key}[t] / {key}[t-{n}])^(1/{n}) - 1) * 100; positive endpoints"
        if cagr
        else f"({key}[t] - {key}[t-1]) / abs({key}[t-1]) * 100"
    )
    add(
        f"02-{no:02}",
        formula,
        lambda x, k=key, n=n, c=cagr: growth(x, k, n, c),
        key,
        "%",
        "lower" if no == 34 else "higher",
        key in ("ebitda", "ebit"),
        f"{n} fiscal years",
    )
for no, key in [(2, "revenue"), (14, "net_income")]:
    block(
        f"02-{no:02}",
        f"(X13-seasonally-adjusted {key}[quarter t] / adjusted {key}[t-1] - 1) * 100; require >=20 quarters and seasonal-model diagnostics",
        f"quarterly_{key},seasonal_model",
        "QUARTERLY_SEASONAL_MODEL_REQUIRED",
        "%",
    )
add(
    "02-06",
    "revenue YoY growth now minus revenue YoY growth prior year",
    lambda x: growth(x, "revenue")
    - ratio(x.f("revenue", 1) - x.f("revenue", 2), x.f("revenue", 2), 100),
    "revenue",
    "pp",
    "higher",
    False,
    "2 fiscal years",
)
add(
    "02-07",
    "fraction of last 5 year-on-year revenue changes >0 * 100",
    lambda x: float(np.mean(np.diff(x.hist("revenue", 6)) > 0) * 100),
    "revenue",
    "%",
    "higher",
    False,
    "5 fiscal years",
    (0, 100),
)
for no, key in [
    (29, "order_book"),
    (30, "customers"),
    (31, "same_store_sales"),
    (32, "capacity"),
    (35, "organic_revenue"),
]:
    block(
        f"02-{no:02}",
        f"({key}[t]-{key}[t-1])/abs({key}[t-1])*100; comparable disclosed perimeter",
        key,
        "DISCLOSURE_REQUIRED",
        "%",
    )
add(
    "02-33",
    "net margin[t] minus net margin[t-1]",
    lambda x: ratio(x.f("net_income"), x.f("revenue"), 100)
    - ratio(x.f("net_income", 1), x.f("revenue", 1), 100),
    "net_income,revenue",
    "pp",
    "higher",
)

for no, key in [
    (1, "net_income"),
    (3, "equity"),
    (5, "revenue"),
    (6, "cfo"),
    (7, "fcf"),
]:
    add(
        f"03-{no:02}",
        f"price * diluted shares / {key}",
        lambda x, k=key: ratio(x.mcap, x.f(k)),
        "close,shares," + key,
        "x",
        "lower",
    )
block(
    "03-02",
    "price / licensed next-fiscal-year consensus adjusted EPS",
    "close,consensus_forward_eps",
    "LICENSED_CONSENSUS_REQUIRED",
    "x",
)
add(
    "03-04",
    "market cap / (equity - intangibles)",
    lambda x: ratio(x.mcap, x.f("equity") - x.f("intangibles")),
    "close,shares,equity,intangibles",
    "x",
    "lower",
)
for no, key in [
    (8, "ebitda"),
    (9, "ebit"),
    (10, "revenue"),
    (11, "fcf"),
    (18, "invested_capital"),
]:
    add(
        f"03-{no:02}",
        f"(market cap + debt - cash) / {key}",
        lambda x, k=key: ratio(x.ev, x.f(k)),
        "close,shares,debt,cash," + key,
        "x",
        "lower",
        True,
    )
for no, key in [(12, "net_income"), (13, "fcf"), (14, "cfo"), (15, "dividends")]:
    add(
        f"03-{no:02}",
        f"{key} / market cap * 100",
        lambda x, k=key: ratio(x.f(k), x.mcap, 100),
        key + ",close,shares",
        "%",
        "higher",
    )
block(
    "03-16",
    "(dividends + net cash buybacks + net debt repayment) / market cap * 100",
    "dividends,net_cash_buybacks,net_debt_repayment,market_cap",
    "CASH_CAPITAL_ACTIONS_REQUIRED",
    "%",
)
add(
    "03-17",
    "trailing PE / 3-year adjusted EPS CAGR in percentage points; positive PE and growth required",
    lambda x: ratio(ratio(x.mcap, x.f("net_income")), growth(x, "eps", 3, True)),
    "close,shares,net_income,eps",
    "x",
    "lower",
)
add(
    "03-19",
    "market cap / (current assets - total liabilities)",
    lambda x: ratio(x.mcap, x.f("current_assets") - (x.f("assets") - x.f("equity"))),
    "close,shares,current_assets,assets,equity",
    "x",
    "lower",
    True,
)
add(
    "03-20",
    "market cap / (cash - debt); positive net cash only",
    lambda x: ratio(x.mcap, x.f("cash") - x.f("debt")),
    "close,shares,cash,debt",
    "x",
    "lower",
    True,
)
for no, key in [(21, "pe"), (22, "pb"), (23, "ev_ebitda")]:
    block(
        f"03-{no:02}",
        f"{key} / contemporaneous point-in-time sector median {key} - 1",
        key + ",sector_peer_valuations",
        "POINT_IN_TIME_PEER_SERIES_REQUIRED",
        "ratio",
    )
for no, key in [(24, "pe"), (25, "pb"), (26, "ev_ebitda"), (28, "dividend_yield")]:
    block(
        f"03-{no:02}",
        f"midrank percentile of current {key} within 5 years of historically available daily {key}; no current-statement backfill",
        key + ",historical_daily_valuations",
        "HISTORICAL_VALUATION_SNAPSHOTS_REQUIRED",
        "percentile",
    )
block(
    "03-27",
    "reported earnings yield minus same-date 10-year government bond yield",
    "earnings_yield,bond_yield",
    "AUTHORIZED_BOND_SERIES_REQUIRED",
    "pp",
)
block(
    "03-29",
    "(sum forecast FCF/(1+WACC)^t + terminal value/(1+WACC)^N - net debt)/market cap -1; report scenarios separately",
    "forecast_fcf,wacc,terminal_growth,net_debt,market_cap",
    "EXPLICIT_SCENARIO_ASSUMPTIONS_REQUIRED",
    "%",
)
block(
    "03-30",
    "solve forecast growth g for DCF(g, WACC, terminal growth)=market cap; report root bounds and assumptions",
    "forecast_fcf,wacc,terminal_growth,market_cap",
    "EXPLICIT_SCENARIO_ASSUMPTIONS_REQUIRED",
    "%",
)

bs = {
    1: ("debt", "equity"),
    3: (None, "ebitda"),
    4: ("debt", "ebitda"),
    5: ("ebit", "interest"),
    6: ("ebitda", "interest"),
    8: ("current_assets", "current_liabilities"),
    10: ("cash", "current_liabilities"),
    12: ("cash", "assets"),
    19: ("cfo", "current_liabilities"),
    20: ("fcf", "debt"),
    23: ("capex", "revenue"),
    25: ("dividends", "fcf"),
    27: ("contingent_liabilities", "equity"),
    29: ("cfo", "cash_interest"),
}
for no, (a, b) in bs.items():
    add(
        f"04-{no:02}",
        f'{a or "(debt-cash)"} / {b}',
        lambda x, a=a, b=b: ratio(x.f(a) if a else x.f("debt") - x.f("cash"), x.f(b)),
        (a or "debt,cash") + "," + b,
        "x",
        "higher" if no in (5, 6, 8, 10, 12, 19, 20, 29) else "lower",
        True,
    )
add(
    "04-02",
    "(debt-cash)/equity",
    lambda x: ratio(x.f("debt") - x.f("cash"), x.f("equity")),
    "debt,cash,equity",
    "x",
    "lower",
    True,
)
add(
    "04-07",
    "CFO / (cash interest + scheduled principal repayments)",
    lambda x: ratio(x.f("cfo"), x.f("cash_interest") + x.f("repayments")),
    "cfo,cash_interest,repayments",
    "x",
    "higher",
    True,
)
add(
    "04-09",
    "(current assets-inventory)/current liabilities",
    lambda x: ratio(
        x.f("current_assets") - x.f("inventory"), x.f("current_liabilities")
    ),
    "current_assets,inventory,current_liabilities",
    "x",
    "higher",
    True,
)
add(
    "04-11",
    "(current assets-current liabilities)/revenue",
    lambda x: ratio(x.f("current_assets") - x.f("current_liabilities"), x.f("revenue")),
    "current_assets,current_liabilities,revenue",
    "x",
    "contextual",
    True,
)
add(
    "04-13",
    "equity-intangibles",
    lambda x: x.f("equity") - x.f("intangibles"),
    "equity,intangibles",
    "INR m",
    "higher",
)
add(
    "04-14",
    "current assets-current liabilities",
    lambda x: x.f("current_assets") - x.f("current_liabilities"),
    "current_assets,current_liabilities",
    "INR m",
    "contextual",
    True,
)
for no, a, b in [
    (15, "receivables", "revenue"),
    (16, "inventory", "cogs"),
    (17, "payables", "cogs"),
]:
    add(
        f"04-{no:02}",
        f"365 * average {a}/{b}",
        lambda x, a=a, b=b: ratio(x.avg(a), x.f(b), 365),
        a + "," + b,
        "days",
        "contextual",
        True,
    )
add(
    "04-18",
    "receivables days + inventory days - payables days",
    cycle,
    "receivables,inventory,payables,revenue,cogs",
    "days",
    "lower",
    True,
)
add(
    "04-21",
    "(debt-cash)/FCF",
    lambda x: ratio(x.f("debt") - x.f("cash"), x.f("fcf")),
    "debt,cash,fcf",
    "x",
    "lower",
    True,
)
add(
    "04-22",
    "latest reported fiscal 12-month CFO, no interpolation",
    lambda x: x.f("cfo"),
    "cfo",
    "INR m",
)
block(
    "04-24",
    "disclosed maintenance capex / total capex",
    "maintenance_capex,capex",
    "DISCLOSURE_REQUIRED",
)
block(
    "04-26",
    "contractual principal maturities within 12 months / total debt",
    "debt_maturity_schedule,debt",
    "MATURITY_SCHEDULE_REQUIRED",
    "%",
)
add(
    "04-28",
    "(debt + lease liabilities - cash) / EBITDA; debt input excludes leases",
    lambda x: ratio(
        x.f("debt") + x.f("lease_liabilities") - x.f("cash"), x.f("ebitda")
    ),
    "debt,lease_liabilities,cash,ebitda",
    "x",
    "lower",
    True,
)
add(
    "04-30",
    "sum(CFO,3y)/sum(capex+dividends+scheduled repayments,3y)",
    lambda x: ratio(
        sum(x.hist("cfo", 3)),
        sum(x.hist("capex", 3) + x.hist("dividends", 3) + x.hist("repayments", 3)),
    ),
    "cfo,capex,dividends,repayments",
    "x",
    "higher",
    True,
    "3 fiscal years",
)

# Daily technicals use explicit rolling horizons. Warm-up is never filled from future data.
for no, n in [(1, 14), (2, 7)]:
    add(
        f"05-{no:02}",
        f"100-100/(1+Wilder(avg gain,{n})/Wilder(avg loss,{n})); flat=50, no loss=100",
        lambda x, n=n: float(x.rsi_series(n)[-1]),
        "close",
        "index",
        "contextual",
        False,
        f"{n} sessions",
        (0, 100),
    )
add(
    "05-03",
    "EMA(close,12)-EMA(close,26)",
    lambda x: float(x.macd[-1]),
    "close",
    "INR",
    "contextual",
    False,
    "12/26 sessions",
)
add(
    "05-04",
    "MACD-EMA(MACD,9)",
    lambda x: float(x.macd_hist[-1]),
    "close",
    "INR",
    "contextual",
    False,
    "12/26/9 sessions",
)
add(
    "05-05",
    "OLS slope of last 5 MACD histogram values",
    lambda x: slope(require(x.macd_hist, 5)),
    "close",
    "INR/session",
    "contextual",
    False,
    "5 sessions",
)
for no, n in [(6, 20), (7, 50), (8, 100), (9, 200)]:
    add(
        f"05-{no:02}",
        f"(close/SMA(close,{n})-1)*100",
        lambda x, n=n: ratio(x.price - x.ma(n), x.ma(n), 100),
        "close",
        "%",
        "contextual",
        False,
        f"{n} sessions",
    )
for no, n in [(10, 9), (11, 21), (12, 50)]:
    add(
        f"05-{no:02}",
        f"(close/EMA(close,{n})-1)*100",
        lambda x, n=n: ratio(x.price - x.ema_close(n)[-1], x.ema_close(n)[-1], 100),
        "close",
        "%",
        "contextual",
        False,
        f"{n} sessions",
    )
for no, a, b in [(13, 20, 50), (14, 50, 200)]:
    add(
        f"05-{no:02}",
        f"sign(SMA({a})-SMA({b}))",
        lambda x, a=a, b=b: float(np.sign(x.ma(a) - x.ma(b))),
        "close",
        "state",
        "higher",
        False,
        f"{a}/{b} sessions",
        (-1, 1),
    )
for no, n in [(15, 20), (16, 50), (17, 200)]:
    add(
        f"05-{no:02}",
        f"(SMA({n})[t]/SMA({n})[t-5]-1)*100/5",
        lambda x, n=n: ratio(
            x.ma(n) - np.mean(require(x.c[:-5], n)), np.mean(require(x.c[:-5], n)), 20
        ),
        "close",
        "%/session",
        "higher",
        False,
        f"{n}+5 sessions",
    )
for no, upper in [(18, True), (19, False)]:
    add(
        f"05-{no:02}",
        f'(close/(SMA20 {"+" if upper else "-"} 2*population std20)-1)*100',
        lambda x, u=upper: ratio(x.price - x.band(u), x.band(u), 100),
        "close",
        "%",
        "contextual",
        False,
        "20 sessions",
    )
add(
    "05-20",
    "(upper Bollinger-lower Bollinger)/SMA20*100",
    lambda x: ratio(4 * x.std(20), x.ma(20), 100),
    "close",
    "%",
    "contextual",
    False,
    "20 sessions",
)
add(
    "05-21",
    "(close-lower Bollinger)/(upper-lower)",
    lambda x: ratio(x.price - x.band(False), 4 * x.std(20)),
    "close",
    "ratio",
    "contextual",
    False,
    "20 sessions",
)
for no, k in [(22, 2), (23, 0), (24, 1)]:
    add(
        f"05-{no:02}",
        (
            "Wilder14(abs(DI+ - DI-)/(DI+ + DI-)*100)"
            if no == 22
            else "100*Wilder14(directional movement)/Wilder14(true range)"
        ),
        lambda x, k=k: float(x.directional[k][-1]),
        "high,low,close",
        "index",
        "contextual",
        False,
        "14 sessions",
        (0, 100),
    )
add(
    "05-25",
    "100*(close-lowest low14)/(highest high14-lowest low14)",
    lambda x: x.stoch(),
    "high,low,close",
    "index",
    "contextual",
    False,
    "14 sessions",
    (0, 100),
)
add(
    "05-26",
    "mean of last 3 stochastic K(14)",
    lambda x: float(np.mean([x.stoch(i) for i in range(3)])),
    "high,low,close",
    "index",
    "contextual",
    False,
    "14+2 sessions",
    (0, 100),
)
add(
    "05-27",
    "100*(RSI14-min(RSI14,14))/(max(RSI14,14)-min(RSI14,14))",
    lambda x: ratio(
        x.rsi_series(14)[-1] - min(require(x.rsi_series(14), 14)),
        np.ptp(require(x.rsi_series(14), 14)),
        100,
    ),
    "close",
    "index",
    "contextual",
    False,
    "14 RSI observations",
    (0, 100),
)
add(
    "05-28",
    "stochastic K14 minus 100",
    lambda x: x.stoch() - 100,
    "high,low,close",
    "index",
    "contextual",
    False,
    "14 sessions",
    (-100, 0),
)


def cci(x):
    tp = require((x.h + x.l + x.c) / 3, 20)
    return ratio(tp[-1] - tp.mean(), np.mean(abs(tp - tp.mean())) * 0.015)


add(
    "05-29",
    "(typical price-SMA20 typical price)/(0.015*mean absolute deviation20)",
    cci,
    "high,low,close",
    "index",
    "contextual",
    False,
    "20 sessions",
)
for no, n in [(30, 10), (31, 20), (32, 60)]:
    add(
        f"05-{no:02}",
        f"(close[t]/close[t-{n}]-1)*100",
        lambda x, n=n: x.ret(n),
        "close",
        "%",
        "higher",
        False,
        f"{n} sessions",
    )
add(
    "05-33",
    "(close[t-21]/close[t-252]-1)*100; omit recent month",
    lambda x: ratio(require(x.c, 253)[-22] - x.c[-253], x.c[-253], 100),
    "close",
    "%",
    "higher",
    False,
    "252 minus 21 sessions",
)
add(
    "05-34",
    "(close/min(low,252)-1)*100",
    lambda x: ratio(x.price - min(require(x.l, 252)), min(require(x.l, 252)), 100),
    "low,close",
    "%",
    "contextual",
    False,
    "252 sessions",
)
add(
    "05-35",
    "(max(high,252)-close)/max(high,252)*100",
    lambda x: ratio(max(require(x.h, 252)) - x.price, max(require(x.h, 252)), 100),
    "high,close",
    "%",
    "contextual",
    False,
    "252 sessions",
)
for no, n in [(36, 20), (37, 55)]:
    add(
        f"05-{no:02}",
        f"1 if close > highest high of previous {n} sessions else 0; exclude today",
        lambda x, n=n: float(x.price > max(require(x.h[:-1], n))),
        "high,close",
        "flag",
        "higher",
        False,
        f"{n} preceding sessions",
        (0, 1),
    )
add(
    "05-38",
    "(close/min(previous lows,20)-1)*100",
    lambda x: ratio(
        x.price - min(require(x.l[:-1], 20)), min(require(x.l[:-1], 20)), 100
    ),
    "low,close",
    "%",
    "contextual",
    False,
    "20 preceding sessions",
)
add(
    "05-39",
    "(max(previous highs,20)/close-1)*100",
    lambda x: ratio(max(require(x.h[:-1], 20)) - x.price, x.price, 100),
    "high,close",
    "%",
    "contextual",
    False,
    "20 preceding sessions",
)
add(
    "05-40",
    "100*Wilder14(true range)/close",
    lambda x: ratio(wilder(x.tr, 14)[-1], x.price, 100),
    "high,low,close",
    "%",
    "lower",
    False,
    "14 sessions",
)


def mid(x, n, shift=0):
    h = x.h[:-shift] if shift else x.h
    l = x.l[:-shift] if shift else x.l
    return (max(require(h, n)) + min(require(l, n))) / 2


add(
    "05-41",
    "(midrange9-midrange26)/close*100",
    lambda x: ratio(mid(x, 9) - mid(x, 26), x.price, 100),
    "high,low,close",
    "%",
    "contextual",
    False,
    "9/26 sessions",
)


def cloud(x):
    a = (mid(x, 9, 26) + mid(x, 26, 26)) / 2
    b = mid(x, 52, 26)
    return 1.0 if x.price > max(a, b) else -1.0 if x.price < min(a, b) else 0.0


add(
    "05-42",
    "+1 above, -1 below, 0 within cloud using spans calculated 26 sessions earlier",
    cloud,
    "high,low,close",
    "state",
    "higher",
    False,
    "52+26 sessions",
    (-1, 1),
)


def psar(x):
    h, l = require(x.h, 200), require(x.l, 200)
    bull = True
    sar = l[0]
    ep = h[0]
    af = 0.02
    for i in range(1, len(h)):
        sar += af * (ep - sar)
        if bull:
            sar = min(sar, l[i - 1], l[max(0, i - 2)])
            if l[i] < sar:
                bull = False
                sar = ep
                ep = l[i]
                af = 0.02
            elif h[i] > ep:
                ep = h[i]
                af = min(0.2, af + 0.02)
        else:
            sar = max(sar, h[i - 1], h[max(0, i - 2)])
            if h[i] > sar:
                bull = True
                sar = ep
                ep = h[i]
                af = 0.02
            elif l[i] < ep:
                ep = l[i]
                af = min(0.2, af + 0.02)
    return ratio(x.price - sar, x.price, 100)


add(
    "05-43",
    "200-session initialized Parabolic SAR, AF .02 step .02 max .20; (close-SAR)/close*100",
    psar,
    "high,low,close",
    "%",
    "contextual",
    False,
    "200-session warm-up",
)
for no, high in [(44, True), (45, False)]:
    add(
        f"05-{no:02}",
        f'100*(25-sessions since latest {"highest high" if high else "lowest low"})/25 over 26 observations',
        lambda x, h=high: float(
            (
                25
                - (
                    np.argmax(require(x.h, 26)[::-1])
                    if h
                    else np.argmin(require(x.l, 26)[::-1])
                )
            )
            / 25
            * 100
        ),
        "high,low",
        "index",
        "contextual",
        False,
        "25 sessions",
        (0, 100),
    )


def ultimate(x):
    prev = x.c[:-1]
    bp = x.c[1:] - np.minimum(x.l[1:], prev)
    tr = np.maximum(x.h[1:], prev) - np.minimum(x.l[1:], prev)
    return (
        100
        * sum(
            w * ratio(sum(require(bp, n)), sum(require(tr, n)))
            for w, n in [(4, 7), (2, 14), (1, 28)]
        )
        / 7
    )


add(
    "05-46",
    "100*(4*sumBP7/sumTR7+2*sumBP14/sumTR14+sumBP28/sumTR28)/7",
    ultimate,
    "high,low,close",
    "index",
    "contextual",
    False,
    "28 sessions",
    (0, 100),
)


def tsi(x):
    d = np.diff(x.c)
    return ratio(ema(ema(d, 25)[24:], 13)[-1], ema(ema(abs(d), 25)[24:], 13)[-1], 100)


add(
    "05-47",
    "100*EMA13(EMA25(delta close))/EMA13(EMA25(abs(delta close)))",
    tsi,
    "close",
    "index",
    "contextual",
    False,
    "25/13 sessions",
    (-100, 100),
)
add(
    "05-48",
    "(close-(EMA20-2*ATR20))/(4*ATR20)",
    lambda x: ratio(
        x.price - (x.ema_close(20)[-1] - 2 * wilder(x.tr, 20)[-1]),
        4 * wilder(x.tr, 20)[-1],
    ),
    "high,low,close",
    "ratio",
    "contextual",
    False,
    "20 sessions",
)
add(
    "05-49",
    "(close-min(low,20))/(max(high,20)-min(low,20))",
    lambda x: ratio(
        x.price - min(require(x.l, 20)), max(require(x.h, 20)) - min(require(x.l, 20))
    ),
    "high,low,close",
    "ratio",
    "contextual",
    False,
    "20 sessions",
    (0, 1),
)


def monthly(x):
    last = {
        b["date"][:7]: b["close"]
        for b in x.data.bars[:-1]
        if b["date"][:7] != x.data.bars[-1]["date"][:7]
    }
    a = np.array(list(last.values()))
    require(a, 12)
    return sum(a[-1] > np.mean(a[-n:]) for n in (3, 6, 12)) / 3 * 100


add(
    "05-50",
    "percent of 3,6,12 completed-month SMAs below latest completed month close",
    monthly,
    "close,date",
    "%",
    "higher",
    False,
    "12 completed months",
    (0, 100),
)

for no, n in [(1, 20), (2, 60)]:
    add(
        f"06-{no:02}",
        f"mean(close*volume,{n})",
        lambda x, n=n: float(np.mean(require(x.c * x.v, n))),
        "close,volume",
        "INR",
        "higher",
        False,
        f"{n} sessions",
    )
add(
    "06-03",
    "mean(volume,20)",
    lambda x: float(np.mean(require(x.v, 20))),
    "volume",
    "shares",
    "higher",
    False,
    "20 sessions",
)
add(
    "06-04",
    "today volume / mean(previous 20 sessions volume)",
    lambda x: ratio(x.v[-1], np.mean(require(x.v[:-1], 20))),
    "volume",
    "x",
    "contextual",
    False,
    "1 vs previous 20 sessions",
)
add(
    "06-05",
    "mean(last5 volume)/mean(previous20 volume)",
    lambda x: ratio(np.mean(require(x.v, 5)), np.mean(require(x.v[:-5], 20))),
    "volume",
    "x",
    "contextual",
    False,
    "5 vs preceding 20 sessions",
)
add(
    "06-06",
    "OLS slope(volume,20)/mean(volume,20)*100",
    lambda x: ratio(slope(require(x.v, 20)), np.mean(require(x.v, 20)), 100),
    "volume",
    "%/session",
    "contextual",
    False,
    "20 sessions",
)
add(
    "06-07",
    "population std(close*volume,20)/mean(close*volume,20)*100; INR traded-value variation",
    lambda x: ratio(
        np.std(require(x.c * x.v, 20)), np.mean(require(x.c * x.v, 20)), 100
    ),
    "close,volume",
    "%",
    "lower",
    False,
    "20 sessions",
)
block(
    "06-08",
    "100*(best ask-best bid)/midquote; simultaneous executable quotes",
    "bid,ask,quote_timestamp",
    "LICENSED_QUOTES_REQUIRED",
    "%",
)
add(
    "06-09",
    "mean(abs(daily return)/(close*volume),20)*1e9",
    lambda x: float(np.mean(require(abs(x.r) / (x.c[1:] * x.v[1:]), 20)) * 1e9),
    "close,volume",
    "per INR bn",
    "lower",
    False,
    "20 sessions",
)
add(
    "06-10",
    "mean(volume,20)/(diluted shares*1e6*(1-promoter ownership/100))*100",
    lambda x: ratio(
        np.mean(require(x.v, 20)),
        x.f("shares") * 1e6 * (1 - x.own("promoter") / 100),
        100,
    ),
    "volume,shares,promoter",
    "%",
    "contextual",
    False,
    "20 sessions",
)
block(
    "06-11",
    "delivered shares / traded shares * 100",
    "delivered_volume,volume",
    "LICENSED_DELIVERY_DATA_REQUIRED",
    "%",
)
block(
    "06-12",
    "OLS slope of 20 daily delivery percentages",
    "delivery_percentage",
    "LICENSED_DELIVERY_DATA_REQUIRED",
    "pp/session",
)
add(
    "06-13",
    "OLS slope over last20 of cumulative sign(delta close)*volume",
    lambda x: slope(require(np.cumsum(np.sign(np.diff(x.c)) * x.v[1:]), 20)),
    "close,volume",
    "shares/session",
    "contextual",
    False,
    "20 sessions",
)


def money_multiplier(x):
    return np.divide(
        2 * x.c - x.l - x.h, x.h - x.l, out=np.zeros_like(x.c), where=x.h > x.l
    )


add(
    "06-14",
    "OLS slope over last20 of cumulative ((2*close-low-high)/(high-low))*volume; zero range contributes zero",
    lambda x: slope(require(np.cumsum(money_multiplier(x) * x.v), 20)),
    "high,low,close,volume",
    "shares/session",
    "contextual",
    False,
    "20 sessions",
)
add(
    "06-15",
    "sum(money flow multiplier*volume,20)/sum(volume,20)",
    lambda x: ratio(sum(require(money_multiplier(x) * x.v, 20)), sum(require(x.v, 20))),
    "high,low,close,volume",
    "ratio",
    "contextual",
    False,
    "20 sessions",
    (-1, 1),
)


def mfi(x):
    tp = (x.h + x.l + x.c) / 3
    d = np.diff(tp)
    v = tp[1:] * x.v[1:]
    pos = sum(require(np.where(d > 0, v, 0), 14))
    neg = sum(require(np.where(d < 0, v, 0), 14))
    if neg == 0:
        return 50.0 if pos == 0 else 100.0
    return 100 - 100 / (1 + pos / neg)


add(
    "06-16",
    "100-100/(1+positive typical-price money flow14/negative flow14); flat=50",
    mfi,
    "high,low,close,volume",
    "index",
    "contextual",
    False,
    "14 sessions",
    (0, 100),
)
block(
    "06-17",
    "(last price/sum(trade price*trade volume)/sum(trade volume)-1)*100, session reset",
    "intraday_trades",
    "LICENSED_INTRADAY_REQUIRED",
    "%",
)
add(
    "06-18",
    "100*sum(daily return*volume,20)/sum(volume,20)",
    lambda x: ratio(sum(require(x.r * x.v[1:], 20)), sum(require(x.v[1:], 20)), 100),
    "close,volume",
    "%",
    "higher",
    False,
    "20 sessions",
)
add(
    "06-19",
    "1 if close breaks prior20 high AND volume > 1.5*mean(prior20 volume)",
    lambda x: float(
        x.price > max(require(x.h[:-1], 20))
        and x.v[-1] > 1.5 * np.mean(require(x.v[:-1], 20))
    ),
    "high,close,volume",
    "flag",
    "higher",
    False,
    "20 preceding sessions",
    (0, 1),
)
block(
    "06-20",
    "assumed impact coefficient * daily volatility * sqrt(assumed order INR / ADV20); model estimate, not quote",
    "order_size,impact_coefficient,volatility,adv20",
    "EXPLICIT_IMPACT_ASSUMPTIONS_REQUIRED",
    "% estimate",
)

for no, key in [
    (1, "promoter"),
    (3, "pledged"),
    (5, "dii"),
    (7, "fii"),
    (9, "mf"),
    (10, "retail"),
]:
    add(
        f"07-{no:02}",
        f"latest disclosed {key} percent",
        lambda x, k=key: float(x.own(k)),
        key,
        "%",
        "lower" if no == 3 else "contextual",
        False,
        "latest published ownership",
        (0, 100),
    )
for no, key in [(2, "promoter"), (4, "pledged"), (6, "dii"), (8, "fii")]:
    add(
        f"07-{no:02}",
        f"{key} percent minus value 4 quarters earlier; annual same-quarter snapshots",
        lambda x, k=key: float(x.own(k) - x.own(k, 1)),
        key,
        "pp",
        "lower" if no == 4 else "contextual",
        False,
        "4 quarters",
    )
block(
    "07-11",
    "1 if disclosed public float meets issuer-specific reviewed statutory threshold; null until applicable rule supplied",
    "public_float,issuer_threshold",
    "REVIEWED_ISSUER_RULE_REQUIRED",
    "flag",
)
block(
    "07-12",
    "sum of squared disclosed major holder ownership fractions; report disclosure threshold",
    "major_holder_positions",
    "SHAREHOLDER_REGISTER_REQUIRED",
    "HHI",
)
add(
    "07-13",
    "independent board members / total board *100",
    lambda x: ratio(x.own("board_independent"), x.own("board_total"), 100),
    "board_independent,board_total",
    "%",
    "contextual",
    False,
    "latest annual disclosure",
    (0, 100),
)
gov = {
    14: (
        "100*attended independent-director meetings/eligible meetings",
        "director_attendance",
        "%",
    ),
    15: (
        "1 if qualified/adverse/disclaimer audit opinion in latest report, else 0; only with reviewed full report",
        "audit_opinion",
        "flag",
    ),
    16: (
        "1 if auditor resignation disclosed within trailing 12 months",
        "auditor_resignation_events",
        "flag",
    ),
    17: (
        "disclosed related-party transaction amount / revenue *100; perimeter disclosed",
        "related_party_transactions,revenue",
        "%",
    ),
    18: (
        "count distinct disclosed enforcement cases initiated in trailing 12 months",
        "enforcement_events",
        "count",
    ),
    19: (
        "disclosed insider purchase INR minus sale INR in trailing 90 days",
        "insider_trade_disclosures",
        "INR",
    ),
    20: (
        "actual annual report publication date minus reviewed issuer filing deadline; days overdue",
        "report_date,filing_deadline",
        "days",
    ),
}
for no, (formula, inputs, unit) in gov.items():
    block(f"07-{no:02}", formula, inputs, "REVIEWED_DISCLOSURE_REQUIRED", unit)

sector = {
    1: (
        "stock21-session return minus sector index21 return",
        "close,sector_close",
        "pp",
    ),
    2: (
        "stock63-session return minus sector index63 return",
        "close,sector_close",
        "pp",
    ),
    3: (
        "stock252-session return minus sector index252 return",
        "close,sector_close",
        "pp",
    ),
    4: (
        "median latest known annual earnings growth of point-in-time sector members",
        "peer_earnings_growth",
        "%",
    ),
    5: ("median latest known ROCE of applicable sector members", "peer_roce", "%"),
    6: ("company PE/sector median positive PE-1", "peer_pe,company_pe", "%"),
    7: (
        "fraction contemporaneous sector constituents above their SMA200 *100",
        "sector_membership,peer_close",
        "%",
    ),
    8: ("revenue-weighted disclosed annual sector revenue growth", "peer_revenue", "%"),
    9: (
        "stock126-session return minus benchmark126 return",
        "close,benchmark_close",
        "pp",
    ),
    10: (
        "stock252-session annualized volatility / benchmark252-session volatility",
        "close,benchmark_close",
        "x",
    ),
    11: (
        "latest official RBI policy repo observation available by cutoff",
        "repo_rate",
        "%",
    ),
    12: ("latest authorized same-day 10-year sovereign bond yield", "bond_yield", "%"),
    13: ("latest published official headline CPI YoY change", "cpi_yoy", "%"),
    14: (
        "OLS stock excess monthly return on changes in INR effective exchange rate; >=36 aligned months, report coefficient only",
        "close,inr_effective_rate",
        "beta",
    ),
    15: (
        "OLS stock monthly return on disclosed input commodity basket returns; >=36 months, report coefficient",
        "close,commodity_basket",
        "beta",
    ),
}
for no, (formula, inputs, unit) in sector.items():
    block(f"08-{no:02}", formula, inputs, "AUTHORIZED_REFERENCE_SERIES_REQUIRED", unit)
add(
    "08-09",
    "stock126-session return minus synthetic benchmark126-session return",
    lambda x: x.ret(126)
    - ratio(require(x.benchmark, 127)[-1] - x.benchmark[-127], x.benchmark[-127], 100),
    "close,benchmark_close",
    "pp",
    "higher",
    False,
    "126 sessions",
)
add(
    "08-10",
    "std(stock daily returns252)/std(benchmark daily returns252)",
    lambda x: ratio(
        np.std(require(x.r, 252), ddof=1), np.std(require(x.br, 252), ddof=1)
    ),
    "close,benchmark_close",
    "x",
    "contextual",
    False,
    "252 sessions",
)

for no, n in [(1, 20), (2, 60), (3, 252)]:
    add(
        f"09-{no:02}",
        f"sample std(simple daily return,{n})*sqrt(252)*100",
        lambda x, n=n: float(np.std(require(x.r, n), ddof=1) * np.sqrt(252) * 100),
        "close",
        "%",
        "lower",
        False,
        f"{n} sessions",
    )
add(
    "09-04",
    "sqrt(mean(min(daily return,0)^2),252)*sqrt(252)*100; MAR=0",
    lambda x: float(
        np.sqrt(np.mean(np.minimum(require(x.r, 252), 0) ** 2)) * np.sqrt(252) * 100
    ),
    "close",
    "%",
    "lower",
    False,
    "252 sessions",
)
add(
    "09-05",
    "sample covariance(stock,synthetic benchmark,252)/sample variance(benchmark,252)",
    lambda x: ratio(
        np.cov(require(x.r, 252), require(x.br, 252), ddof=1)[0, 1],
        np.var(require(x.br, 252), ddof=1),
    ),
    "close,benchmark_close",
    "beta",
    "contextual",
    False,
    "252 sessions",
)
block(
    "09-06",
    "covariance(stock,sector daily returns252)/variance(sector returns252)",
    "close,sector_close",
    "AUTHORIZED_SECTOR_INDEX_REQUIRED",
    "beta",
)
add(
    "09-07",
    "Pearson correlation of 252 aligned stock/benchmark returns",
    lambda x: float(np.corrcoef(require(x.r, 252), require(x.br, 252))[0, 1]),
    "close,benchmark_close",
    "correlation",
    "contextual",
    False,
    "252 sessions",
    (-1, 1),
)
for no, n in [(8, 252), (9, 756)]:
    add(
        f"09-{no:02}",
        f"min(close/running maximum close-1)*100 over {n}+1 prices",
        lambda x, n=n: max_drawdown(require(x.c, n + 1)),
        "close",
        "%",
        "higher",
        False,
        f"{n} sessions",
        (-100, 0),
    )


def recovery(x):
    a = require(x.c, 757)
    peak = a[0]
    underwater = 0
    longest = 0
    for v in a[1:]:
        if v >= peak:
            peak = v
            underwater = 0
        else:
            underwater += 1
            longest = max(longest, underwater)
    return float(longest)


add(
    "09-10",
    "longest underwater duration in last756 sessions, including unfinished spell",
    recovery,
    "close",
    "sessions",
    "lower",
    False,
    "756 sessions",
)
add(
    "09-11",
    "max(0,-linear 5th percentile daily return252)*100; positive loss convention",
    lambda x: max(0.0, -float(np.quantile(require(x.r, 252), 0.05)) * 100),
    "close",
    "% loss",
    "lower",
    False,
    "252 sessions",
)


def cvar(x):
    r = require(x.r, 252)
    return max(0.0, -float(np.mean(r[r <= np.quantile(r, 0.05)])) * 100)


add(
    "09-12",
    "max(0,-mean(return<=5th percentile))*100 over252 returns",
    cvar,
    "close",
    "% loss",
    "lower",
    False,
    "252 sessions",
)
add(
    "09-13",
    "mean(daily return252)/sample std252*sqrt(252); explicit risk-free=0 assumption",
    lambda x: ratio(
        np.mean(require(x.r, 252)), np.std(require(x.r, 252), ddof=1), np.sqrt(252)
    ),
    "close",
    "x",
    "higher",
    False,
    "252 sessions",
)
add(
    "09-14",
    "mean(daily return252)/sqrt(mean(min(return,0)^2))*sqrt(252); MAR=0",
    lambda x: ratio(
        np.mean(require(x.r, 252)),
        np.sqrt(np.mean(np.minimum(require(x.r, 252), 0) ** 2)),
        np.sqrt(252),
    ),
    "close",
    "x",
    "higher",
    False,
    "252 sessions",
)
add(
    "09-15",
    "3-year compounded CAGR / absolute max drawdown3y",
    lambda x: ratio(
        (ratio(x.price, require(x.c, 757)[0]) ** (1 / 3) - 1) * 100,
        abs(max_drawdown(require(x.c, 757))),
    ),
    "close",
    "x",
    "higher",
    False,
    "756 sessions",
)
add(
    "09-16",
    "sample std(stock daily return - benchmark return,252)*sqrt(252)*100",
    lambda x: float(
        np.std(require(x.r, 252) - require(x.br, 252), ddof=1) * np.sqrt(252) * 100
    ),
    "close,benchmark_close",
    "%",
    "lower",
    False,
    "252 sessions",
)


def capture(x, up):
    a, b = require(x.r, 252), require(x.br, 252)
    mask = b > 0 if up else b < 0
    if not mask.any():
        raise Missing("NO_CAPTURE_OBSERVATIONS")
    stock = float(np.prod(1 + a[mask]) - 1)
    bench = float(np.prod(1 + b[mask]) - 1)
    if bench == 0:
        raise Missing("ZERO_DENOMINATOR")
    return stock / bench * 100


for no, up in [(17, True), (18, False)]:
    add(
        f"09-{no:02}",
        f'compounded stock return / compounded benchmark return on benchmark {"up" if up else "down"} days *100',
        lambda x, u=up: capture(x, u),
        "close,benchmark_close",
        "%",
        "contextual",
        False,
        "252 sessions",
    )
add(
    "09-19",
    "fraction of last252 absolute overnight open/previous-close gaps >2% *100",
    lambda x: float(np.mean(abs(require(x.o[1:] / x.c[:-1] - 1, 252)) > 0.02) * 100),
    "open,close",
    "%",
    "lower",
    False,
    "252 sessions",
    (0, 100),
)
block(
    "09-20",
    "annualized volatility * sqrt(1+assumed liquidation INR / ADV20); scenario estimate",
    "volatility,adv20,assumed_liquidation_size",
    "EXPLICIT_LIQUIDATION_ASSUMPTION_REQUIRED",
    "% estimate",
)

events = {
    1: (
        "(actual adjusted EPS-consensus adjusted EPS)/abs(consensus)*100",
        "actual_eps,licensed_consensus_eps",
        "%",
    ),
    2: (
        "sign(actual adjusted EPS-consensus EPS); dates and basis aligned",
        "actual_eps,licensed_consensus_eps",
        "state",
    ),
    3: (
        "1 for independently reviewed material split, merger, dividend or capital-action event in trailing90 days",
        "corporate_actions,materiality_policy",
        "flag",
    ),
    4: (
        "reviewed event taxonomy of latest exchange filing; no executable instructions",
        "exchange_filing,reviewed_event_taxonomy",
        "category",
    ),
    5: (
        "reviewed positive-minus-negative sentence count / classified sentence count; retain review and model version",
        "material_announcement,reviewed_sentiment_labels",
        "score",
    ),
    6: (
        "latest material-announcement sentiment minus preceding reviewed announcement sentiment",
        "reviewed_announcement_sentiments",
        "score",
    ),
    7: (
        "source-deduplicated mean reviewed sentiment of licensed news available in last7 calendar days",
        "licensed_news,reviewed_sentiment_labels",
        "score",
    ),
    8: (
        "source-deduplicated mean reviewed sentiment of licensed news available in last30 calendar days",
        "licensed_news,reviewed_sentiment_labels",
        "score",
    ),
    9: (
        "(latest comparable disclosed guidance midpoint-prior midpoint)/abs(prior midpoint)*100",
        "guidance_disclosures",
        "%",
    ),
    10: (
        "1 if reviewed material litigation/enforcement disclosure within trailing12 months; absence requires complete reviewed coverage",
        "litigation_disclosures,coverage_attestation",
        "flag",
    ),
}
for no, (formula, inputs, unit) in events.items():
    block(f"10-{no:02}", formula, inputs, "REVIEWED_EVENT_SOURCE_REQUIRED", unit)

assert len(REGISTRY) == 270
assert [sum(m.category == c for m in REGISTRY.values()) for c in CATEGORIES] == COUNTS
assert all(m.formula and m.inputs for m in REGISTRY.values())


def metric_sources(metric, context):
    if metric.calculate is None:
        return []
    symbol = context.data.instrument.get("symbol", "unknown")
    source = context.data.instrument.get("source_id", DATASET_VERSION)
    if source == "upstox":
        source += ":" + context.data.instrument.get(
            "snapshot_id", context.data.instrument.get("retrieved_at", "unknown")
        )
    refs = []
    if metric.id[:2] in ("01", "02", "03", "04"):
        refs = [
            f'{source}:{symbol}:reported_financials:{f["period_end"]}'
            for f in context.data.financials
        ]
    if (
        set(metric.inputs)
        & {"close", "open", "high", "low", "volume", "date", "benchmark_close"}
        and context.data.bars
    ):
        refs.append(f'{source}:{symbol}:ohlcv:{context.data.bars[-1]["date"]}')
    if metric.id[:2] == "07" and context.data.ownership:
        refs.extend(
            f'{source}:{symbol}:ownership:{o["period_end"]}'
            for o in context.data.ownership[-2:]
        )
    if (
        "benchmark_close" in metric.inputs
        and context.benchmark is not None
        and context.data.bars
    ):
        refs.append(
            f'{DATASET_VERSION}:universe:equal_weight_index:{context.data.bars[-1]["date"]}'
        )
    return refs


def compute(metric: Metric, context: Context) -> dict:
    result = {
        "id": metric.id,
        "name": metric.name,
        "category": metric.category,
        "unit": metric.unit,
        "value": None,
        "validity_status": "unavailable",
        "reason": None,
        "version": "1.0.0",
        "data_status": context.data.instrument["data_status"],
        "period_end": (
            context.data.financials[-1]["period_end"]
            if context.data.financials
            else None
        ),
        "as_of": context.data.bars[-1]["date"] if context.data.bars else None,
        "source_refs": metric_sources(metric, context),
    }
    if metric.non_financial and context.data.instrument["sector"] in (
        "Banking",
        "NBFC",
        "Insurance",
    ):
        return result | {
            "validity_status": "not_applicable",
            "reason": "FINANCIAL_SECTOR_REQUIRES_ALTERNATIVE_MODEL",
        }
    if metric.calculate is None:
        return result | {"reason": metric.unavailable_reason}
    try:
        value = float(metric.calculate(context))
        if not math.isfinite(value):
            raise Missing("NON_FINITE_RESULT")
        lo, hi = metric.expected_range
        if (lo is not None and value < lo - 1e-8) or (
            hi is not None and value > hi + 1e-8
        ):
            raise Missing("OUT_OF_EXPECTED_RANGE")
        return result | {"value": round(value, 8), "validity_status": "valid"}
    except (
        Missing,
        IndexError,
        KeyError,
        ZeroDivisionError,
        TypeError,
        ValueError,
    ) as e:
        reason = str(e) if isinstance(e, Missing) else "MISSING_OR_INVALID_INPUT"
        return result | {"reason": reason}


def compute_all(context: Context) -> list[dict]:
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        return [compute(m, context) for m in REGISTRY.values()]
