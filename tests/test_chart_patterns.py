from datetime import date, timedelta
from math import exp

import numpy as np
import pytest

from alpha import main
from alpha.data import FixtureAdapter
from alpha.chart_patterns import NAMES, PATTERN_HISTORY, consolidation, cup_and_handle, pattern_inputs, reversals, scan_chart
from alpha.signal_parameter_model import ParameterCall, chart_comparisons


def prices_from_logs(values):
    start = date(2025, 1, 1)
    days = [start + timedelta(days=index) for index in range(len(values))]
    return dict(zip(days, [100 * exp(value) for value in values])), days


@pytest.mark.parametrize("mirror, prefix", [(1, "bull"), (-1, "bear")])
@pytest.mark.parametrize("kind, consolidation, breakout", [
    ("flag", [.100, .093, .098, .090, .096, .086, .093, .084, .091, .084, .090, .081], .097),
    ("pennant", [.104, .077, .101, .082, .099, .083, .097, .085, .095, .087, .093, .089], .104),
])
def test_flags_and_pennants_confirm_on_break(mirror, prefix, kind, consolidation, breakout):
    pole = [.040, .051, .061, .071, .080, .092, .104]
    prior = [.040] * (PATTERN_HISTORY - len(pole) - len(consolidation) - 1) + pole + consolidation
    prices, days = prices_from_logs([mirror * value for value in prior + [breakout, -.45]])
    name = f"{prefix}_{kind}"
    tags = scan_chart(prices, days, days[-2])
    tag = next(tag for tag in tags if tag["kind"] == name)
    assert (tag["status"], tag["direction"], tag["timeframe"]) == ("confirmed", mirror, "1D")
    assert pattern_inputs(prices, days, days[-2])[f"pattern_{name}"] == mirror
    prices[days[-1]] = 2000
    assert scan_chart(prices, days, days[-2]) == tags

    prices[days[-2]] = 100 * exp(mirror * (max(consolidation[-4:]) + min(consolidation[-4:])) / 2)
    forming = next(tag for tag in scan_chart(prices, days, days[-2]) if tag["kind"] == name)
    assert forming["status"] == "forming"
    assert pattern_inputs(prices, days, days[-2])[f"pattern_{name}"] == 0


@pytest.mark.parametrize("mirror, kind", [(1, "failed_breakout"), (-1, "failed_breakdown")])
def test_failed_breaks_and_missing_sessions(mirror, kind):
    prices, days = prices_from_logs([0.0] * PATTERN_HISTORY + [mirror * .04, -mirror * .02])
    tag = next(tag for tag in scan_chart(prices, days, days[-1]) if tag["kind"] == kind)
    assert tag["direction"] == -mirror
    assert tag["status"] == "failed"
    assert len(pattern_inputs(prices, days, days[-3])) == len(NAMES)
    assert not any(pattern_inputs(prices, days, days[-3]).values())
    del prices[days[-15]]
    assert scan_chart(prices, days, days[-1]) is None
    assert pattern_inputs(prices, days, days[-1]) == {}


@pytest.mark.parametrize("kind, early, late", [
    ("ascending_triangle", [10, 0, 9, 1], [10, 5, 9, 6]),
    ("descending_triangle", [10, 0, 9, 1], [5, 0, 4, 1]),
    ("symmetric_triangle", [10, 0, 9, 1], [7, 3, 6, 4]),
    ("rising_wedge", [10, 0, 9, 1], [12, 8, 11, 9]),
    ("falling_wedge", [10, 0, 9, 1], [2, -2, 1, -1]),
    ("rectangle", [10, 0, 9, 1], [10, 0, 9, 1]),
])
def test_consolidation_geometries(kind, early, late):
    prior = [0] * 7 + early + [(a + b) / 2 for a, b in zip(early, late)] + late
    assert kind in {shape.kind for shape in consolidation(prior, 1)}


@pytest.mark.parametrize("mirror, suffix", [(1, "top"), (-1, "bottom")])
@pytest.mark.parametrize("peaks, name", [
    ([8, 8], "double_"),
    ([8, 8, 8], "triple_"),
    ([8, 12, 8], "head_shoulders"),
])
def test_pivot_reversal_geometries(mirror, suffix, peaks, name):
    window = [0] * 25
    for peak in peaks:
        window.extend([2, peak, 2, 0])
    shape = reversals([mirror * value for value in window], 1, mirror)
    expected = (name if mirror == 1 else "inverse_" + name) if name == "head_shoulders" else name + suffix
    assert (shape.kind, shape.direction) == (expected, -mirror)


@pytest.mark.parametrize("mirror, kind", [(1, "cup_handle"), (-1, "inverse_cup_handle")])
def test_rounded_cup_and_shallow_handle(mirror, kind):
    bowl = [10] * 8 + [6] * 6 + [0] * 11 + [6] * 4 + [10] * 7
    shape = cup_and_handle([mirror * value for value in [*bowl, 9, 8, 7, 7, 8, 9]], 1, mirror)
    assert (shape.kind, shape.direction) == (kind, mirror)
    assert cup_and_handle([mirror * value for value in [*bowl, 9, 8, 2, 7, 8, 9]], 1, mirror) is None


def test_pattern_comparison_requires_repeated_settled_training_events():
    initial = date(2025, 1, 1)
    training = []
    for index in range(120):
        issued = initial + timedelta(days=index // 20)
        factors = {f"factor_{j}": float(index % (j + 2)) for j in range(22)}
        patterns = {
            "pattern_bull_flag": float(index in (0, 3, 21, 24, 42, 45)),
            "pattern_bull_pennant": float(index < 7),
            "pattern_bear_flag": 0.0,
        }
        training.append(ParameterCall(
            issued, issued + timedelta(days=20), "mixed", (index % 3 - 1) / 10,
            factors, patterns=patterns,
        ))
    stock = training[0]
    forecasts = np.zeros((2, 3))
    keys, paired = chart_comparisons(training, [stock, training[1]], forecasts, .02)
    assert keys == ["pattern_bull_flag"]
    assert set(paired) == {0}


def test_stock_chart_tags_use_full_available_history_and_gate_unreviewed_prices(monkeypatch):
    monkeypatch.setattr(main, "adapter", FixtureAdapter())
    monkeypatch.setattr(main, "market_state", lambda: {"mode": "demo", "status": "simulated", "version": "demo"})
    short = main.ohlcv("TCS", sessions=20, as_of="2026-10-15")
    long = main.ohlcv("TCS", sessions=252, as_of="2026-10-15")
    assert len(short["items"]) == 20
    assert len(long["items"]) == 252
    assert short["chart_patterns"] == long["chart_patterns"]
    assert short["chart_patterns"]["status"] == "ready"
    assert all(tag["as_of"] <= "2026-10-15" for tag in short["chart_patterns"]["tags"])
    monkeypatch.setattr(main, "market_state", lambda: {"mode": "upstox", "status": "internal", "version": "test"})
    result = main.ohlcv("TCS", sessions=20, as_of="2026-10-15")["chart_patterns"]
    assert result == {"status": "adjusted_history_required", "tags": [], "source_mode": "upstox"}
