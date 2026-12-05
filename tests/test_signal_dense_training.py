from datetime import date, timedelta
from pathlib import Path
import sys

import numpy as np

from alpha.signal_dense_training import BUY, HOLD, SELL, WindowBatch, calibrated_probabilities, date_weights

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.replay_dense_training import activity_features, batches_for, fit_rows


def batch(day, end, block):
    return WindowBatch(day, end, block, ("TCS",), np.array([.01]), np.array([.10]),
                       np.ones((1, 2)), np.ones(2), .04, .06, .01)


def test_staggered_dates_share_training_weight_within_holding_blocks():
    start = date(2025, 1, 1)
    rows = [
        batch(start, date(2025, 1, 28), 0),
        batch(start + timedelta(days=5), date(2025, 2, 1), 0),
        batch(start + timedelta(days=22), date(2025, 2, 20), 1),
    ]
    assert np.allclose(date_weights(rows), [.5, .5, 1])
    assert fit_rows(rows, date(2025, 2, 1)) == rows[:1]


def test_cutoff_features_do_not_change_when_later_prices_move():
    start = date(2024, 1, 1)
    dates = [start + timedelta(days=index) for index in range(320)]
    histories = {
        symbol: {day: {"close": 100 + index * (.4 + .3 * column), "volume": 100 + 2 * index}
                 for index, day in enumerate(dates)}
        for column, symbol in enumerate(("TCS", "INFY", "HDFCBANK"))
    }
    original, _ = batches_for(histories, dates, start, 20, .02, {})
    first = dates.index(original[0].day)
    for day in dates[first + 1:]:
        histories["TCS"][day]["close"] *= 1.30 + dates.index(day) / 1000
    modified, _ = batches_for(histories, dates, start, 20, .02, {})
    assert np.array_equal(original[0].stock, modified[0].stock)
    assert np.array_equal(original[0].market, modified[0].market)
    assert not np.array_equal(original[0].returns, modified[0].returns)


def test_relative_distribution_uses_absolute_hold_boundaries():
    errors = np.linspace(-1, 1, 401)
    probabilities = calibrated_probabilities(errors, np.array([-.20, 0, .20]), np.full(3, .05), .02)
    assert np.allclose(probabilities.sum(axis=1), 1)
    assert np.argmax(probabilities[0]) == SELL
    assert np.argmax(probabilities[-1]) == BUY
    assert probabilities[1, HOLD] > probabilities[0, HOLD]


def test_trade_count_distinguishes_more_activity_from_larger_trades():
    observations = np.broadcast_to([1000., 10.], (63, 3, 2)).copy()
    observations[-5:, 0] *= 2
    observations[-5:, 1, 0] *= 2
    observations[-1, 2, 1] = np.nan
    more_trades, bigger_trades, unavailable = activity_features(observations)
    assert more_trades[1] > 0
    assert abs(more_trades[2]) < 1e-12
    assert bigger_trades[1] == 0
    assert bigger_trades[2] > 0
    assert np.all(unavailable == 0)
