"""Causal, rule-based daily chart tags from a complete adjusted close window."""

from bisect import bisect_right
from dataclasses import dataclass
from math import exp, isfinite, log
from statistics import median


PATTERN_HISTORY = 65
PATTERN_PREFIX = "pattern_"
NAMES = {
    "bull_flag": "Bull Flag", "bear_flag": "Bear Flag",
    "bull_pennant": "Bull Pennant", "bear_pennant": "Bear Pennant",
    "double_top": "Double Top", "double_bottom": "Double Bottom",
    "triple_top": "Triple Top", "triple_bottom": "Triple Bottom",
    "head_shoulders": "Head and Shoulders", "inverse_head_shoulders": "Inverse Head and Shoulders",
    "rising_wedge": "Rising Wedge", "falling_wedge": "Falling Wedge",
    "ascending_triangle": "Ascending Triangle", "descending_triangle": "Descending Triangle",
    "symmetric_triangle": "Symmetric Triangle", "rectangle": "Rectangle",
    "cup_handle": "Cup and Handle", "inverse_cup_handle": "Inverse Cup and Handle",
    "breakout": "20-Day Breakout", "breakdown": "20-Day Breakdown",
    "failed_breakout": "Failed Breakout", "failed_breakdown": "Failed Breakdown",
}


@dataclass(frozen=True)
class Shape:
    kind: str
    level: float
    opposite: float
    direction: int


def consolidation(prior, pace):
    window = prior[-12:]
    early, late = window[:4], window[-4:]
    upper, lower = max(late), min(late)
    top_change = upper - max(early)
    bottom_change = lower - min(early)
    flat = pace * 0.85
    width = max(early) - min(early)
    final_width = upper - lower
    if min(width, final_width) < pace:
        return []
    shapes = []
    if abs(top_change) <= flat and abs(bottom_change) <= flat:
        shapes.append(Shape("rectangle", max(window), min(window), 0))
    converged = final_width <= width * 0.75
    if converged:
        if abs(top_change) <= flat and bottom_change > flat:
            shapes.append(Shape("ascending_triangle", upper, lower, 1))
        elif top_change < -flat and abs(bottom_change) <= flat:
            shapes.append(Shape("descending_triangle", lower, upper, -1))
        elif top_change < -flat and bottom_change > flat:
            shapes.append(Shape("symmetric_triangle", upper, lower, 0))
        elif min(top_change, bottom_change) > flat:
            shapes.append(Shape("rising_wedge", lower, upper, -1))
        elif max(top_change, bottom_change) < -flat:
            shapes.append(Shape("falling_wedge", upper, lower, 1))
    pole = prior[-13] - prior[-19]
    direction = 1 if pole > 0 else -1
    prefix = "bull" if direction == 1 else "bear"
    retreat = max(0.0, prior[-13] - min(window) if direction == 1 else max(window) - prior[-13])
    envelope = max(window) - min(window)
    if abs(pole) >= 5 * pace and retreat <= abs(pole) * 0.60 and envelope <= abs(pole) * 0.70:
        level, opposite = (upper, lower) if direction == 1 else (lower, upper)
        channel = abs(top_change - bottom_change) <= pace and max(
            direction * top_change, direction * bottom_change
        ) <= flat
        if converged and top_change < -flat and bottom_change > flat:
            shapes.append(Shape(prefix + "_pennant", level, opposite, direction))
        elif channel:
            shapes.append(Shape(prefix + "_flag", level, opposite, direction))
    return shapes


def reversals(prior, pace, mirror):
    # Positive space detects tops. Mirroring the same rules detects bottoms.
    series = [mirror * price for price in prior[-48:]]
    peaks = [
        i for i in range(2, len(series) - 2)
        if series[i] > max(series[i - 2:i]) and series[i] >= max(series[i + 1:i + 3])
    ]
    if len(peaks) < 2 or peaks[-1] < len(series) - 12:
        return None
    last = peaks[-3:]
    heights = [series[i] for i in last]
    valleys = [min(series[a + 1:b]) for a, b in zip(last, last[1:])]
    noun = "top" if mirror == 1 else "bottom"
    if len(last) == 3:
        left, head, right = heights
        if min(head - left, head - right) >= 1.5 * pace and abs(left - right) <= 2 * pace:
            name = "head_shoulders" if mirror == 1 else "inverse_head_shoulders"
            if min(heights) - max(valleys) >= 1.5 * pace:
                return Shape(name, mirror * valleys[-1], mirror * head, -mirror)
        if max(heights) - min(heights) <= 1.5 * pace and min(heights) - max(valleys) >= 2 * pace:
            return Shape("triple_" + noun, mirror * min(valleys), mirror * max(heights), -mirror)
    left, right = heights[-2:]
    floor = valleys[-1]
    if abs(left - right) <= 1.5 * pace and min(left, right) - floor >= 2 * pace:
        return Shape("double_" + noun, mirror * floor, mirror * max(left, right), -mirror)
    return None


def cup_and_handle(prior, pace, mirror):
    series = [mirror * item for item in prior[-42:]]
    rim_left = max(series[:8])
    rim_right = max(series[29:36])
    floor = median(series[14:25])
    depth = min(rim_left, rim_right) - floor
    if depth < 4 * pace or abs(rim_left - rim_right) > 0.35 * depth:
        return None
    if median(series[8:14]) <= floor + 0.10 * depth or median(series[25:29]) <= floor + 0.10 * depth:
        return None
    handle = series[36:]
    rim = max(rim_left, rim_right)
    if min(handle) < rim_right - 0.45 * depth or max(handle) > rim + pace:
        return None
    name = "cup_handle" if mirror == 1 else "inverse_cup_handle"
    return Shape(name, mirror * rim, mirror * min(handle), mirror)


def scan_chart(prices, sessions, available_through):
    end = bisect_right(sessions, available_through)
    days = sessions[max(0, end - PATTERN_HISTORY):end]
    if len(days) < PATTERN_HISTORY or any(
        day not in prices or prices[day] <= 0 or not isfinite(prices[day]) for day in days
    ):
        return None
    levels = [log(prices[day]) for day in days]
    prior, current = levels[:-1], levels[-1]
    pace = max(0.002, median(abs(b - a) for a, b in zip(prior[-31:], prior[-30:])))
    shapes = consolidation(prior, pace)
    for mirror in (1, -1):
        shapes.extend(
            shape for shape in (reversals(prior, pace, mirror), cup_and_handle(prior, pace, mirror))
            if shape is not None
        )
    tags = []
    noise = pace * 0.15
    seen = set()

    def add(kind, status, direction, level, opposite):
        if kind in seen:
            return
        seen.add(kind)
        tags.append({
            "kind": kind, "label": NAMES[kind], "status": status, "timeframe": "1D",
            "as_of": str(days[-1]), "direction": direction,
            "level": round(exp(level), 4), "opposite_level": round(exp(opposite), 4),
        })

    for shape in shapes:
        if shape.direction == 0:
            crossed_up = prior[-1] <= shape.level + noise < current
            crossed_down = prior[-1] >= shape.opposite - noise > current
            if crossed_up or crossed_down:
                direction = 1 if crossed_up else -1
                boundary, opposite = (shape.level, shape.opposite) if crossed_up else (shape.opposite, shape.level)
                add(shape.kind, "confirmed", direction, boundary, opposite)
            elif shape.opposite <= current <= shape.level:
                add(shape.kind, "forming", 0, shape.level, shape.opposite)
            continue
        boundary = shape.direction * shape.level + noise
        if shape.direction * prior[-1] <= boundary < shape.direction * current:
            add(shape.kind, "confirmed", shape.direction, shape.level, shape.opposite)
        elif min(shape.level, shape.opposite) <= current <= max(shape.level, shape.opposite):
            add(shape.kind, "forming", shape.direction, shape.level, shape.opposite)
    high, low = max(prior[-20:]), min(prior[-20:])
    if current > high + noise:
        add("breakout", "confirmed", 1, high, low)
    elif current < low - noise:
        add("breakdown", "confirmed", -1, low, high)
    old_high, old_low = max(prior[-21:-1]), min(prior[-21:-1])
    if prior[-1] > old_high + noise and current < old_high - noise:
        add("failed_breakout", "failed", -1, old_high, old_low)
    elif prior[-1] < old_low - noise and current > old_low + noise:
        add("failed_breakdown", "failed", 1, old_low, old_high)
    return sorted(tags, key=lambda tag: (tag["status"] == "forming", tag["kind"]))


def pattern_inputs(prices, sessions, available_through):
    tags = scan_chart(prices, sessions, available_through)
    if tags is None:
        return {}
    detected = {tag["kind"]: tag["direction"] for tag in tags if tag["status"] != "forming"}
    return {PATTERN_PREFIX + kind: float(detected.get(kind, 0)) for kind in NAMES}
