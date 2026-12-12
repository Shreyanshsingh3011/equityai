from datetime import date, timedelta

import numpy as np

from scripts.replay_delivery_calibration import DeliveryCalibrator, add_delivery_only, delivery_snapshot
from scripts.replay_macro_calibration import prior_closes


def test_delivery_features_ignore_issue_day_reports():
    start = date(2025, 1, 1)
    sessions = [start + timedelta(days=index) for index in range(66)]
    delivery = {day: .35 + (i % 10) * .02 for i, day in enumerate(sessions)}
    prices = {day: {'close': 100 + ((i % 7) * .5)} for i, day in enumerate(sessions)}
    initial = delivery_snapshot(delivery, prices, sessions, 64)

    delivery[sessions[64]] = .99
    delivery[sessions[65]] = .99
    assert initial is not None
    np.testing.assert_array_equal(delivery_snapshot(delivery, prices, sessions, 64), initial)


def test_delivery_direction_keeps_hold_and_zero_update_keeps_baseline():
    baseline = np.array([.55, .25, .20])
    trained = DeliveryCalibrator(np.array([5., .3]), np.array([5., .2]))
    adjusted, direction = add_delivery_only(baseline, trained, np.array([1.]))

    assert adjusted[2] > baseline[2]
    assert direction[2] == baseline[2]
    assert direction[1] > baseline[1]
    for unchanged in add_delivery_only(baseline, trained, np.array([0.])):
        np.testing.assert_allclose(unchanged, baseline)


def test_global_alignment_excludes_same_day_settles_and_preserves_negative_oil_observation():
    start = date(2020, 4, 19)
    days = [start + timedelta(days=index) for index in range(4)]
    closes = {days[0]: 20., days[1]: -10., days[2]: 21.}

    aligned = prior_closes(closes, days)

    assert np.isnan(aligned[0])
    assert aligned[1] == np.log(20)
    assert np.isnan(aligned[2])
    assert aligned[3] == np.log(21)
