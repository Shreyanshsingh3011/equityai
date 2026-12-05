from datetime import date, timedelta

import numpy as np

from alpha.signal_parameter_model import ParameterCall
from alpha.signal_probabilities import ProbabilityInput
from alpha.signal_regime_tree import fit_regime_forecasts


def _features(market_up, stock_up):
    return {
        "market_return_20": .04 if market_up else -.04,
        "market_volatility_20": .016 if market_up else .007,
        "stock_return_20": .06 if stock_up else -.03,
        "stock_relative_return_20": .03 if stock_up else -.03,
        "stock_volatility_20": .02 if stock_up else .01,
        "stock_log_drawdown_20": -.05 if stock_up else -.09,
        "stock_beta_20": 1.2 if stock_up else .8,
    }


def _history():
    rows = []
    for offset in range(16):
        issued = date(2025, 1, 1) + timedelta(days=offset)
        up = offset % 2 == 0
        for symbol in range(12):
            stock_up = symbol < 6
            outcome = .08 if up == stock_up else -.08
            rows.append(ParameterCall(issued, issued + timedelta(days=25), "mixed", outcome, _features(up, stock_up)))
    return rows


def test_regime_trees_learn_different_stock_rules_across_market_conditions():
    issued = date(2025, 3, 1)
    sample = [
        ProbabilityInput(issued, _features(True, True), {}),
        ProbabilityInput(issued, _features(False, True), {}),
        ProbabilityInput(issued, {}, {}),
    ]
    predictions = fit_regime_forecasts(_history(), sample, .02, 20)
    assert set(predictions) == {0, 1}
    assert np.argmax(predictions[0]) == 0
    assert np.argmax(predictions[1]) == 1
    probabilities = np.array(list(predictions.values()))
    np.testing.assert_allclose(probabilities.sum(axis=1), 1)
    assert np.all((probabilities > 0) & (probabilities < 1))


def test_regime_trees_wait_for_settlement_before_forecast_month():
    history = _history()
    issued = date(2025, 3, 10)
    features = _features(True, True)
    sample = [ProbabilityInput(issued, features, {})]
    late = [
        ParameterCall(
            date(2025, 2, 1), date(2025, 3, 1) + timedelta(days=offset), "mixed", -.20, features
        )
        for offset in range(12)
    ]
    before = fit_regime_forecasts(history, sample, .02, 20)
    after = fit_regime_forecasts(history + late, sample, .02, 20)
    np.testing.assert_array_equal(before[0], after[0])


def test_regime_trees_require_supported_history_across_decision_dates():
    sample = [ProbabilityInput(date(2025, 3, 1), _features(True, True), {})]
    history = _history()
    assert fit_regime_forecasts(history[:12] * 10, sample, .02, 20) == {}
