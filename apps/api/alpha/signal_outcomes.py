"""Three-way outcome labels and accuracy for research signal audits."""

from collections import Counter
import math


ACTION_BY_VIEW = {"bullish": "buy", "bearish": "sell", "mixed": "hold"}
HOLD_BAND_PCT = {"swing": 2.0, "long_term": 5.0}


def percentage(hits, total):
    return round(100 * hits / total, 2) if total else None


def outcome_label(observed_return, hold_band):
    if abs(observed_return) < hold_band or math.isclose(
        abs(observed_return), hold_band, rel_tol=0, abs_tol=1e-12
    ):
        return "hold"
    return "buy" if observed_return > 0 else "sell"


def action_accuracy(observations, hold_band_pct):
    """Compare model views to returns measured over the same holding window."""
    hold_band = hold_band_pct / 100
    matrix = {
        action: Counter({"buy": 0, "sell": 0, "hold": 0})
        for action in ACTION_BY_VIEW.values()
    }
    for view, observed_return in observations:
        matrix[ACTION_BY_VIEW[view]][outcome_label(observed_return, hold_band)] += 1

    per_action = {}
    for action, outcomes in matrix.items():
        count = sum(outcomes.values())
        per_action[action] = {
            "correct": outcomes[action],
            "calls": count,
            "accuracy_pct": percentage(outcomes[action], count),
        }
    total = sum(row["calls"] for row in per_action.values())
    correct = sum(row["correct"] for row in per_action.values())
    observed_totals = {
        action: sum(outcomes[action] for outcomes in matrix.values()) for action in matrix
    }
    return {
        "hold_band_pct": hold_band_pct,
        "by_action": per_action,
        "overall": {"correct": correct, "calls": total, "accuracy_pct": percentage(correct, total)},
        "constant_action_baseline_pct": {
            action: percentage(count, total) for action, count in observed_totals.items()
        },
        "confusion_matrix_predicted_by_observed": matrix,
    }
