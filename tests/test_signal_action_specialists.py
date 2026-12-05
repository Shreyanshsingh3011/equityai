from datetime import date, timedelta

import numpy as np

from alpha.signal_action_specialists import ActionCase, learn_action_thresholds, replay_action_specialists


def case(symbol, day, settled, observed, trailing=.10):
    return ActionCase(symbol, day, settled, observed, trailing, .06, np.array([.34, .33, .33]))


def test_hold_and_sell_require_separate_settled_baseline_evidence():
    starting = date(2025, 1, 1)
    previous = []
    for index in range(6):
        day = starting + timedelta(days=21 * index)
        for stock in range(8):
            previous.append((case(f"H{stock}", day, day + timedelta(days=20), 0), np.array([.2, .2, .6])))
            previous.append((case(f"S{stock}", day, day + timedelta(days=20), .1), np.array([.2, .6, .2])))
    learned = learn_action_thresholds(previous, .02)
    assert list(learned) == ["hold"]
    assert learned["hold"]["past_calls"] == 48
    assert learned["hold"]["past_dates"] == 6
    assert learned["hold"]["past_precision_pct"] == 100
    assert learn_action_thresholds(previous[:-16], .02) == {}


def test_gate_waits_for_earlier_month_settlement_and_keeps_no_call_distinct(monkeypatch):
    early = case("TCS", date(2025, 5, 19), date(2025, 7, 1), 0)
    july = case("TCS", date(2025, 7, 17), date(2025, 8, 17), 0)
    august = case("TCS", date(2025, 8, 20), date(2025, 9, 20), 0)
    training_history, gate_history, decisions = [], [], []

    def fit(training, sample, band):
        training_history.append(list(training))
        return np.repeat([[.2, .2, .6]], len(sample), axis=0) if training else None

    def gate(previous, band):
        gate_history.append([row for row, _ in previous])
        return {}

    monkeypatch.setattr("alpha.signal_action_specialists.specialist_forecasts", fit)
    monkeypatch.setattr("alpha.signal_action_specialists.learn_action_thresholds", gate)
    result = replay_action_specialists([early, july, august], 2, observe=lambda *row: decisions.append(row))
    assert training_history == [[], [], [early]]
    assert gate_history == [[]]
    assert [(row[2], row[3]) for row in decisions] == [
        (None, "specialist_warmup"), (None, "specialist_warmup"), (None, "insufficient_action_evidence"),
    ]
    assert result["on_same_selected_calls"]["specialists"]["overall"]["accuracy_pct"] is None
    assert result["on_same_forecasts"]["specialists"]["by_action"]["hold"]["correct"] == 1
