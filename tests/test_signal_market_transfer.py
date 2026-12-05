from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from alpha.signal_market_transfer import (
    LOOKBACK, MarketWindow, fit_market, market_exposure, market_history, transfer_direction,
)
from scripts.replay_market_transfer import measure_index


def test_index_features_exclude_the_following_close_and_use_next_close_entry():
    start = date(2020, 1, 1)
    days = [start + timedelta(days=i) for i in range(LOOKBACK + 35)]
    prices = {day: 100 * np.exp(i * .001) for i, day in enumerate(days)}
    issue = days[LOOKBACK]
    changed = {**prices, days[LOOKBACK + 1]: 80, days[LOOKBACK + 21]: 100}
    previous, settled, _ = market_history(prices, 20)
    current, revised, _ = market_history(changed, 20)
    np.testing.assert_array_equal(previous[issue], current[issue])
    assert settled[issue][0] == revised[issue][0] == days[LOOKBACK + 21]
    assert revised[issue][1] == pytest.approx(.25)


def test_index_fit_purges_late_outcomes_and_recent_fit_limits_history():
    cutoff = date(2025, 1, 1)
    windows = []
    for index in range(60):
        issue = cutoff - timedelta(days=(index + 1) * 63 + 90)
        sign = (-1, 1)[index % 2]
        windows.append(MarketWindow(issue, issue + timedelta(days=21), index, np.array([1., sign]), .1 * sign))
    fabricated = replace(windows[0], settled_on=cutoff, observed_return=-windows[0].observed_return)
    long = fit_market(windows, cutoff, .05)
    revised = fit_market([*windows, fabricated], cutoff, .05)
    recent = fit_market(windows, cutoff, .05, recent=True)
    np.testing.assert_array_equal(long.coefficients, revised.coefficients)
    assert long.first_issue < recent.first_issue
    assert long.blocks > recent.blocks
    assert long.last_outcome < cutoff
    assert long.chance_up(np.array([1., 1.])) > long.chance_up(np.array([1., -1.]))


def test_transfer_preserves_hold_and_uses_only_positive_market_beta():
    reference = np.array([.5, .2, .3])
    shifted = transfer_direction(reference, -.9, 1.)
    assert shifted[2] == reference[2]
    assert shifted.sum() == pytest.approx(1)
    assert shifted[0] < reference[0]
    np.testing.assert_array_equal(transfer_direction(reference, -.9, 0), reference)
    np.testing.assert_array_equal(shifted, transfer_direction(reference, -5, 1))
    moves = np.sin(np.arange(63)) / 50
    market = np.exp(np.r_[0.0, np.cumsum(moves)])
    stock = market ** 1.25
    assert market_exposure(stock, market) == pytest.approx(1.)
    assert market_exposure(1 / stock, market) == 0
    stock[:21] = np.nan
    assert market_exposure(stock, market) is None


def test_index_audit_does_not_count_overlapping_moved_intervals():
    first = date(2025, 1, 2)
    same_window = first + timedelta(days=5)
    next_window = first + timedelta(days=35)
    forecasts = {first: (.7, .8, .1, .1), same_window: (.7, .8, .1, .1),
                 next_window: (.7, .2, .1, -.1)}
    outcomes = {first: (first + timedelta(days=30), .08), same_window: (next_window, .06),
                next_window: (next_window + timedelta(days=30), -.07)}
    result = measure_index(forecasts, outcomes, first, .05)
    assert result == {
        "meaningful_non_overlapping_moves": 2, "always_up_pct": 50.0,
        "recent_fit_pct": 50.0, "long_fit_pct": 100.0,
    }
