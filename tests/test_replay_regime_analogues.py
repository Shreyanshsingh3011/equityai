from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np

from scripts.replay_regime_analogues import (
    Snapshot, TrainingBlock, blend_components, distributions, selective_comparison, settled_history,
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


def test_selective_baselines_are_scored_on_the_challengers_retained_calls():
    days = [date(2025, 1, 1), date(2025, 2, 1)]
    rows = [(SimpleNamespace(symbol=f'STK{position}', issued_on=day,
                             stock_return=-.06 if position == 0 else .06),
             {'selector': np.array([.95, .025, .025]) if position == 1 else np.array([.50, .35, .15]),
              'regime_blend': np.array([.05, .85, .10]) if position == 0 else np.array([.55, .25, .20]),
              'always_buy': np.array([1., 0., 0.]), 'momentum': np.array([0., 1., 0.])})
            for day in days for position in range(5)]
    result = selective_comparison(rows, 2)

    assert result['selector']['on_same_calls']['selector']['accuracy']['overall']['correct'] == 2
    retained = result['regime_blend']
    assert retained['retained_calls'] == 2
    assert retained['coverage_pct'] == 20
    assert retained['on_same_calls']['regime_blend']['accuracy']['overall']['correct'] == 2
    assert retained['on_same_calls']['selector']['accuracy']['overall']['correct'] == 0
