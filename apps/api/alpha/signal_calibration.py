"""Walk-forward selection among three frozen directional signal rules."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date

from .signal_confirmation import DIRECTION
from .signal_outcomes import percentage


POLICY = "walk-forward-directional-v1"
RULES = ("incumbent", "momentum", "volatility_confirmed")
MIN_CALLS = 30
MIN_CALL_DATES = 10
MIN_RETAINED = 0.20
TARGET_HIT_RATE = 0.90


@dataclass(frozen=True)
class SettledCall:
    issued_on: date
    settled_on: date
    outcome: tuple[str, float, float]
    rules: frozenset[str]


def walk_forward(calls, earlier_calls, cost):
    # Close the training window before the first day of each test month.
    months = defaultdict(list)
    for call in calls:
        months[call.issued_on.replace(day=1)].append(call)
    all_calls = sorted([*earlier_calls, *calls], key=lambda call: call.settled_on)
    eligible = Counter()
    totals = Counter()
    hits = Counter()
    dates = defaultdict(set)
    trained_through = 0
    decisions = Counter()
    issued = []
    for month, sample in sorted(months.items()):
        while trained_through < len(all_calls) and all_calls[trained_through].settled_on < month:
            call = all_calls[trained_through]
            trained_through += 1
            view, stock_return, _ = call.outcome
            eligible[view] += 1
            for rule in call.rules:
                key = (view, rule)
                totals[key] += 1
                hits[key] += DIRECTION[view] * stock_return > cost
                dates[key].add(call.issued_on)

        selected = {}
        for view in DIRECTION:
            qualifying = [
                (view, rule)
                for rule in RULES
                if totals[view, rule] >= MIN_CALLS
                and len(dates[view, rule]) >= MIN_CALL_DATES
                and totals[view, rule] >= MIN_RETAINED * eligible[view]
                and hits[view, rule] >= TARGET_HIT_RATE * totals[view, rule]
            ]
            if qualifying:
                _, selected[view] = max(qualifying, key=lambda key: (totals[key], hits[key]))

        for call in sample:
            view = call.outcome[0]
            rule = selected.get(view)
            if rule in call.rules:
                issued.append(call.outcome)
                decisions[rule] += 1
            elif rule is None:
                decisions["no_qualified_rule"] += 1
            else:
                decisions["selected_rule_abstained"] += 1

    return issued, {
        "policy": POLICY,
        "calibration_minimum_calls": MIN_CALLS,
        "calibration_minimum_call_dates": MIN_CALL_DATES,
        "calibration_minimum_retained_pct": MIN_RETAINED * 100,
        "calibration_target_hit_rate_pct": TARGET_HIT_RATE * 100,
        "settled_test_calls": len(calls),
        "retained_pct": percentage(len(issued), len(calls)),
        "decisions": dict(decisions),
    }
