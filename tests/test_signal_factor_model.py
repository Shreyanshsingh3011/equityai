from datetime import date, timedelta
from pathlib import Path
import sys

import numpy as np

from alpha.signal_factor_model import BUY, HOLD, FactorCase, fit_factor_model
from alpha.signal_probability_stack import MEMBERS, fit_mix_weight, fit_probability_stack

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import train_stock_factors as replay


def sample(risk, actual, day, symbol="TCS"):
    return FactorCase(symbol, day, day + timedelta(days=25), actual, {
        "volatility_to_hold_band": risk, "volatility_change": 0,
        "relative_return_rank_20": 0, "market_trend_20": 0,
    }, np.full(3, 1 / 3))


def test_trained_move_heads_use_stock_risk_to_distinguish_hold():
    start = date(2024, 1, 1)
    training = [
        sample(risk, actual, start + timedelta(days=offset))
        for offset in range(10)
        for _ in range(10)
        for risk, actual in ((-2, 0), (2, .1), (2, -.1))
    ]
    future = [sample(risk, 0, date(2025, 1, 1)) for risk in (-2, 2)]
    factor = fit_factor_model(training, "volatility_only", .02)
    sources = {name: np.array([.4, .4, .2]) for name in MEMBERS}
    stacked = fit_probability_stack([(case, sources) for case in training], .02)
    for p in (factor.predict(future), stacked.predict([(case, sources) for case in future])):
        assert np.allclose(p.sum(axis=1), 1)
        assert p[0, HOLD] > p[1, HOLD]


def test_same_month_settlement_does_not_enter_prior():
    cases = [sample(0, .1, date(2024, 1, 7)), sample(0, 0, date(2024, 2, 4)), sample(0, 0, date(2024, 3, 1))]
    assert cases[0].settled_on == date(2024, 2, 1)
    _, february, march = replay.historical_priors(cases, .02)
    assert february.prior[BUY] == 1 / 3
    assert march.prior[BUY] == 2 / 5


def test_factor_features_give_ties_equal_ranks():
    assert np.allclose(replay.ranks(np.array([1, 1, 2, 2])), [-.5, -.5, .5, .5])


def test_convex_mix_learns_only_with_enough_decision_dates():
    start = date(2024, 1, 1)
    previsions = {MEMBERS[0]: np.array([.8, .1, .1]), MEMBERS[1]: np.array([.3, .5, .2])}
    rows = [(sample(0, .1, start + timedelta(days=offset)), previsions) for offset in range(6) for _ in range(30)]
    assert fit_mix_weight(rows[:149], .02) == .5
    assert .9 < fit_mix_weight(rows, .02) <= 1
