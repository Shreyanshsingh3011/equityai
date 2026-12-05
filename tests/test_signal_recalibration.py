from datetime import date, timedelta

import numpy as np
import pytest

from alpha import signal_recalibration as calibration


def call(issued, settled):
    base = {name: np.array([.4, .4, .2]) for name in calibration.MODELS}
    return calibration.HistoricalForecast("TEST", issued, settled, .025, base)


def test_recalibration_separates_flat_outcome_from_direction():
    sample = [call(date(2025, 6, 1), date(2025, 7, 1))]
    flat = calibration.recalibrated_probabilities(sample, ([-5, 0, 0], [5, 0, 0]))[0]
    upward = calibration.recalibrated_probabilities(sample, ([5, 0, 0], [5, 0, 0]))[0]
    assert flat.sum() == pytest.approx(1)
    assert upward.sum() == pytest.approx(1)
    assert calibration.action_for(flat) == "mixed"
    assert calibration.action_for(upward) == "bullish"


def test_recalibration_waits_for_settlement_and_reports_uncertain_rows_as_no_call(monkeypatch):
    earlier = call(date(2025, 1, 3), date(2025, 3, 1))
    march = call(date(2025, 3, 12), date(2025, 4, 15))
    april = call(date(2025, 4, 5), date(2025, 4, 5) + timedelta(days=22))
    seen = []
    emitted = []

    def fit(rows, band):
        seen.append(rows)
        return ([0, 0, 0], [0, 0, 0]) if rows else None

    monkeypatch.setattr(calibration, "fit_recalibration", fit)
    result = calibration.walk_forward_recalibration(
        [earlier, march, april], 2, observe=lambda row, _probabilities, view: emitted.append((row, view))
    )
    assert seen == [[], [], [earlier]]
    assert emitted == [(april, None)]
    assert result["matched_calls"] == 1
    assert result["fixed_60_pct_tier"]["no_call_due_to_low_probability"] == 1
    assert result["fixed_60_pct_tier"]["on_same_calls"]["recalibrated"]["overall"]["accuracy_pct"] is None
