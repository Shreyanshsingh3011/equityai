from datetime import date, timedelta
from importlib import import_module
from pathlib import Path
import sys

import numpy as np
import pytest

from alpha import signal_probabilities as policy
from alpha.signal_parameter_model import ParameterCall

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
prospective = import_module("scripts.prospective_probability")


def test_greater_volatility_reduces_the_chance_of_staying_in_the_hold_band():
    errors = np.linspace(-3, 3, 601)
    quiet = policy.distribution_probabilities(errors, 0, .025, .02)
    volatile = policy.distribution_probabilities(errors, 0, .20, .02)
    assert quiet.sum() == pytest.approx(1)
    assert volatile.sum() == pytest.approx(1)
    assert np.all(quiet > 0) and np.all(volatile > 0)
    assert quiet[2] > volatile[2]


def test_90_percent_forecast_bucket_reports_observed_accuracy_and_coverage():
    first = date(2025, 1, 1)
    calls = [
        ParameterCall(first, first + timedelta(days=20), "mixed", outcome, {})
        for outcome in (-.10, .07)
    ]
    rows = list(zip(calls, [
        {"return_distribution": np.array([0.95, 0.025, 0.025])},
        {"return_distribution": np.array([0.55, 0.25, 0.20])},
    ]))
    report = policy.summarize(rows, "return_distribution", 4, 2)
    assert report["confidence_thresholds"]["90"] == {
        "calls": 1, "correct": 0, "accuracy_pct": 0, "eligible_coverage_pct": 25, "decision_dates": 1,
    }
    empty = policy.summarize([], "return_distribution", 4, 2)
    assert empty["confidence_thresholds"]["90"]["accuracy_pct"] is None


def test_probability_residuals_are_available_only_after_their_settlement_month_boundary(monkeypatch):
    def call(issued, settled):
        return ParameterCall(issued, settled, "mixed", .05, {"stock_volatility_20": .01})

    earlier = [
        call(date(2025, 1, 1), date(2025, 4, 1)),
        call(date(2025, 2, 1), date(2025, 4, 1)),
    ]
    april = call(date(2025, 4, 3), date(2025, 4, 28))
    may = call(date(2025, 5, 1), date(2025, 5, 28))
    monkeypatch.setattr(policy, "MIN_ERROR_ROWS", 2)
    monkeypatch.setattr(policy, "MIN_ERROR_DATES", 2)
    monkeypatch.setattr(policy, "fit_forecasts", lambda _, sample, *rest: {
        i: (0, .10, .40, .30, .30) for i, item in enumerate(sample)
    })
    observed = []
    result = policy.walk_forward_probabilities([april, may], earlier, 2, 20, observe=lambda call, _: observed.append(call))
    assert observed == [may]
    assert result["matched_probabilities"] == 1


def test_probability_blend_prefers_stronger_previously_settled_forecasts():
    distribution, stage, prior = [0.90, 0.05, 0.05], [0.25, 0.50, 0.25], [0.40, 0.40, 0.20]
    rows = [
        (date(2025, day, 1), 0, [distribution, stage, prior])
        for day in range(1, 7) for _ in range(15)
    ]
    assert policy.blend_weights(rows[:-1], date(2025, 7, 1)).tolist() == [0, 0, 1]
    assert policy.blend_weights(rows, date(2025, 7, 1)).tolist() == [1, 0, 0]


def test_forward_score_waits_for_next_session_and_full_horizon():
    issue = date(2026, 12, 4)
    entry, interim, end = (issue + timedelta(days=days) for days in (3, 4, 5))
    batch = {
        "kind": prospective.KIND, "blend_policy": policy.BLEND_POLICY,
        "generated_at": "2026-12-04T15:00:00+05:30",
        "horizons": {"swing": {
            "holding_sessions": 2, "hold_band_pct": 2,
            "items": {"TCS": {"experimental_view": "bullish", "probabilities": {
                policy.BLEND_MODEL: {"buy": .85, "sell": .10, "hold": .05}
            }}},
        }},
    }
    prices = {"TCS": {issue: {"close": 200}, entry: {"close": 100}, interim: {"close": 90}}}
    assert prospective.score_batch(batch, prices)["swing"]["status"] == "awaiting_outcomes"
    prices["TCS"][end] = {"close": 106}
    scored = prospective.score_batch(batch, prices)["swing"]
    assert scored["entry_session"] == entry.isoformat()
    assert scored["exit_session"] == end.isoformat()
    assert scored["accuracy"]["overall"]["correct"] == 1
    assert scored["brier_score"] == pytest.approx(.035)
    assert scored["at_90_accuracy"]["accuracy_pct"] is None
