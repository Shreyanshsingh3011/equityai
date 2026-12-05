from datetime import date, timedelta
from pathlib import Path
import sys

import numpy as np

from alpha.signal_call_reliability import FEATURES, fit_call_reliability, reliability_design
from alpha.signal_factor_model import FactorCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.replay_call_reliability import evaluate


def case(day, settled, observed, symbol="TCS"):
    return FactorCase(symbol, day, settled, observed, dict.fromkeys(FEATURES, 0), np.full(3, 1 / 3))


def scores():
    return {
        "return_distribution": np.array([.55, .30, .15]),
        "two_stage": np.array([.60, .25, .15]),
        "always_buy": np.array([1, 0, 0]),
        "momentum": np.array([0, 1, 0]),
    }


def test_training_correctness_changes_confidence_without_changing_the_proposed_action():
    day = date(2024, 1, 1)
    training = []
    probabilities = scores()
    for offset in range(6):
        issued = day + timedelta(days=offset * 30)
        for index in range(30):
            observed = .10 if index < 10 else -.10
            training.append((case(issued, issued + timedelta(days=25), observed), probabilities))
    model = fit_call_reliability(training, .02)
    proposed = [(case(date(2025, 1, 2), date(2025, 1, 30), -.1), probabilities)]
    _, original, confidence = reliability_design(proposed)
    calls, calibrated = model.predict(proposed)
    assert np.array_equal(calls, original)
    assert abs(calibrated[0] - 1 / 3) < 1e-4
    assert calibrated[0] < confidence[0]


def test_walk_forward_excludes_outcomes_settling_on_the_first_of_test_month(monkeypatch):
    early = case(date(2024, 12, 12), date(2025, 1, 1), .1)
    future = case(date(2025, 1, 16), date(2025, 2, 12), .1)
    observations = {}
    for item in (early, future):
        observations[item.symbol, item.issued_on] = item

    def check(rows, band):
        assert rows == []
        return None

    monkeypatch.setattr("scripts.replay_call_reliability.fit_call_reliability", check)
    result = evaluate(observations, dict.fromkeys(observations, scores()), 2.0)
    assert result["eligible_calls"] == 1
    assert result["calibrated_calls"] == 0
