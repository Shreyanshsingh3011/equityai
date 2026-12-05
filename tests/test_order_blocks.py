from datetime import date, timedelta

import pytest

from alpha.order_blocks import analyze_order_blocks


def candles(rows, mirror=False):
    start = date(2025, 1, 1)
    result = []
    for i, (opening, high, low, close) in enumerate(rows):
        if mirror:
            opening, high, low, close = 200 - opening, 200 - low, 200 - high, 200 - close
        result.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "open": opening, "high": high, "low": low, "close": close,
        })
    return result


BASE = [(100, 101, 99, 100)] * 20 + [
    (100, 105, 99, 102), (102, 103, 99, 101), (101, 103, 99, 102), (102, 103, 99, 100),
]


@pytest.mark.parametrize("mirror", [False, True])
def test_confirmed_zone_retest_and_close_invalidation(mirror):
    rows = candles(BASE + [(102, 108, 102, 107), (107, 108, 98, 101), (101, 102, 96, 97)], mirror)
    sides = "bearish" if mirror else "bullish"
    assert analyze_order_blocks(rows[:24])["zones"] == []
    fresh = analyze_order_blocks(rows[:25])["zones"][0]
    assert fresh["direction"] == sides
    assert (fresh["low"], fresh["high"]) == ((97, 101) if mirror else (99, 103))
    assert (fresh["origin_on"], fresh["confirmed_on"], fresh["status"]) == (rows[23]["date"], rows[24]["date"], "fresh")
    retest = analyze_order_blocks(rows[:26])["zones"][0]
    assert (retest["status"], retest["retested_on"], retest["invalidated_on"]) == ("retested", rows[25]["date"], None)
    invalidated = next(z for z in analyze_order_blocks(rows)["zones"] if z["origin_on"] == rows[23]["date"])
    assert (invalidated["status"], invalidated["invalidated_on"]) == ("invalidated", rows[26]["date"])
    assert analyze_order_blocks(rows[:25])["zones"][0] == fresh


@pytest.mark.parametrize("mirror", [False, True])
def test_wick_sweep_requires_confirmed_level_and_removes_liquidity_estimate(mirror):
    rows = candles(BASE + [(100, 104, 99, 101), (101, 106, 100, 104)], mirror)
    side = "below" if mirror else "above"
    price = 95 if mirror else 105
    before = analyze_order_blocks(rows[:-1])
    assert before["levels"][f"liquidity_{side}"] == {"price": price, "date": rows[20]["date"]}
    result = analyze_order_blocks(rows)
    assert result["zones"] == []
    assert result["sweeps"] == [{"date": rows[-1]["date"], "side": side, "price": price}]
    assert result["levels"][f"liquidity_{side}"] is None


def test_bad_or_unavailable_candles_do_not_produce_zones():
    rows = candles(BASE + [(100, 0, 99, 100)])
    result = analyze_order_blocks(rows)
    assert result["status"] == "insufficient_history"
    assert result["as_of"] == rows[-1]["date"]
    assert result["close"] is None
    assert not result["zones"]


def test_scanner_agrees_with_stock_chart_as_of_same_session(client):
    response = client.get("/api/v1/market/order-blocks")
    assert response.status_code == 200
    board = response.json()
    assert board["source_mode"] == "demo"
    assert board["frequency"] == "daily"
    assert board["items"]
    assert sum(board["breadth"][side] for side in ("bullish", "bearish")) == len(board["items"])
    for side, count in board["breadth"].items():
        assert sum(row[side] for row in board["sectors"]) == count
    strengths = [row["zone"]["strength"] for row in board["items"]]
    assert strengths == sorted(strengths, reverse=True)
    row = board["items"][0]
    stock = client.get(f"/api/v1/instruments/{row['symbol']}/ohlcv", params={"as_of": board["cutoff"], "sessions": 22})
    assert stock.status_code == 200
    result = stock.json()["order_blocks"]
    assert result["zones"][0] == row["zone"]
    assert result["levels"] == row["levels"]
    assert result["as_of"] == row["as_of"]

    past = client.get("/api/v1/market/order-blocks", params={"as_of": "2018-12-31"})
    assert past.status_code == 200
    assert all(item["as_of"] <= "2018-12-31" for item in past.json()["items"])
    assert all(item["zone"]["confirmed_on"] <= item["as_of"] for item in past.json()["items"])
