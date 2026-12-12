from datetime import date, timedelta

import numpy as np

from scripts.replay_regime_analogues import (
    Snapshot, TrainingBlock, blend_components, distributions, settled_history,
)


def test_analogue_training_excludes_returns_settling_on_cutoff():
    cutoff = date(2025, 1, 1)
    stock = Snapshot(('STOCK',), np.array([.05]), np.zeros((1, 6)))
    history = [TrainingBlock(cutoff - timedelta(days=100), cutoff - timedelta(days=2), index,
                             stock, np.array([0.])) for index in range(6)]
    history.append(TrainingBlock(cutoff - timedelta(days=20), cutoff, 6, stock, np.array([5.])))
    ready = settled_history(history, cutoff)

    assert len(ready) == 6
    for model in distributions(ready, stock, cutoff, .02, {}, cutoff):
        np.testing.assert_allclose(model, [[0, 0, 1]])


def test_hold_and_direction_adjustments_preserve_the_other_component():
    selector = np.array([.48, .32, .20])
    exchange = np.array([.35, .15, .50])
    forecasts = blend_components(selector, exchange)

    np.testing.assert_allclose(forecasts['exchange_hold'], [.39, .26, .35])
    np.testing.assert_allclose(forecasts['exchange_direction'], [.52, .28, .20])
    np.testing.assert_allclose(forecasts['exchange_blend'], [.415, .235, .35])
