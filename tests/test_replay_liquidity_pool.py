from datetime import date, timedelta

import numpy as np

from scripts.replay_liquidity_pool import component_blends, fit_quarter, relative_evidence


def test_direction_only_pool_preserves_selector_hold_probability():
    selector = np.array([.48, .32, .20])
    candidate = np.array([.20, .40, .40])
    pooled, direction = component_blends(selector, candidate, .5, .5)

    np.testing.assert_allclose(pooled, [.3266666667, .3733333333, .30])
    np.testing.assert_allclose(direction, [.3733333333, .4266666667, .20])


def test_market_relative_pool_keeps_the_selector_when_the_stock_matches_the_market():
    selector = np.array([.48, .32, .20])
    market = np.array([.21, .59, .20])

    for result in relative_evidence(selector, market, market):
        np.testing.assert_allclose(result, selector)
    pooled, direction = relative_evidence(selector, np.array([.14, .66, .20]), market)
    assert pooled[1] > selector[1]
    assert direction[1] > selector[1]
    assert direction[2] == selector[2]


def test_pooled_fit_excludes_returns_settling_on_the_fit_date(monkeypatch):
    from sklearn import ensemble

    fitted = []

    class RecordingClassifier:
        def __init__(self, **kwargs):
            pass

        def fit(self, inputs, labels, *, sample_weight):
            fitted.append((inputs.copy(), labels.copy(), sample_weight.copy()))
            return self

    monkeypatch.setattr(ensemble, 'HistGradientBoostingClassifier', RecordingClassifier)
    cutoff = date(2025, 1, 1)
    training = [
        (cutoff - timedelta(days=80 - block), cutoff - timedelta(days=1), block, np.ones((3, 19)), np.arange(3))
        for block in range(10)
    ]
    training.append((cutoff - timedelta(days=20), cutoff, 10, np.full((3, 19), 99), np.arange(3)))

    models, evidence = fit_quarter(training, cutoff)

    assert len(models) == 2
    assert evidence['fit_calls'] == 30
    assert evidence['latest_training_exit'] == '2024-12-31'
    assert all(np.all(inputs == 1) for inputs, _, _ in fitted)
