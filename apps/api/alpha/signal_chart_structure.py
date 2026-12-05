"""Scale-free chart measurements at a completed daily candle."""

from math import isfinite

import numpy as np


HISTORY = 84
PREFIX = "chart_structure_"


def _positive_columns(bars, fields):
    values = np.array([[bar.get(field, np.nan) for field in fields] for bar in bars], dtype=float)
    return values if np.isfinite(values).all() and (values > 0).all() else None


def _break_state(prices, highs, lows, scale, volumes=None):
    """Measure confirmed retests and rejected breaks against their original level."""
    for i in range(len(prices) - 2, len(prices) - 7, -1):
        upper = max(highs[i - 20:i])
        lower = min(lows[i - 20:i])
        break_distance = .25 * scale[i - 1]
        direction = int(prices[i] > upper + break_distance and prices[i - 1] <= upper)
        direction -= int(prices[i] < lower - break_distance and prices[i - 1] >= lower)
        if not direction:
            continue
        if volumes is not None:
            observed = volumes[i - 20:i + 1]
            if not np.isfinite(observed).all() or (observed < 0).any():
                continue
            typical = np.median(observed[:-1])
            compression = np.quantile(scale[i - 64:i - 1], .25)
            if typical <= 0 or observed[-1] < 1.5 * typical or scale[i - 1] > compression:
                continue
        level = upper if direction == 1 else lower
        recent = direction * (prices[i + 1:] - level)
        tolerance = .25 * scale[i - 1]
        # An early cross through the level invalidates a subsequent retest of it.
        if np.any(recent < -tolerance):
            extreme = lows[i] if direction == 1 else highs[i]
            crossed = direction * (prices[i + 1:] - extreme) < 0
            if recent[-1] < -tolerance and crossed[-1] and not crossed[:-1].any():
                return 0.0, float(-direction)
            return 0.0, 0.0
        tests = lows[i + 1:] if direction == 1 else highs[i + 1:]
        confirmed = (direction * (tests - level) <= tolerance) & (recent > 0)
        if confirmed[-1] and not confirmed[:-1].any():
            return float(direction), 0.0
        return 0.0, 0.0
    return 0.0, 0.0


def chart_structure_inputs(history, sessions, signal_index):
    """Read exactly the exchange sessions through the supplied signal index."""
    if not HISTORY - 1 <= signal_index < len(sessions):
        return {}
    days = sessions[signal_index - HISTORY + 1:signal_index + 1]
    bars = [history.get(day) for day in days]
    if any(bar is None for bar in bars):
        return {}
    close = _positive_columns(bars, ("close",))
    if close is None:
        return {}
    prices = np.log(close[:, 0])
    changes = np.diff(prices, prepend=prices[0])
    pace = np.maximum(np.convolve(np.abs(changes), np.ones(14) / 14, mode="valid"), .001)
    pace = np.pad(pace, (13, 0), mode="edge")
    local = pace[-2]
    prior = prices[-21:-1]
    trend = prices[-64:]
    time = np.arange(len(trend)) - (len(trend) - 1) / 2
    slope = np.dot(time, trend) / np.dot(time, time)
    path = np.abs(changes[-20:]).sum()
    retest, failure = _break_state(prices, prices, prices, pace)
    features = {
        "trend_63": slope / local,
        "trend_efficiency_20": (prices[-1] - prices[-21]) / max(path, .001),
        "pullback_from_high_20": (prices[-1] - max(prior)) / local,
        "distance_from_low_20": (prices[-1] - min(prior)) / local,
        "compression": np.log(local / np.median(pace[-66:-1])),
        "impulse": changes[-1] / local,
        "close_retest": retest,
        "close_failure": failure,
    }

    ranges = _positive_columns(bars, ("open", "high", "low"))
    if ranges is not None:
        open_, high, low = np.log(ranges).T
        if np.all((high >= np.maximum(open_, prices)) & (low <= np.minimum(open_, prices))):
            previous = np.r_[prices[0], prices[:-1]]
            true_range = np.maximum.reduce([high - low, np.abs(high - previous), np.abs(low - previous)])
            atr = np.empty(len(prices))
            atr[13] = true_range[:14].mean()
            for i in range(14, len(prices)):
                atr[i] = (13 * atr[i - 1] + true_range[i]) / 14
            atr[:13] = atr[13]
            atr = np.maximum(atr, .001)
            retest, failure = _break_state(prices, high, low, atr)
            volumes = np.array([bar.get("volume", np.nan) for bar in bars], dtype=float)
            qualified, _ = _break_state(prices, high, low, atr, volumes)
            features.update({
                "gap": (open_[-1] - prices[-2]) / atr[-2],
                "close_location": 2 * (prices[-1] - low[-1]) / (high[-1] - low[-1]) - 1
                if high[-1] > low[-1] else 0.0,
                "atr_compression": np.log(atr[-2] / np.median(atr[-66:-1])),
                "range_retest": retest,
                "range_failure": failure,
                "qualified_retest": qualified,
            })

    # Use earlier observations as the volume reference, excluding the signal bar.
    volumes = [bar.get("volume") for bar in bars[-21:]]
    if all(value is not None and isfinite(value) and value >= 0 for value in volumes):
        base = np.median(volumes[:-1])
        if base > 0:
            features["normal_volume"] = np.log1p(volumes[-1] / base)
    delivery = np.array([bar.get("delivery_pct", np.nan) for bar in bars[-21:]], dtype=float)
    if np.all((0 <= delivery) & (delivery <= 100)):
        base = np.median(delivery[:-1])
        if base > 0:
            excess = (delivery - base) / base
            features["delivery_change"] = excess[-1]
            features["signed_delivery_pressure_10"] = np.mean(excess[-10:] * np.sign(changes[-10:]))
    sparse = {"close_retest", "close_failure", "range_retest", "range_failure", "qualified_retest"}
    return {
        ("pattern_" if key in sparse else "") + PREFIX + key: float(np.clip(value, -8, 8))
        for key, value in features.items()
    }


def breakout_candidates(history, sessions):
    """Find possible retest dates without recalculating charts for every session."""
    candidates = set()
    for index in range(HISTORY - 6, len(sessions) - 1):
        bar = history.get(sessions[index], {})
        price = bar.get("close")
        volume = bar.get("volume")
        if price is None or volume is None:
            continue
        previous = [history.get(day, {}) for day in sessions[index - 20:index]]
        high = [item.get("high") for item in previous]
        low = [item.get("low") for item in previous]
        prior_volume = [item.get("volume") for item in previous]
        if None in high or None in low or None in prior_volume:
            continue
        usual = np.median(prior_volume)
        if usual > 0 and volume >= 1.5 * usual and (price > max(high) or price < min(low)):
            candidates.update(range(max(HISTORY - 1, index + 1), min(index + 6, len(sessions))))
    return sorted(candidates)
