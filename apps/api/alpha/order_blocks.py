"""Confirmed order-block and liquidity estimates from completed daily candles."""

from dataclasses import dataclass
from functools import lru_cache
from math import isfinite
from statistics import mean


VERSION = "ohlcv-structure-zones-v1"
HISTORY = 180
MIN_HISTORY = 25
PIVOT_RADIUS = 2
ATR_PERIOD = 14
ORIGIN_LOOKBACK = 8


@dataclass(frozen=True)
class Candle:
    date: str
    open: float
    high: float
    low: float
    close: float


def _candle(row):
    fields = [row.get(key) for key in ("open", "high", "low", "close")]
    if any(type(value) not in (int, float) or not isfinite(value) or value <= 0 for value in fields):
        return None
    start, high, low, close = fields
    if high < max(start, low, close) or low > min(start, close):
        return None
    return Candle(row["date"], start, high, low, close)


def _strength(zone, close, index):
    distance = max(zone["low"] - close, close - zone["high"], 0) / zone["atr"]
    age = index - zone["confirmed_index"]
    return round(100 * (
        .45 * min(zone["displacement_atr"] / 4, 1)
        + .25 / (1 + distance)
        + .20 / (1 + age / 20)
        + (.10 if zone["retested_on"] is None else 0)
    ), 1)


def _level(pivot, bars, field):
    if pivot is None:
        return None
    return {"price": getattr(bars[pivot], field), "date": bars[pivot].date}


def analyze_order_blocks(observations):
    """Replay visible bars in order. A pivot is usable after its right confirmation."""
    bars = []
    for raw in reversed(observations[-HISTORY:]):
        bar = _candle(raw)
        if bar is None:
            break
        bars.append(bar)
    bars.reverse()
    empty = {
        "status": "insufficient_history", "as_of": observations[-1]["date"] if observations else None,
        "close": bars[-1].close if bars else None, "zones": [], "sweeps": [],
        "levels": {"support": None, "resistance": None, "liquidity_above": None, "liquidity_below": None},
    }
    if len(bars) < MIN_HISTORY:
        return empty

    swings = {"high": [], "low": []}
    broken = set()
    swept = set()
    zones = []
    sweeps = []
    true_ranges = []
    for i, bar in enumerate(bars):
        prev = bars[i - 1] if i else bar
        if i >= 2 * PIVOT_RADIUS:
            p = i - PIVOT_RADIUS
            before, after = bars[p - PIVOT_RADIUS:p], bars[p + 1:i + 1]
            if all(bars[p].high > other.high for other in before + after):
                swings["high"].append(p)
            if all(bars[p].low < other.low for other in before + after):
                swings["low"].append(p)

        for zone in zones:
            if zone["invalidated_on"] is not None:
                continue
            intersects = bar.low <= zone["high"] and bar.high >= zone["low"]
            fails = bar.close < zone["low"] if zone["direction"] == "bullish" else bar.close > zone["high"]
            if fails:
                zone["invalidated_on"] = bar.date
            elif intersects and zone["retested_on"] is None:
                zone["retested_on"] = bar.date

        for field, direction, sign in (("high", "bullish", 1), ("low", "bearish", -1)):
            if not swings[field]:
                continue
            pivot = swings[field][-1]
            price = getattr(bars[pivot], field)
            key = field, pivot
            if key not in swept and sign * (getattr(bar, field) - price) > 0:
                swept.add(key)
                if sign * (bar.close - price) < 0:
                    sweeps.append({"date": bar.date, "price": price, "side": "above" if sign > 0 else "below"})
            if key in broken or not sign * prev.close <= sign * price < sign * bar.close:
                continue
            broken.add(key)
            if len(true_ranges) < ATR_PERIOD:
                continue
            atr = mean(true_ranges[-ATR_PERIOD:])
            if atr <= 0:
                continue
            origin = next((c for c in reversed(bars[max(pivot, i - ORIGIN_LOOKBACK):i])
                           if sign * (c.close - c.open) < 0), None)
            if origin is None or origin.high <= origin.low:
                continue
            displacement = sign * (bar.close - origin.close) / atr
            clears_zone = bar.close > origin.high if sign > 0 else bar.close < origin.low
            if displacement < 1 or not clears_zone:
                continue
            zones.append({
                "direction": direction, "low": origin.low, "high": origin.high, "origin_on": origin.date,
                "confirmed_on": bar.date, "confirmed_index": i, "break_level": price,
                "displacement_atr": displacement, "atr": atr,
                "retested_on": None, "invalidated_on": None,
            })
        true_ranges.append(max(bar.high - bar.low, abs(bar.high - prev.close), abs(bar.low - prev.close)))

    last = bars[-1].close
    below = [p for p in swings["low"] if bars[p].low <= last]
    above = [p for p in swings["high"] if bars[p].high >= last]
    liquidity_above = min((p for p in above if max(b.high for b in bars[p + 1:]) <= bars[p].high),
                          key=lambda p: bars[p].high, default=None)
    liquidity_below = max((p for p in below if min(b.low for b in bars[p + 1:]) >= bars[p].low),
                          key=lambda p: bars[p].low, default=None)
    exposed = []
    for zone in reversed(zones):
        public = {key: value for key, value in zone.items() if key not in {"atr", "confirmed_index"}}
        public["displacement_atr"] = round(zone["displacement_atr"], 2)
        public["strength"] = _strength(zone, last, len(bars) - 1)
        public["status"] = ("invalidated" if zone["invalidated_on"] else
                            "retested" if zone["retested_on"] else "fresh")
        exposed.append(public)
    active = [z for z in exposed if z["status"] != "invalidated"]
    active.sort(key=lambda z: (z["strength"], z["confirmed_on"]), reverse=True)
    return {
        "status": "ready", "as_of": bars[-1].date, "close": last,
        "zones": active[:6] + [z for z in exposed if z["status"] == "invalidated"][:3],
        "sweeps": sweeps[-5:][::-1],
        "levels": {
            "support": _level(below[-1] if below else None, bars, "low"),
            "resistance": _level(above[-1] if above else None, bars, "high"),
            "liquidity_above": _level(liquidity_above, bars, "high"),
            "liquidity_below": _level(liquidity_below, bars, "low"),
        },
    }


@lru_cache(maxsize=4)
def liquidity_board(dataset_version, cutoff):
    from .market import datasets

    entries = []
    sectors = {}
    counts = {"bullish": 0, "bearish": 0, "no_zone": 0, "insufficient_history": 0}
    for d in datasets(dataset_version):
        snapshot = analyze_order_blocks(d.as_of(cutoff).bars)
        active = [z for z in snapshot["zones"] if z["status"] != "invalidated"]
        zone = active[0] if active else None
        side = zone["direction"] if zone else "no_zone" if snapshot["status"] == "ready" else "insufficient_history"
        counts[side] += 1
        instrument = d.instrument
        group = instrument.get("sector") or "Unclassified"
        by_side = sectors.setdefault(group, dict.fromkeys(counts, 0))
        by_side[side] += 1
        if zone is not None:
            entries.append({
                "symbol": instrument["symbol"], "name": instrument["name"], "sector": group,
                "price": snapshot["close"], "as_of": snapshot["as_of"], "zone": zone, "levels": snapshot["levels"],
            })
    entries.sort(key=lambda row: (-row["zone"]["strength"], row["symbol"]))
    return {"items": entries, "breadth": counts,
            "sectors": [{"sector": label, **values} for label, values in sorted(sectors.items())]}
