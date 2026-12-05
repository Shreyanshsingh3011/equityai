"""Point-in-time, price-scale-independent inputs from the chart scanner."""

from math import log

from .order_blocks import HISTORY, analyze_order_blocks


PREFIX = "price_zone_"


def zone_inputs(history, sessions, index):
    """Use exactly the chart scanner's trailing sessions, including data gaps."""
    days = sessions[max(0, index - HISTORY + 1):index + 1]
    bars = [history.get(day, {"date": day.isoformat()}) for day in days]
    snapshot = analyze_order_blocks(bars)
    if snapshot["status"] != "ready":
        return {}

    age = {day.isoformat(): offset for offset, day in enumerate(reversed(days))}
    close = snapshot["close"]
    active = [zone for zone in snapshot["zones"] if zone["status"] != "invalidated"]
    direction = {"bullish": 1, "bearish": -1}
    values = {"primary_direction": direction[active[0]["direction"]] if active else 0}
    for side in ("bullish", "bearish"):
        zones = [zone for zone in active if zone["direction"] == side]
        invalid = [zone for zone in snapshot["zones"]
                   if zone["direction"] == side and zone["status"] == "invalidated"]
        values[f"{side}_active_count"] = len(zones)
        if invalid:
            values[f"{side}_invalidation_age"] = min(age[zone["invalidated_on"]] for zone in invalid)
        if not zones:
            continue
        zone = zones[0]
        distance = max(log(zone["low"] / close), log(close / zone["high"]), 0.0)
        values.update({
            f"{side}_strength": zone["strength"] / 100,
            f"{side}_distance": distance,
            f"{side}_width": log(zone["high"] / zone["low"]),
            f"{side}_displacement_atr": zone["displacement_atr"],
            f"{side}_age": age[zone["confirmed_on"]],
            f"{side}_retested": float(zone["retested_on"] is not None),
        })
    for level, entry in snapshot["levels"].items():
        if entry is not None:
            values[f"{level}_distance"] = log(entry["price"] / close)
    for side in ("above", "below"):
        sweep = next((item for item in snapshot["sweeps"] if item["side"] == side), None)
        if sweep is not None:
            values[f"sweep_{side}_age"] = age[sweep["date"]]
            values[f"sweep_{side}_distance"] = log(sweep["price"] / close)
    return {PREFIX + key: value for key, value in values.items()}


def peer_breadth(symbol, zones, counts):
    """Measure breadth among observable peers, without requiring a future exit price."""
    own = zones.get(symbol, {})
    peers = len(zones) - bool(own)
    if peers < 5:
        return {}
    return {
        PREFIX + f"peer_{side}_share": (counts[direction] - (own.get(PREFIX + "primary_direction") == direction)) / peers
        for side, direction in (("bullish", 1), ("bearish", -1))
    }
