"""All IDs receive null/metadata checks; analytic references cover 192 numerical formulas.

Flat prices and unchanged statements have independently known zero-change values.
Nontrivial recursive indicator references are tested separately against invariant paths.
These checks do not replace an independent financial-methodology review.
"""

from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
import math
import numpy as np
import pytest
from alpha.data import adapter, Dataset, adjusted_for_split
from alpha.metrics import (
    REGISTRY,
    CATEGORIES,
    COUNTS,
    Context,
    compute,
    compute_all,
    ratio,
    rsi,
    ema,
    wilder,
)
from alpha.scoring import score, rank_value, WEIGHTS


@pytest.fixture(scope="module")
def real_context():
    d = adapter.load("TCS")
    return Context(d, np.array([b["close"] for b in d.bars]))


@pytest.fixture(scope="module")
def flat_context():
    f = {
        "revenue": 1000.0,
        "net_income": 100.0,
        "equity": 500.0,
        "assets": 1000.0,
        "debt": 100.0,
        "cash": 50.0,
        "intangibles": 100.0,
        "gross_profit": 400.0,
        "ebitda": 200.0,
        "ebit": 150.0,
        "pretax": 140.0,
        "cfo": 120.0,
        "capex": 20.0,
        "fcf": 100.0,
        "receivables": 100.0,
        "inventory": 80.0,
        "payables": 60.0,
        "current_assets": 300.0,
        "current_liabilities": 150.0,
        "fixed_assets": 400.0,
        "cogs": 600.0,
        "employees": 100.0,
        "shares": 10.0,
        "eps": 10.0,
        "bvps": 50.0,
        "dps": 3.0,
        "interest": 10.0,
        "dividends": 30.0,
        "invested_capital": 550.0,
        "capital_employed": 850.0,
        "nopat": 112.5,
        "lease_liabilities": 6.0,
        "cash_interest": 8.0,
        "repayments": 13.0,
        "contingent_liabilities": 20.0,
    }
    fs = [
        dict(
            f, year=y, period_end=f"{y}-03-31", published_at=f"{y}-05-25T12:00:00+00:00"
        )
        for y in range(2013, 2027)
    ]
    days = []
    d = date(2022, 1, 3)
    while len(days) < 1000:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += timedelta(days=1)
    bars = [
        {
            "date": d,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1000.0,
            "published_at": d + "T12:00:00+00:00",
        }
        for d in days
    ]
    own = [
        dict(
            promoter=50.0,
            pledged=2.0,
            dii=15.0,
            fii=10.0,
            mf=8.0,
            retail=25.0,
            board_independent=6.0,
            board_total=10.0,
            period_end=f"{y}-06-30",
            published_at=f"{y}-07-21T12:00:00+00:00",
        )
        for y in (2025, 2026)
    ]
    return Context(
        Dataset(
            {"symbol": "TEST", "sector": "Industrials", "data_status": "simulated"},
            bars,
            fs,
            own,
        ),
        np.full(1000, 100.0),
    )


def test_registry_exact_counts():
    assert len(REGISTRY) == 270
    assert [
        sum(m.category == c for m in REGISTRY.values()) for c in CATEGORIES
    ] == COUNTS
    assert sum(m.calculate is not None for m in REGISTRY.values()) == 210


def test_source_references_distinguish_price_statements_and_ownership(real_context):
    pe = compute(REGISTRY["03-01"], real_context)
    assert any(":ohlcv:" in r for r in pe["source_refs"])
    assert any(":reported_financials:" in r for r in pe["source_refs"])
    ownership = compute(REGISTRY["07-01"], real_context)
    assert ownership["source_refs"] and all(
        ":ownership:" in r for r in ownership["source_refs"]
    )
    assert compute(REGISTRY["03-02"], real_context)["source_refs"] == []


@pytest.mark.parametrize("id", list(REGISTRY))
def test_every_definition_and_fixture_contract(id, real_context):
    m = REGISTRY[id]
    spec = m.spec()
    result = compute(m, real_context)
    for key in (
        "formula",
        "inputs",
        "description",
        "economic_rationale",
        "financial_basis",
        "source_classes",
        "horizon",
        "lag_policy",
        "update_cadence",
        "unit",
        "applicable_sectors",
        "expected_range",
        "missingness_rule",
        "outlier_treatment",
        "normalization_rule",
        "version",
        "calculation_code",
        "test_reference",
    ):
        assert key in spec and spec[key] is not None
    if result["value"] is None:
        assert result["reason"]
    else:
        assert math.isfinite(result["value"]) and result["validity_status"] == "valid"
    if m.calculate is None:
        assert result["value"] is None and result["reason"] == m.unavailable_reason


@pytest.mark.parametrize("id", list(REGISTRY))
def test_every_metric_missing_inputs_returns_explicit_null(id):
    empty = Context(
        Dataset(
            {"symbol": "EMPTY", "sector": "Industrials", "data_status": "unavailable"},
            [],
            [],
            [],
        )
    )
    with np.errstate(all="ignore"):
        result = compute(REGISTRY[id], empty)
    assert result["value"] is None and result["reason"]


# Independent analytic values for stationary statements/prices, not recorded engine outputs.
EXPECTED = {
    "01-01": 20,
    "01-02": 20,
    "01-03": 17.6470588235,
    "01-04": 17.6470588235,
    "01-05": 20.4545454545,
    "01-07": 10,
    "01-08": 11.1111111111,
    "01-09": 40,
    "01-10": 0,
    "01-11": 20,
    "01-12": 0,
    "01-13": 15,
    "01-14": 14,
    "01-15": 10,
    "01-16": 12,
    "01-17": 10,
    "01-18": 21.8181818182,
    "01-19": 1,
    "01-20": 2.5,
    "01-21": 10,
    "01-22": 7.5,
    "01-23": 10,
    "01-24": 6.6666666667,
    "01-25": 10000000,
    "01-26": 1000000,
    "01-27": 1.8181818182,
    "01-28": 0.23529411765,
    "01-29": 1,
    "01-30": 1.2,
    "01-31": -2,
    "01-32": 4,
    "01-33": 0.4,
    "01-35": 0,
    "01-36": 0,
    "01-37": 0,
    "01-38": 0,
    "01-40": 0,
    "03-01": 10,
    "03-03": 2,
    "03-04": 2.5,
    "03-05": 1,
    "03-06": 8.3333333333,
    "03-07": 10,
    "03-08": 5.25,
    "03-09": 7,
    "03-10": 1.05,
    "03-11": 10.5,
    "03-12": 10,
    "03-13": 10,
    "03-14": 12,
    "03-15": 3,
    "03-18": 1.9090909091,
    "04-01": 0.2,
    "04-02": 0.1,
    "04-03": 0.25,
    "04-04": 0.5,
    "04-05": 15,
    "04-06": 20,
    "04-07": 5.7142857143,
    "04-08": 2,
    "04-09": 1.4666666667,
    "04-10": 0.3333333333,
    "04-11": 0.15,
    "04-12": 0.05,
    "04-13": 400,
    "04-14": 150,
    "04-15": 36.5,
    "04-16": 48.6666666667,
    "04-17": 36.5,
    "04-18": 48.6666666667,
    "04-19": 0.8,
    "04-20": 1,
    "04-21": 0.5,
    "04-22": 120,
    "04-23": 0.02,
    "04-25": 0.3,
    "04-27": 0.04,
    "04-28": 0.28,
    "04-29": 15,
    "04-30": 1.9047619048,
    "05-01": 50,
    "05-02": 50,
    "05-03": 0,
    "05-04": 0,
    "05-05": 0,
    "05-13": 0,
    "05-14": 0,
    "05-18": 0,
    "05-19": 0,
    "05-20": 0,
    "05-22": 0,
    "05-23": 0,
    "05-24": 0,
    "05-25": 50,
    "05-26": 50,
    "05-28": -50,
    "05-30": 0,
    "05-31": 0,
    "05-32": 0,
    "05-33": 0,
    "05-34": 1.0101010101,
    "05-35": 0.9900990099,
    "05-36": 0,
    "05-37": 0,
    "05-38": 1.0101010101,
    "05-39": 1,
    "05-40": 2,
    "05-41": 0,
    "05-42": 0,
    "05-43": 1,
    "05-44": 100,
    "05-45": 100,
    "05-46": 50,
    "05-48": 0.5,
    "05-49": 0.5,
    "05-50": 0,
    "06-01": 100000,
    "06-02": 100000,
    "06-03": 1000,
    "06-04": 1,
    "06-05": 1,
    "06-06": 0,
    "06-07": 0,
    "06-09": 0,
    "06-10": 0.02,
    "06-13": 0,
    "06-14": 0,
    "06-15": 0,
    "06-16": 50,
    "06-18": 0,
    "06-19": 0,
    "07-01": 50,
    "07-02": 0,
    "07-03": 2,
    "07-04": 0,
    "07-05": 15,
    "07-06": 0,
    "07-07": 10,
    "07-08": 0,
    "07-09": 8,
    "07-10": 25,
    "07-13": 60,
    "08-09": 0,
    "09-01": 0,
    "09-02": 0,
    "09-03": 0,
    "09-04": 0,
    "09-08": 0,
    "09-09": 0,
    "09-10": 0,
    "09-11": 0,
    "09-12": 0,
    "09-16": 0,
    "09-19": 0,
}
for no in [6, 7, 8, 9, 10, 11, 12, 15, 16, 17]:
    EXPECTED[f"05-{no:02}"] = 0
for no in [
    1,
    3,
    4,
    5,
    6,
    7,
    8,
    9,
    10,
    11,
    12,
    13,
    15,
    16,
    17,
    18,
    19,
    20,
    21,
    22,
    23,
    24,
    25,
    26,
    27,
    28,
    33,
    34,
]:
    EXPECTED[f"02-{no:02}"] = 0


@pytest.mark.parametrize("id,expected", list(EXPECTED.items()))
def test_analytic_stationary_reference(id, expected, flat_context):
    result = compute(REGISTRY[id], flat_context)
    assert result["value"] == pytest.approx(expected, abs=1e-6), result


@pytest.mark.parametrize("id", [m.id for m in REGISTRY.values() if m.non_financial])
def test_financial_sector_exception(id, flat_context):
    data = replace(
        flat_context.data,
        instrument={"symbol": "BANK", "sector": "Banking", "data_status": "simulated"},
    )
    result = compute(REGISTRY[id], Context(data, flat_context.benchmark))
    assert result["value"] is None and result["validity_status"] == "not_applicable"


def test_zero_negative_nan_denominators():
    for b in (0, -1, float("nan")):
        with pytest.raises(ValueError):
            ratio(1, b)


def test_signed_growth_and_cagr_rules(flat_context):
    data = deepcopy(flat_context.data)
    data.financials[-2]["net_income"] = -100
    data.financials[-1]["net_income"] = 50
    c = Context(data)
    assert compute(REGISTRY["02-13"], c)["value"] == 150
    data.financials[-4]["eps"] = -1
    assert (
        compute(REGISTRY["02-18"], Context(data))["reason"]
        == "NON_POSITIVE_CAGR_ENDPOINT"
    )


def test_recursive_indicator_reference():
    # Wilder seed mean is 2; next step (2*2+4)/3 = 8/3.
    assert wilder(np.array([1.0, 2.0, 3.0, 4.0]), 3)[-1] == pytest.approx(8 / 3)
    assert ema(np.array([1.0, 2.0, 3.0, 4.0]), 3)[-1] == 3
    assert rsi(np.arange(1.0, 100.0), 14)[-1] == 100
    assert rsi(np.arange(100.0, 1.0, -1), 14)[-1] == 0
    assert rsi(np.ones(100), 14)[-1] == 50


@pytest.mark.parametrize("n", [2, 7, 14, 26, 50, 200])
def test_vectorized_smoothing_matches_scalar_reference(n):
    values = 1000 + np.arange(10000) * 0.12 + np.sin(np.arange(10000) * 0.31) * 500
    for function, alpha in [(ema, 2 / (n + 1)), (wilder, 1 / n)]:
        expected = np.full(len(values), np.nan)
        expected[n - 1] = sum(values[:n]) / n
        for i in range(n, len(values)):
            expected[i] = alpha * values[i] + (1 - alpha) * expected[i - 1]
        np.testing.assert_allclose(
            function(values, n), expected, rtol=1e-12, atol=1e-10, equal_nan=True
        )


def test_split_adjustment_preserves_value_and_ratios(real_context):
    bars = adjusted_for_split(real_context.data.bars, 2)
    assert all(
        a["close"] * a["volume"] == pytest.approx(b["close"] * b["volume"])
        for a, b in zip(bars, real_context.data.bars)
    )
    split = Context(replace(real_context.data, bars=bars), real_context.benchmark / 2)
    for id in ("05-01", "05-06", "05-25", "09-01", "09-08"):
        assert compute(REGISTRY[id], split)["value"] == pytest.approx(
            compute(REGISTRY[id], real_context)["value"]
        )


def test_future_publication_excluded():
    d = deepcopy(adapter.load("TCS"))
    d.financials[-1]["published_at"] = "2027-01-01T00:00:00+00:00"
    asof = d.as_of("2026-11-10")
    assert asof.financials[-1]["year"] == 2025
    assert all(
        f["published_at"] <= "2026-11-10T23:59:59+00:00" for f in asof.financials
    )


def test_late_restatement_uses_only_known_version():
    data = deepcopy(adapter.load("TCS"))
    original = data.financials[-2]
    restated = dict(
        original,
        revenue=original["revenue"] * 1.5,
        published_at="2026-07-01T00:00:00+00:00",
    )
    data.financials.append(restated)
    before = data.as_of("2026-06-01")
    after = data.as_of("2026-08-01")
    assert (
        next(f for f in before.financials if f["period_end"] == original["period_end"])[
            "revenue"
        ]
        == original["revenue"]
    )
    assert (
        next(f for f in after.financials if f["period_end"] == original["period_end"])[
            "revenue"
        ]
        == restated["revenue"]
    )
    assert after.financials[-1]["year"] == 2026


def test_score_bounds_contributions_and_weights():
    for model in ("long_term", "swing"):
        s = score("TCS", model)
        assert 0 <= s["score"] <= 100
        assert sum(s["contributions"].values()) == pytest.approx(s["score"], abs=0.01)
        assert sum(
            c["effective_weight"] for c in s["components"].values()
        ) == pytest.approx(1)
        assert all(
            d["percentile"] is None or 0 <= d["percentile"] <= 100
            for d in s["metric_details"].values()
        )
    assert WEIGHTS["long_term"] != WEIGHTS["swing"]
    assert score("TCS", "intraday")["score"] is None
    assert rank_value(5, [5, 5, 5], "higher")["score"] == 50
    assert rank_value(5, [5, 5, 5], "higher")["percentile"] == 50
