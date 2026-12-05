from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from alpha.signal_parameter_model import ParameterCall
from alpha.signal_sector_direction import FactorInputs, LOOKBACK, factor_inputs, fit_direction
from scripts.replay_sector_direction import choose_model, prepare_observer, probabilities


def fixture_prices():
    rng = np.random.default_rng(13)
    market = rng.normal(0, .012, LOOKBACK)
    industry = rng.normal(0, .008, LOOKBACK)
    noise = rng.normal(0, .001, LOOKBACK)

    def closes(returns):
        return 100 * np.exp(np.r_[0.0, np.cumsum(returns)])

    return closes(market + industry + noise), closes(market), {
        "related": closes(.6 * market + industry),
        "opposed": closes(.6 * market - industry),
        "unrelated": closes(rng.normal(0, .009, LOOKBACK)),
    }


def test_sector_exposure_is_inferred_from_both_past_halves():
    stock, market, sectors = fixture_prices()
    result = factor_inputs(stock, market, sectors)
    assert result.sector == "related"
    assert result.values["sector_beta"] == pytest.approx(1, abs=.1)
    assert result.daily_volatility > 0
    normalized = factor_inputs(stock * 5, market / 10, sectors)
    assert normalized.values == pytest.approx(result.values, abs=1e-10)
    assert factor_inputs(stock, market, {"opposed": sectors["opposed"]}).sector is None
    market[-1] = np.nan
    assert factor_inputs(stock, market, sectors) is None


def test_observer_excludes_prices_after_issue():
    stock, market, sectors = fixture_prices()
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(LOOKBACK + 2)]

    def series(values, future):
        return {day: {"close": value} for day, value in zip(days, [*values, future])}

    call = ParameterCall(days[-2], days[-1], "mixed", .05, {})
    indexes = {"market": series(market, 1000)}
    indexes.update({name: series(values, 1000) for name, values in sectors.items()})
    before, after = {}, {}
    prepare_observer({"X": series(stock, 2)}, indexes, days, "market", before)(call, "X")
    prepare_observer({"X": series(stock, 2000)}, indexes, days, "market", after)(call, "X")
    assert before[id(call)] == after[id(call)]


def test_direction_fit_uses_only_moved_outcomes_settled_before_the_month():
    cutoff = date(2025, 1, 1)
    rows = []
    for n in range(12):
        issue = cutoff - timedelta(days=30 * (n + 2))
        for sign in (-1, 0, 1):
            features = FactorInputs(dict(market_20=sign, market_63=n / 12,
                                         market_vol_change=0, market_beta=1), None, .01)
            rows.extend((ParameterCall(issue, issue + timedelta(days=28), "mixed", .08 * sign, {}), features)
                        for _ in range(3))
    late = [(replace(call, settled_on=cutoff, stock_return=-call.stock_return), features)
            for call, features in rows]
    original = fit_direction(rows, cutoff, .02, "market")
    revised = fit_direction([*rows, *late], cutoff, .02, "market")
    np.testing.assert_array_equal(original.coefficients, revised.coefficients)
    base = {"market_63": .5, "market_vol_change": 0, "market_beta": 1}
    assert original.predict({**base, "market_20": -1}) < original.predict({**base, "market_20": 1})
    assert sum(probabilities(.35, .8)) == pytest.approx(1)


def test_direction_choice_must_improve_sell_recall_and_accuracy():
    calls = []
    for n in range(6):
        issue = date(2023, 1, 1) + timedelta(days=n * 30)
        for observed, before, better, high_sell_only in (
            (.20, [.8, .1, .1], [.8, .1, .1], [.1, .8, .1]),
            (-.20, [.8, .1, .1], [.1, .8, .1], [.1, .8, .1]),
            (0, [.1, .1, .8], [.1, .1, .8], [.1, .8, .1]),
        ):
            call = ParameterCall(issue, issue + timedelta(days=24), "mixed", observed, {})
            calls.append((call, {name: np.array(values) for name, values in {
                "hold_specialist": before, "balanced": better, "sell_only": high_sell_only,
            }.items()}))
    chosen, _ = choose_model(calls, ("hold_specialist", "balanced", "sell_only"), .02, None)
    assert chosen == "balanced"
    chosen, _ = choose_model(calls, ("hold_specialist", "sell_only"), .02, None)
    assert chosen == "hold_specialist"


def test_equal_side_weight_corrects_an_imbalanced_training_intercept():
    cutoff = date(2025, 1, 1)
    rows = []
    values = dict(market_20=.1, market_63=.2, market_vol_change=0, market_beta=1)
    evidence = FactorInputs(values, None, .01)
    for n in range(12):
        issue = cutoff - timedelta(days=30 * (n + 2))
        for value in [.08] * 6 + [-.08] * 2:
            rows.append((ParameterCall(issue, issue + timedelta(days=21), "mixed", value, {}), evidence))
    ordinary = fit_direction(rows, cutoff, .02, "market")
    balanced = fit_direction(rows, cutoff, .02, "market", equal_side_weight=True)
    assert ordinary.predict(values) == pytest.approx(.75)
    assert balanced.predict(values) == pytest.approx(.5)
