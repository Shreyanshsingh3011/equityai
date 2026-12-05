from datetime import date, timedelta

import numpy as np

from alpha import signal_decision_policy as policy
from alpha.signal_parameter_model import ParameterCall


def test_gate_requires_improvement_against_every_baseline_across_dates():
    starts = [date(2024, month, 1) for month in range(1, 7)]
    votes = {"observed_frequency_ridge": "bearish"}
    baselines = dict.fromkeys(policy.BASELINES, "bullish")
    validation = [(day, "sell", votes, baselines) for day in starts for _ in range(16)]
    assert policy.select_candidate(validation)[0] == "observed_frequency_ridge"
    assert policy.select_candidate(validation[:-1])[0] is None
    assert policy.select_candidate(validation[16:] + validation[16:32])[0] is None
    same_as_candidate = baselines | {"trailing_momentum": "bearish"}
    assert policy.select_candidate([
        (day, actual, choices, same_as_candidate) for day, actual, choices, _ in validation
    ])[0] is None


def test_flat_forecast_requires_evidence_and_abstention_is_separate(monkeypatch):
    cases = [
        ParameterCall(date(2024, 1, 1), date(2024, 2, 1), "mixed", 0, {"x": value})
        for value in (-1, 1)
    ]
    monkeypatch.setattr(policy, "training_design", lambda *_: (
        np.array(["x"]), np.array([0]), np.array([1]), np.eye(2), np.ones(2), np.eye(3)[:2], np.array([0, 1])
    ))
    monkeypatch.setattr(policy, "ridge", lambda *_: np.array([[0.2, 0.2, 0.6], [0, 0, 0]]))
    monkeypatch.setattr(policy, "fit_two_stage", lambda *_: np.array([[0.0, 0.0], [2.0, 0.0]]))
    votes = policy.candidate_forecasts([], cases, .02)
    assert votes == [dict.fromkeys(policy.CANDIDATES, "mixed"), {}]


def test_replay_cannot_release_a_candidate_before_validation_settles(monkeypatch):
    def call(day, settled, outcome, *, confident=False):
        return ParameterCall(day, settled, "mixed", outcome, {"stock_return_20": 0.10, "confident": confident})

    archive = [
        call(date(2024, 1, 1), date(2024, 1, 12), 0.1),
        call(date(2024, 2, 1), date(2024, 4, 1), -0.1, confident=True),
        call(date(2024, 3, 1), date(2024, 4, 1), -0.1, confident=True),
    ]
    calls = [
        call(day, day + timedelta(days=21), -0.1, confident=True)
        for day in [date(2024, 4, 1), date(2024, 5, 1)]
    ]
    monkeypatch.setattr(policy, "MIN_PAIRED_CALLS", 2)
    monkeypatch.setattr(policy, "MIN_PAIRED_DATES", 2)
    monkeypatch.setattr(policy, "candidate_forecasts", lambda _, sample, __: [
        {"observed_frequency_ridge": "bearish"} if item.inputs["confident"] else {} for item in sample
    ])
    report = policy.walk_forward_decisions(calls, archive, 2.0, 20)
    assert report["monthly_selection"]["2024-04-01"]["selected"] is None
    assert report["monthly_selection"]["2024-05-01"]["selected"] == "observed_frequency_ridge"
    assert report["decisions"] == {"no_validated_model": 1, "issued": 1}
    assert report["gated"]["accuracy"]["overall"]["calls"] == 1
