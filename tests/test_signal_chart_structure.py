from datetime import date, timedelta

import numpy as np
import pytest

from alpha.signal_chart_structure import HISTORY, PREFIX, _break_state, chart_structure_inputs


def chart(length=HISTORY + 4):
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(length)]
    bars = {}
    for index, day in enumerate(days):
        close = 100 * np.exp(index / 500 + .01 * np.sin(index))
        bars[day] = {"open": close * .998, "high": close * 1.01, "low": close * .99,
                     "close": close, "volume": 1000.0 + index}
    return days, bars


def test_chart_features_ignore_future_bars_and_price_scale():
    days, bars = chart()
    signal = HISTORY - 1
    observed = chart_structure_inputs(bars, days, signal)
    future = {**bars, days[-1]: {"close": 5_000.0}}
    adjusted = {
        day: {key: value * (1 if key == "volume" else .1) for key, value in bar.items()}
        for day, bar in bars.items()
    }
    assert observed[PREFIX + "trend_63"] > 0
    assert observed == chart_structure_inputs(future, days, signal)
    assert observed == pytest.approx(chart_structure_inputs(adjusted, days, signal), abs=1e-10)


def test_chart_missing_session_and_close_only_inputs():
    days, bars = chart()
    closes = {day: {"close": bar["close"]} for day, bar in bars.items()}
    values = chart_structure_inputs(closes, days, HISTORY - 1)
    assert values[PREFIX + "compression"] < 1
    assert PREFIX + "close_location" not in values
    assert PREFIX + "normal_volume" not in values
    del closes[days[15]]
    assert chart_structure_inputs(closes, days, HISTORY - 1) == {}


def test_delivery_and_volume_references_use_earlier_candles():
    days, bars = chart()
    for day in days:
        bars[day]["delivery_pct"] = 40
        bars[day]["volume"] = 1000
    signal = HISTORY - 1
    bars[days[signal]].update(delivery_pct=60, volume=2000)
    values = chart_structure_inputs(bars, days, signal)
    assert values[PREFIX + "delivery_change"] == pytest.approx(.5)
    assert values[PREFIX + "normal_volume"] == pytest.approx(np.log(3))
    del bars[days[signal - 2]]["delivery_pct"]
    assert PREFIX + "delivery_change" not in chart_structure_inputs(bars, days, signal)


@pytest.mark.parametrize("direction", [1, -1])
def test_retest_and_rejection_fire_only_on_first_confirmation(direction):
    prices = np.array([*([100.0] * 30), 102.0, 101.5, 100.1, 100.2])
    high = np.full(len(prices), 100.0)
    low = np.full(len(prices), 100.0)
    high[30], low[30] = 102.2, 100.4
    high[31], low[31] = 101.7, 101.2
    scale = np.full(len(prices), 1.0)

    def state(through):
        upper, lower = (high, low) if direction > 0 else (low, high)
        return _break_state(
            direction * prices[:through], direction * upper[:through],
            direction * lower[:through], scale[:through],
        )

    assert state(32) == (0, 0)
    assert state(33) == (direction, 0)
    assert state(34) == (0, 0)
    prices[32:] = [99.4, 99.2]
    high[32:], low[32:] = [99.8, 99.6], [99.1, 99.0]
    assert state(33) == (0, -direction)
    assert state(34) == (0, 0)


def test_compression_and_volume_must_exist_on_the_breakout_candle():
    prices = np.array([*([100.0] * 80), 102.0, 101.5, 100.1])
    high = prices.copy()
    low = prices.copy()
    low[-1] = 100.0
    scale = np.ones(len(prices))
    scale[-4] = .5
    volume = np.full(len(prices), 100.0)
    volume[-3] = 150
    assert _break_state(prices, high, low, scale, volume) == (1, 0)

    volume[-3], volume[-1] = 100, 300
    assert _break_state(prices, high, low, scale, volume) == (0, 0)
    volume[-3], scale[-4] = 150, 2
    assert _break_state(prices, high, low, scale, volume) == (0, 0)
