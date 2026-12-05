from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from alpha.signal_hold_specialist import HOLD, fit_hold, hold_inputs, replace_hold
from alpha.signal_parameter_model import ParameterCall
from scripts.replay_hold_accuracy import action, issued_report, lock_action_thresholds, pick_hold_threshold


def inputs(volatility):
    return {
        "stock_volatility_20": volatility,
        "stock_volatility_63": .02,
        "stock_return_20": .02,
        "market_return_20": .01,
    }


def test_prior_gives_quiet_stocks_more_hold_mass():
    assert hold_inputs(inputs(.004), .02, 20)[1] > hold_inputs(inputs(.03), .02, 20)[1]
    assert hold_inputs(inputs(-.004), .02, 20) is None
    assert hold_inputs({}, .02, 20) is None


def test_training_purges_late_and_same_day_settlements():
    cutoff = date(2025, 1, 1)
    rows = []
    for index in range(10):
        issued = cutoff - timedelta(days=(index + 2) * 30)
        for value in (-.06, -.03, .01, .02, .08):
            vol = .02 + abs(value) / 2
            rows.append(ParameterCall(issued, issued + timedelta(days=21), "mixed", value, inputs(vol)))
    amended = [replace(call, settled_on=cutoff, stock_return=.90) for call in rows]
    first = fit_hold(rows, cutoff, .02, 20)
    second = fit_hold([*rows, *amended], cutoff, .02, 20)
    np.testing.assert_array_equal(first.coefficients, second.coefficients)
    assert first.predict(inputs(.006)) > first.predict(inputs(.04))


def test_replacing_hold_preserves_the_odds_of_direction():
    values = np.array([.60, .30, .10])
    updated = replace_hold(values, .4)
    assert updated[HOLD] == .4
    assert updated.sum() == pytest.approx(1)
    assert updated[0] / updated[1] == pytest.approx(values[0] / values[1])
    assert action(updated, .35) == HOLD
    assert action(updated, .45) == 0


def test_issuance_requires_historical_support_and_preserves_abstentions():
    rows = []
    for index in range(6):
        start = date(2023, 3, 1) + timedelta(days=30 * index)
        call = ParameterCall(start, start + timedelta(days=21), "mixed", .0, {})
        rows.extend((call, HOLD, np.array([.10, .05, .85])) for _ in range(5))
    assert lock_action_thresholds(rows[:-1], .02) == {}
    thresholds = lock_action_thresholds(rows, .02)
    assert set(thresholds) == {"hold"}
    report = issued_report(rows, thresholds, 200, .02)
    assert report["accuracy_pct"] == 100
    assert report["decision_windows"] == 6
    assert report["no_call"] == 170
    assert not report["historical_target_met"]
    assert issued_report(rows, {}, 200, .02)["accuracy_pct"] is None


def test_balanced_hold_threshold_preserves_development_accuracy():
    day = date(2024, 1, 3)
    rows = [
        (ParameterCall(day, day + timedelta(days=28), "mixed", observed, {}),
         {"hold_specialist": np.array(probabilities)})
        for observed, probabilities in (
            [(+.05, [.60, .20, .20])] * 8 + [(-.05, [.20, .60, .20])] * 8 +
            [(.0, [.45, .25, .30]), (.0, [.45, .35, .20])]
        )
    ]
    assert pick_hold_threshold(rows, .02) == .25
