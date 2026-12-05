from datetime import date, timedelta

import numpy as np

from alpha.signal_factor_model import BUY, HOLD, SELL, FactorCase
from alpha.signal_model_selector import FEATURE_NAMES, STOCK_FIELDS, StockSelector, fit_stock_selector
from scripts.replay_stock_selector import fit_for_month, switch_evidence


INCUMBENT = "two_stage"


def forecast(action, confidence=.8):
    values = np.full(3, (1 - confidence) / 2)
    values[action] = confidence
    return values


def sample(day, settled, anchor, alternate, realized_return=-.08):
    case = FactorCase("INFY", day, settled, realized_return, dict.fromkeys(STOCK_FIELDS, 0.), np.empty(0))
    return case, {INCUMBENT: forecast(anchor), "return_distribution": forecast(alternate)}


def test_selector_requires_a_supported_disagreement_and_positive_estimated_lift():
    today = date(2025, 1, 1)
    cases = [sample(today, today, anchor, alternate) for anchor, alternate in [(BUY, SELL), (BUY, HOLD), (BUY, BUY)]]
    weights = np.zeros(len(FEATURE_NAMES))
    weights[0] = .1
    model = StockSelector(INCUMBENT, weights, np.zeros_like(weights), frozenset({(BUY, SELL)}))
    selected, mixed, switched, _ = model.predict(cases)
    assert selected.argmax(axis=1).tolist() == [SELL, BUY, BUY]
    assert switched.tolist() == [True, False, False]
    assert np.allclose(mixed.sum(axis=1), 1)

    weights[0] = .02
    selected, _, switched, _ = model.predict(cases)
    assert selected.argmax(axis=1).tolist() == [BUY, BUY, BUY]
    assert not switched.any()


def test_selector_learns_a_consistent_advantage_with_enough_distinct_dates():
    start = date(2023, 1, 1)
    dates = [start + timedelta(days=30 * month) for month in range(8)]
    rows = [sample(day, day + timedelta(days=29), BUY, SELL) for day in dates for _ in range(20)]
    assert fit_stock_selector(rows[:140], INCUMBENT, .02) is None
    fitted = fit_stock_selector(rows, INCUMBENT, .02)
    selected, mixed, switched, lift = fitted.predict(rows[:1])
    assert switched.tolist() == [True]
    assert selected[0].argmax() == SELL
    assert lift[0] > 0
    assert mixed[0, SELL] > .45
    assert np.isclose(mixed[0].sum(), 1)


def test_monthly_fit_uses_only_fully_settled_rows_from_its_window(monkeypatch):
    month = date(2026, 1, 1)
    old = sample(date(2021, 1, 1), date(2021, 2, 1), BUY, SELL)
    settled = sample(date(2025, 11, 1), date(2025, 12, 31), BUY, SELL)
    boundary = sample(date(2025, 11, 1), month, BUY, SELL)
    unsettled = sample(date(2025, 12, 1), date(2026, 1, 15), BUY, SELL)
    captured = []

    def fit(rows, incumbent, band):
        captured.extend(rows)
        assert incumbent == INCUMBENT
        assert band == .02

    monkeypatch.setattr("scripts.replay_stock_selector.fit_stock_selector", fit)
    _, used = fit_for_month([old, settled, boundary, unsettled], month, INCUMBENT, .02)
    assert used == captured == [settled]


def test_paired_gain_keeps_calls_on_the_same_trading_date_together():
    day = date(2026, 1, 1)
    winning = {
        "switched": True, "issued_on": day, "incumbent_action": "buy", "selected_action": "sell", "actual": "sell",
    }
    cancelled = {**winning, "actual": "buy"}
    later = {**winning, "issued_on": day + timedelta(days=30)}
    unchanged = {**winning, "issued_on": day + timedelta(days=60), "switched": False}
    assert switch_evidence([winning, cancelled, later, unchanged]) == {
        "switch_dates": 2, "improved_dates": 1, "worsened_dates": 0, "net_correct_calls": 1,
    }
