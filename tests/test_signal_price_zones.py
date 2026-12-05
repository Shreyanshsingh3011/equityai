from datetime import date, timedelta

import pytest

from alpha.signal_price_zones import PREFIX, peer_breadth, zone_inputs


def test_zone_measurements_use_only_available_sessions_and_scale():
    candles = [(100, 101, 99, 100)] * 20 + [
        (100, 105, 99, 102), (102, 103, 99, 101), (101, 103, 99, 102),
        (102, 103, 99, 100), (102, 108, 102, 107), (107, 108, 98, 101),
        (101, 102, 96, 97),
    ]
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(len(candles))]
    history = {day: {"date": day.isoformat(), **dict(zip(("open", "high", "low", "close"), candle))}
               for day, candle in zip(days, candles)}

    fresh = zone_inputs(history, days, 24)
    assert fresh[PREFIX + "primary_direction"] == 1
    assert fresh[PREFIX + "bullish_age"] == 0
    assert fresh[PREFIX + "bullish_retested"] == 0
    assert zone_inputs(history, days, 25)[PREFIX + "bullish_retested"] == 1
    assert zone_inputs(history, days, 26)[PREFIX + "bullish_invalidation_age"] == 0
    history[days[-1]] = {**history[days[-1]], "close": 102}
    assert zone_inputs(history, days, 24) == fresh

    scaled = {day: {key: value if key == "date" else value * 3 for key, value in row.items()}
              for day, row in history.items()}
    assert zone_inputs(scaled, days, 24) == pytest.approx(fresh)
    del scaled[days[12]]
    assert zone_inputs(scaled, days, 24) == {}


def test_ready_with_no_zone_is_distinct_from_missing_candles():
    days = [date(2025, 1, 1) + timedelta(days=i) for i in range(30)]
    flat = {day: {"date": day.isoformat(), "open": 100, "high": 101, "low": 99, "close": 100}
            for day in days}
    assert zone_inputs(flat, days, 29)[PREFIX + "primary_direction"] == 0
    for row in flat.values():
        del row["open"]
    assert zone_inputs(flat, days, 29) == {}


def test_peer_breadth_excludes_self_and_counts_one_direction_per_ready_stock():
    observed = {str(i): {PREFIX + "primary_direction": direction}
                for i, direction in enumerate((1, 1, -1, -1, 0, 0))}
    counts = {1: 2, -1: 2}
    assert peer_breadth("0", observed, counts) == {
        PREFIX + "peer_bullish_share": .2,
        PREFIX + "peer_bearish_share": .4,
    }
    assert peer_breadth("2", observed, counts)[PREFIX + "peer_bearish_share"] == .2
    assert peer_breadth("absent", observed, counts)[PREFIX + "peer_bearish_share"] == pytest.approx(1 / 3)
    assert peer_breadth("0", {"0": observed["0"]}, {1: 1}) == {}
