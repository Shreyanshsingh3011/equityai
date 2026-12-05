"""Evaluate each paper action on fresh, paired, non-overlapping outcomes."""

from statistics import fmean

from alpha.signal_outcomes import outcome_label, percentage
from scripts.replay_market_accuracy import HORIZONS
from scripts.verify_probability_target import anytime_lower_bound


ACTION_POLICY = "forward-action-evidence-v1"
ACTION_FILE = "action-policy.json"
ACTION_BASELINES = {
    "buy": ("momentum",),
    "sell": ("momentum", "always_buy"),
    "hold": ("momentum", "always_buy"),
}
REQUIREMENTS = {
    "minimum_total_coverage": .05,
    "minimum_proposal_coverage": .20,
    "minimum_scored_calls": 30,
    "minimum_scored_windows": 8,
    "minimum_observed_lift": .03,
}


def same_call_baseline(blocks, action, baseline, comparisons):
    lifts = [
        fmean(int(actual == action) - int(actual == row[baseline]) for row, actual in block)
        for block in blocks
    ]
    scored = sum(map(len, blocks))
    better = sum(actual == action and actual != row[baseline] for block in blocks for row, actual in block)
    worse = sum(actual != action and actual == row[baseline] for block in blocks for row, actual in block)
    lower = anytime_lower_bound([(lift + 1) / 2 for lift in lifts], comparisons=comparisons)
    return {
        "baseline_accuracy_pct": percentage(
            sum(actual == row[baseline] for block in blocks for row, actual in block), scored,
        ),
        "candidate_only_correct": better,
        "baseline_only_correct": worse,
        "window_weighted_lift_pct_points": 100 * fmean(lifts) if lifts else None,
        "lower_bound_lift_pct_points": 100 * (2 * lower - 1) if lower is not None else None,
    }


def action_evidence(blocks, eligible, proposed, qualifying, missing, band_pct, policy):
    result = {}
    band = band_pct / 100
    requirements = policy["requirements"]
    criteria = policy["baselines"]
    comparisons = len(HORIZONS) * sum(map(len, criteria.values()))
    for action, baselines in criteria.items():
        by_window = []
        for block in blocks:
            subset = [(row, outcome_label(observed, band)) for row, observed in block if row["paper_action"] == action]
            if subset:
                by_window.append(subset)
        scored = sum(map(len, by_window))
        earned = sum(actual == action for block in by_window for _, actual in block)
        prediction_count = proposed[action]
        issued = qualifying[action]
        if issued > prediction_count or scored + missing[action] != issued:
            raise ValueError(f"Forward counts are inconsistent for {action}")
        baselines_report = {name: same_call_baseline(by_window, action, name, comparisons) for name in baselines}
        if not eligible:
            status = "awaiting_fresh_outcomes"
        elif missing[action]:
            status = "missing_price_endpoints"
        elif not issued:
            status = "no_qualifying_calls"
        elif (issued / eligible < requirements["minimum_total_coverage"]
              or issued / prediction_count < requirements["minimum_proposal_coverage"]):
            status = "below_coverage"
        elif scored < requirements["minimum_scored_calls"] or len(by_window) < requirements["minimum_scored_windows"]:
            status = "insufficient_fresh_outcomes"
        elif any(row["window_weighted_lift_pct_points"] + 1e-10 < 100 * requirements["minimum_observed_lift"]
                 for row in baselines_report.values()):
            status = "below_baseline_lift"
        elif any(row["lower_bound_lift_pct_points"] <= 0 for row in baselines_report.values()):
            status = "baseline_lift_unverified"
        else:
            status = "passed_forward_action_check"
        result[action] = {
            "status": status, "proposals": prediction_count, "qualifying_calls": issued,
            "all_stock_coverage_pct": percentage(issued, eligible),
            "proposal_coverage_pct": percentage(issued, prediction_count),
            "scored_calls": scored, "correct": earned, "accuracy_pct": percentage(earned, scored),
            "scored_non_overlapping_windows": len(by_window),
            "missing_qualifying_outcomes": missing[action],
            "within_same_calls": baselines_report,
        }
    return result
