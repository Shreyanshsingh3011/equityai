"""Fixed directional signal confirmation rule for shadow validation."""

from bisect import bisect_right
from collections import Counter
from math import isfinite, log, sqrt
from statistics import stdev

from .signal_outcomes import percentage


DIRECTION = {"bullish": 1, "bearish": -1}
MOMENTUM_SESSIONS = (126, 252)
POLICY = "volatility-confirmed-v1"
MIN_FACTOR_COVERAGE = 0.80
MIN_NORMALIZED_MOMENTUM = 0.50


def confirmation(view, coverage, stock, benchmark, sessions, available_through):
    if view not in DIRECTION:
        return "no_directional_view"
    if coverage is None or not isfinite(coverage) or coverage < MIN_FACTOR_COVERAGE:
        return "low_factor_coverage"

    anchor = bisect_right(sessions, available_through) - 1
    lookback = max(MOMENTUM_SESSIONS)
    if anchor < lookback:
        return "missing_aligned_price_history"
    window = sessions[anchor - lookback : anchor + 1]
    if any(day not in stock for day in window):
        return "missing_aligned_price_history"

    relative_levels = [log(stock[day]) - log(benchmark[day]) for day in window]
    daily_changes = [after - before for before, after in zip(relative_levels, relative_levels[1:])]
    direction = DIRECTION[view]
    for periods in MOMENTUM_SESSIONS:
        volatility = stdev(daily_changes[-periods:])
        if volatility <= 1e-12:
            return "unusable_relative_volatility"
        trend = relative_levels[-1] - relative_levels[-(periods + 1)]
        normalized_momentum = direction * trend / (volatility * sqrt(periods))
        if normalized_momentum < MIN_NORMALIZED_MOMENTUM:
            return "weak_or_conflicting_momentum"
    return "kept"


def confirmation_summary(rows):
    """Track abstentions over the identical set of settled directional calls."""
    summary = {
        "policy": POLICY,
        "minimum_factor_coverage": MIN_FACTOR_COVERAGE,
        "minimum_normalized_momentum": MIN_NORMALIZED_MOMENTUM,
        "momentum_sessions": list(MOMENTUM_SESSIONS),
        "decisions": dict(Counter(decision for _, decision in rows)),
        "coverage": {},
    }
    for side in ("all", *DIRECTION):
        decisions = [decision for view, decision in rows if side == "all" or view == side]
        kept = decisions.count("kept")
        summary["coverage"][side] = {
            "eligible_calls": len(decisions),
            "issued_calls": kept,
            "abstained_calls": len(decisions) - kept,
            "retained_pct": percentage(kept, len(decisions)),
        }
    return summary
