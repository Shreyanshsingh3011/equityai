"""Walk-forward comparison of research decisions against simple forecast baselines."""

from collections import Counter, defaultdict, deque
from datetime import timedelta
from heapq import heappop, heappush
from itertools import count
from math import expm1

import numpy as np

from .signal_outcomes import ACTION_BY_VIEW, action_accuracy, outcome_label, percentage
from .signal_parameter_model import (
    ACTIONS, MIN_INPUT_COVERAGE, MIN_SCORE_MARGIN, RIDGE_PENALTY, VIEW_BY_ACTION,
    design, predictions, ridge, training_design, transform,
)
from .signal_two_stage import LOW_PROBABILITY, decide, fit_two_stage, sigmoid


POLICY = "baseline-gated-decisions-v1"
CANDIDATES = ("balanced_ridge", "observed_frequency_ridge", "move_then_direction")
BASELINES = ("always_buy", "trailing_momentum", "recent_majority")
MIN_PAIRED_CALLS = 96
MIN_PAIRED_DATES = 6
MIN_COVERAGE = 0.25
MIN_UPLIFT = 0.02
RECENT_DATES = 8
VALIDATION_DAYS = 730


def candidate_forecasts(training, sample, hold_band):
    data = training_design(training, [row.inputs | row.context for row in training], hold_band)
    if data is None:
        return [{} for _ in sample]
    keys, centers, scales, matrix, class_weights, targets, labels = data
    values = design([row.inputs | row.context for row in sample], keys)
    covered = np.isfinite(values).mean(axis=1) >= MIN_INPUT_COVERAGE
    features = transform(values, centers, scales)
    balanced = predictions(features @ ridge(matrix, class_weights, targets, RIDGE_PENALTY))
    observed = predictions(features @ ridge(matrix, np.ones(len(labels)), targets, RIDGE_PENALTY))
    moved = labels != ACTIONS.index("hold")
    rose = labels == ACTIONS.index("buy")
    move_direction = sigmoid(features @ fit_two_stage(matrix, moved, rose))
    forecasts = []
    for index, (move, direction) in enumerate(move_direction):
        votes = {}
        if covered[index]:
            for name, (view, margin) in zip(CANDIDATES[:2], (balanced[index], observed[index])):
                if margin >= MIN_SCORE_MARGIN and (view != "mixed" or move <= LOW_PROBABILITY):
                    votes[name] = view
            stage_view, _ = decide(move, direction)
            if stage_view:
                votes["move_then_direction"] = stage_view
        forecasts.append(votes)
    return forecasts


def benchmark_views(call, sessions, hold_band, majority):
    trailing = (call.inputs | call.context).get(f"stock_return_{sessions}")
    if trailing is None or not np.isfinite(trailing):
        return {}
    return {
        "always_buy": "bullish",
        "trailing_momentum": VIEW_BY_ACTION[outcome_label(expm1(trailing), hold_band)],
        "recent_majority": majority,
    }


def select_candidate(settled_validation):
    evidence = {}
    for candidate in CANDIDATES:
        pair_hits = Counter()
        by_date = defaultdict(Counter)
        for issued, actual, votes, baselines in settled_validation:
            if candidate not in votes:
                continue
            hit = ACTION_BY_VIEW[votes[candidate]] == actual
            pair_hits["calls"] += 1
            pair_hits["candidate"] += hit
            for name, view in baselines.items():
                baseline_hit = ACTION_BY_VIEW[view] == actual
                pair_hits[name] += baseline_hit
                by_date[issued][name] += int(hit) - int(baseline_hit)
        calls = pair_hits["calls"]
        dates = len(by_date)
        coverage = calls / max(1, len(settled_validation))
        worst_uplift = min(pair_hits["candidate"] - pair_hits[name] for name in BASELINES)
        balanced_dates = all(
            sum(row[name] > 0 for row in by_date.values()) >= sum(row[name] < 0 for row in by_date.values())
            for name in BASELINES
        )
        evidence[candidate] = {
            "calls": calls,
            "distinct_signal_dates": dates,
            "coverage_pct": percentage(calls, len(settled_validation)),
            "worst_baseline_uplift_pp": percentage(worst_uplift, calls),
            "qualifies": calls >= MIN_PAIRED_CALLS and dates >= MIN_PAIRED_DATES and coverage >= MIN_COVERAGE
            and worst_uplift >= MIN_UPLIFT * calls and balanced_dates,
        }
    eligible = [name for name in CANDIDATES if evidence[name]["qualifies"]]
    selected = max(eligible, key=lambda name: (evidence[name]["worst_baseline_uplift_pp"], evidence[name]["calls"]),
                   default=None)
    return selected, evidence


def summarize(rows, key, band_pct):
    issued = [row for row in rows if row.get(key)]
    return {
        "coverage_pct": percentage(len(issued), len(rows)),
        "accuracy": action_accuracy([(row[key], row["stock_return"]) for row in issued], band_pct),
        "baselines_on_same_calls": {
            name: action_accuracy([(row[name], row["stock_return"]) for row in issued], band_pct)["overall"]
            for name in BASELINES
        },
    }


def walk_forward_decisions(calls, archived, hold_band_pct, sessions, *, observe=None):
    band = hold_band_pct / 100
    groups = defaultdict(list)
    for is_test, values in ((False, archived), (True, calls)):
        for call in values:
            groups[call.issued_on.replace(day=1)].append((call, is_test))
    settled = sorted((call for call in [*archived, *calls] if call.inputs), key=lambda call: call.settled_on)
    settled_index = 0
    past_labels = defaultdict(Counter)
    pending = []
    history = deque()
    sequence = count()
    decisions = Counter()
    selection = {}
    rows = []
    for month, observations in sorted(groups.items()):
        while settled_index < len(settled) and settled[settled_index].settled_on < month:
            call = settled[settled_index]
            past_labels[call.issued_on][outcome_label(call.stock_return, band)] += 1
            settled_index += 1
        while pending and pending[0][0] < month:
            history.append(heappop(pending))
        oldest = month - timedelta(days=VALIDATION_DAYS)
        while history and history[0][0] < oldest:
            history.popleft()
        validation = [item[2] for item in history if item[2][0] >= oldest]
        recent = Counter()
        for issued_on in sorted(past_labels)[-RECENT_DATES:]:
            recent.update(past_labels[issued_on])
        majority = VIEW_BY_ACTION[max(ACTIONS, key=lambda action: recent[action])] if recent else "bullish"
        selected, evidence = select_candidate(validation)
        if any(is_test for _, is_test in observations):
            selection[month.isoformat()] = {"selected": selected, "prior_evidence": evidence}
        sample = [call for call, _ in observations]
        candidates = candidate_forecasts(settled[:settled_index], sample, band)
        for (call, is_test), votes in zip(observations, candidates):
            baselines = benchmark_views(call, sessions, band, majority)
            if baselines:
                actual = outcome_label(call.stock_return, band)
                heappush(pending, (call.settled_on, next(sequence), (call.issued_on, actual, votes, baselines)))
            if not is_test:
                continue
            gated = votes.get(selected) if baselines else None
            if gated:
                reason = "issued"
            elif selected is None:
                reason = "no_validated_model"
            elif not baselines:
                reason = "baseline_history_unavailable"
            else:
                reason = "weak_evidence"
            decisions[reason] += 1
            row = {"stock_return": call.stock_return, **baselines, **(votes if baselines else {}),
                   "gated": gated, "decision_reason": reason, "selected_model": selected}
            rows.append(row)
            if observe is not None:
                observe(call, row)
    common = [row for row in rows if all(row.get(name) for name in CANDIDATES[:2])]
    return {
        "policy": POLICY,
        "eligible_calls": len(rows),
        "decisions": dict(decisions),
        "thresholds": {
            "min_paired_calls": MIN_PAIRED_CALLS,
            "min_signal_dates": MIN_PAIRED_DATES,
            "min_coverage_pct": MIN_COVERAGE * 100,
            "min_uplift_pp": MIN_UPLIFT * 100,
            "validation_days": VALIDATION_DAYS,
        },
        "gated": summarize(rows, "gated", hold_band_pct),
        "candidates": {name: summarize(rows, name, hold_band_pct) for name in CANDIDATES},
        "weighting_comparison_on_same_calls": {name: summarize(common, name, hold_band_pct) for name in CANDIDATES[:2]},
        "monthly_selection": selection,
    }
