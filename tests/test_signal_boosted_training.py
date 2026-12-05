from datetime import date, timedelta

import numpy as np
import pytest

from alpha.signal_boosted_training import equal_outcome_mass, training_fields, with_direction
from alpha.signal_dense_training import WindowBatch
from alpha.signal_parameter_model import ParameterCall
from scripts import replay_boosted_signals as replay


def batch(day, settled, block, returns=(.08, -.08, 0)):
    count = len(returns)
    return WindowBatch(
        day, settled, block, tuple(f"S{i}" for i in range(count)), np.array(returns),
        np.full(count, .1), np.ones((count, 2)), np.array([1., .25]), 0., .08, 0.,
    )


def test_staggered_fields_keep_each_holding_block_at_equal_weight():
    first = date(2024, 1, 2)
    data = [
        batch(first, first + timedelta(days=28), 0),
        batch(first + timedelta(days=4), first + timedelta(days=32), 0, (.10, -.10)),
        batch(first + timedelta(days=28), first + timedelta(days=56), 1),
    ]
    _, labels, weights = training_fields(data, .02)
    assert weights[:5].sum() == pytest.approx(weights[5:].sum())
    moved = labels != 2
    balanced = equal_outcome_mass(labels[moved], weights[moved] * np.where(labels[moved] == 0, 2, 1))
    assert balanced[labels[moved] == 0].sum() == pytest.approx(balanced[labels[moved] == 1].sum())
    assert with_direction(np.array([.5, .2, .3]), .25) == pytest.approx([.175, .525, .3])


def test_implied_volatility_uses_only_exact_available_sessions():
    first = date(2024, 1, 2)
    days = [first + timedelta(days=i) for i in range(9)]
    closes = dict(zip(days, [16, 17, 18, 19, 20, 21, 22, 23, 24]))
    history = replay.vix_inputs(days, closes)
    item = batch(days[5], days[-1], 0)
    original = replay.with_vix(item, history, 20)
    changed = replay.with_vix(item, replay.vix_inputs(days, {**closes, days[7]: 80}), 20)
    np.testing.assert_array_equal(original.market, changed.market)
    assert original.market[-3] == pytest.approx(np.log(21 / 16))
    missing = replay.with_vix(item, replay.vix_inputs(days, {k: v for k, v in closes.items() if k != days[5]}), 20)
    assert np.isnan(missing.market[-4:]).all()


def test_walk_forward_purges_unsettled_batches_and_preserves_hold(monkeypatch):
    month = date(2025, 1, 1)
    earlier = batch(month - timedelta(days=90), month - timedelta(days=20), 0)
    cutoff = batch(month - timedelta(days=20), month, 1)
    current = batch(month + timedelta(days=3), month + timedelta(days=31), 2)
    reference = np.array([.50, .20, .30])
    call = ParameterCall(current.day, current.settled_on, "mixed", .08, {})

    class Stub:
        def predict(self, _):
            return np.tile([.40, .35, .25], (3, 1)), np.full(3, .25)

    def fit(batches, band, *, train_direction=False):
        assert list(batches) == [earlier]
        return Stub()

    monkeypatch.setattr(replay, "fit_boosted", fit)
    matched, folds = replay.walk_forward(
        [earlier, cutoff, current], [earlier, cutoff], {("S0", current.day): (call, reference)}, .02,
    )
    assert len(matched) == 1
    assert matched[0][1]["staggered_direction"] == pytest.approx([.175, .525, .3])
    assert folds[month.isoformat()]["latest_training_settlement"] < month
