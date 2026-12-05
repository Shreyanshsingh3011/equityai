"""Regularized Buy/Sell/Hold challenger trained only on settled past calls."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from heapq import heappop, heappush
from itertools import combinations, count

import numpy as np

from .chart_patterns import PATTERN_PREFIX
from .signal_outcomes import ACTION_BY_VIEW, action_accuracy, outcome_label, percentage
from .signal_parameters import PEER_PREFIX, STOCK_PREFIX
from .signal_two_stage import (
    CALIBRATION_POLICY,
    TwoStageCase,
    calibrate_movement,
    evaluate_two_stage,
    fit_two_stage,
    sigmoid,
)


POLICY = "broad-parameters-ridge-v1"
ACTIONS = tuple(ACTION_BY_VIEW.values())
VIEW_BY_ACTION = {action: view for view, action in ACTION_BY_VIEW.items()}
MIN_TRAIN_CALLS = 90
MIN_TRAIN_DATES = 5
MIN_CLASS_CALLS = 12
MIN_ACTIVE_INPUTS = 20
MIN_INPUT_COVERAGE = 0.50
MIN_SCORE_MARGIN = 0.05
RIDGE_PENALTY = 0.10
ADAPTIVE_POLICY = "adaptive-parameter-ensemble-v1"
MODELS = ("linear", "nonlinear", "blend")
MIN_MATCHED_VALIDATION = 48
MIN_VALIDATION_DATES = 3
MIN_VALIDATION_UPLIFT = 0.02
HIGH_MARGIN = 0.20
CONTEXT_POLICY = "stock-and-sector-context-v1"
CONTEXT_SELECTION_POLICY = "validated-stock-context-v1"
MIN_ACTIVE_CONTEXT_INPUTS = 4
CONTEXT_PENALTY = 0.20
CHART_POLICY = "daily-chart-patterns-shadow-v1"
CHART_PENALTY = 0.30
MIN_PATTERN_EVENTS = 6


@dataclass(frozen=True)
class ParameterCall:
    issued_on: date
    settled_on: date
    view: str
    stock_return: float
    inputs: dict[str, float]
    context: dict[str, float] = field(default_factory=dict)
    patterns: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ParameterFit:
    keys: np.ndarray
    centers: np.ndarray
    scales: np.ndarray
    linear: np.ndarray
    interaction_indices: np.ndarray
    nonlinear: np.ndarray
    two_stage: np.ndarray


@dataclass(frozen=True)
class ContextFit:
    keys: np.ndarray
    centers: np.ndarray
    scales: np.ndarray
    weights: np.ndarray
    context_columns: np.ndarray


def design(inputs, keys):
    values = np.array([[row.get(key, np.nan) for key in keys] for row in inputs])
    return np.clip(values, -1e12, 1e12)


def transform(values, centers, scales):
    scaled = np.clip((values - centers) / scales, -4.0, 4.0)
    # Centered zero encodes the training median for an unavailable input.
    return np.column_stack((np.ones(len(values)), np.nan_to_num(scaled)))


def ridge(matrix, weights, targets, penalty):
    weighted = matrix.T * weights
    regularizer = np.eye(matrix.shape[1]) * (len(matrix) * penalty)
    regularizer[0, 0] = 0
    return np.linalg.solve(weighted @ matrix + regularizer, weighted @ targets)


def nonlinear_terms(matrix, indices):
    features = matrix[:, indices]
    products = [features[:, left] * features[:, right] for left, right in combinations(range(6), 2)]
    extra = np.column_stack((features**2, *products))
    return np.column_stack((matrix, np.clip(extra, -4.0, 4.0)))


def training_design(rows, inputs, hold_band):
    if len(rows) < MIN_TRAIN_CALLS or len({row.issued_on for row in rows}) < MIN_TRAIN_DATES:
        return None
    labels = np.array([ACTIONS.index(outcome_label(row.stock_return, hold_band)) for row in rows])
    class_counts = np.bincount(labels, minlength=len(ACTIONS))
    if min(class_counts) < MIN_CLASS_CALLS:
        return None
    keys = np.array(sorted({key for row in inputs for key in row}))
    values = design(inputs, keys)
    supported = (np.isfinite(values).sum(axis=0) >= max(20, len(rows) / 5))
    keys, values = keys[supported], values[:, supported]
    if len(keys) < MIN_ACTIVE_INPUTS:
        return None
    centers = np.nanmedian(values, axis=0)
    scales = np.nanpercentile(values, 75, axis=0) - np.nanpercentile(values, 25, axis=0)
    varies = scales > 1e-12
    for column, key in enumerate(keys):
        if key.startswith(PATTERN_PREFIX):
            events = np.isfinite(values[:, column]) & (values[:, column] != 0)
            dates = {row.issued_on for row, event in zip(rows, events) if event}
            varies[column] = (
                events.sum() >= MIN_PATTERN_EVENTS
                and (values[:, column] == 0).sum() >= MIN_PATTERN_EVENTS
                and len(dates) >= MIN_VALIDATION_DATES
            )
            centers[column] = 0
            scales[column] = 1
    keys, centers, scales, values = keys[varies], centers[varies], scales[varies], values[:, varies]
    if len(keys) < MIN_ACTIVE_INPUTS:
        return None

    # Equal weight per outcome class controls domination by a common Hold label.
    matrix = transform(values, centers, scales)
    weights = len(rows) / (len(ACTIONS) * class_counts[labels])
    targets = np.eye(len(ACTIONS))[labels]
    return keys, centers, scales, matrix, weights, targets, labels


def fit(rows, hold_band):
    data = training_design(rows, [row.inputs for row in rows], hold_band)
    if data is None:
        return None
    keys, centers, scales, matrix, weights, targets, labels = data
    fitted = ridge(matrix, weights, targets, RIDGE_PENALTY)

    # Limit interactions to inputs ranked using only this month's training outcomes.
    features = matrix[:, 1:]
    centered_targets = (targets - 1 / len(ACTIONS)) * weights[:, None]
    relevance = np.max(np.abs(features.T @ centered_targets), axis=1)
    relevance += np.max(np.abs((features**2).T @ centered_targets), axis=1)
    indices = 1 + np.argsort(-relevance, kind="stable")[:12]
    latest = max(row.issued_on for row in rows)
    recency = np.exp2(-np.array([(latest - row.issued_on).days for row in rows]) / 365)
    class_mass = np.bincount(labels, weights=recency, minlength=len(ACTIONS))
    recent_weights = recency * len(rows) / (len(ACTIONS) * class_mass[labels])
    nonlinear = ridge(nonlinear_terms(matrix, indices), recent_weights, targets, penalty=0.20)
    moved = labels != ACTIONS.index("hold")
    rose = labels == ACTIONS.index("buy")
    return ParameterFit(keys, centers, scales, fitted, indices, nonlinear, fit_two_stage(matrix, moved, rose))


def contextual_forecasts(training, sample, base_scores, hold_band):
    data = training_design(training, [row.inputs | row.context for row in training], hold_band)
    if data is None:
        return (), [None] * len(sample)
    keys, centers, scales, matrix, weights, targets, _ = data
    context = np.array([key.startswith((PEER_PREFIX, STOCK_PREFIX)) for key in keys])
    if context.sum() < MIN_ACTIVE_CONTEXT_INPUTS:
        return (), [None] * len(sample)
    # Stronger shrinkage prevents repeated price and peer signals from dominating.
    penalty = np.r_[0, np.where(context, CONTEXT_PENALTY, RIDGE_PENALTY)]
    model = ContextFit(keys, centers, scales, ridge(matrix, weights, targets, penalty), context)
    values = design([row.inputs | row.context for row in sample], model.keys)
    present = np.isfinite(values)
    ready = (present.mean(axis=1) >= MIN_INPUT_COVERAGE) & (
        present[:, model.context_columns].mean(axis=1) >= MIN_INPUT_COVERAGE
    )
    scores = transform(values, model.centers, model.scales) @ model.weights
    blended = predictions((base_scores + scores) / 2)
    return model.keys.tolist(), [vote if valid else None for vote, valid in zip(blended, ready)]


def chart_comparisons(training, sample, base_scores, hold_band):
    data = training_design(training, [row.inputs | row.context | row.patterns for row in training], hold_band)
    if data is None:
        return (), {}
    keys, centers, scales, matrix, weights, targets, _ = data
    chart = np.array([key.startswith(PATTERN_PREFIX) for key in keys])
    if not chart.any():
        return (), {}
    values = design([row.inputs | row.context | row.patterns for row in sample], keys)
    has_pattern = np.any(np.isfinite(values[:, chart]) & (values[:, chart] != 0), axis=1)
    covered = np.isfinite(values[:, ~chart]).mean(axis=1) >= MIN_INPUT_COVERAGE
    eligible = np.flatnonzero(has_pattern & covered)
    if not len(eligible):
        return keys[chart].tolist(), {}
    context = np.array([key.startswith((PEER_PREFIX, STOCK_PREFIX)) for key in keys])
    penalty = np.r_[0, np.where(chart, CHART_PENALTY, np.where(context, CONTEXT_PENALTY, RIDGE_PENALTY))]
    core = np.r_[True, ~chart]
    features = transform(values[eligible], centers, scales)
    candidate = features @ ridge(matrix, weights, targets, penalty)
    control = features[:, core] @ ridge(matrix[:, core], weights, targets, penalty[core])
    candidate_votes = predictions((base_scores[eligible] + candidate) / 2)
    control_votes = predictions((base_scores[eligible] + control) / 2)
    return keys[chart].tolist(), dict(zip(eligible, zip(candidate_votes, control_votes)))


def predictions(scores):
    order = np.argsort(scores, axis=1)[:, -2:]
    margin = np.take_along_axis(scores, order, axis=1)
    views = [VIEW_BY_ACTION[ACTIONS[index]] for index in order[:, 1]]
    return list(zip(views, margin[:, 1] - margin[:, 0]))


def select_model(hits, validation_calls, validation_dates):
    if validation_calls < MIN_MATCHED_VALIDATION or len(validation_dates) < MIN_VALIDATION_DATES:
        return "linear"
    best = max(MODELS, key=lambda choice: hits[choice])
    if hits[best] - hits["linear"] >= MIN_VALIDATION_UPLIFT * validation_calls:
        return best
    return "linear"


def context_qualifies(hits, calls, dates):
    return (
        calls >= MIN_MATCHED_VALIDATION
        and len(dates) >= MIN_VALIDATION_DATES
        and hits["context"] - hits["adaptive"] >= MIN_VALIDATION_UPLIFT * calls
    )


def walk_forward_parameters(calls, earlier_calls, hold_band_pct, *, observe=None):
    months = defaultdict(list)
    for is_test, group in ((False, earlier_calls), (True, calls)):
        for call in group:
            months[call.issued_on.replace(day=1)].append((call, is_test))

    available = sorted(
        (call for call in [*earlier_calls, *calls] if call.inputs),
        key=lambda call: call.settled_on,
    )
    observed = []
    incumbent = []
    issued_adaptive = []
    incumbent_adaptive = []
    paired_adaptive = []
    paired_linear = []
    context_issued = []
    context_incumbent = []
    context_paired = []
    context_base = []
    context_decisions = Counter()
    context_features = set()
    chart_features = set()
    chart_candidate = []
    chart_control = []
    chart_counts = Counter()
    context_selected = []
    context_selected_base = []
    context_selected_paired = []
    context_selection = {}
    context_pending = []
    context_history_hits = Counter()
    context_history_count = 0
    context_history_dates = set()
    high_margin = []
    high_margin_incumbent = []
    two_stage_cases = []
    archived_stage_cases = []
    adaptive_decisions = Counter()
    validation_hits = Counter()
    validation_size = 0
    validation_dates = set()
    pending = []
    sequence = count()
    decisions = Counter()
    trained_rows = 0
    monthly = {}
    selection = {}
    for month, observations in sorted(months.items()):
        while trained_rows < len(available) and available[trained_rows].settled_on < month:
            trained_rows += 1
        while pending and pending[0][0] < month:
            _, _, issued_on, hits = heappop(pending)
            validation_size += 1
            validation_dates.add(issued_on)
            validation_hits.update(hits)
        while context_pending and context_pending[0][0] < month:
            _, _, issued_on, context_hit, adaptive_hit = heappop(context_pending)
            context_history_count += 1
            context_history_dates.add(issued_on)
            context_history_hits["context"] += context_hit
            context_history_hits["adaptive"] += adaptive_hit
        training = available[:trained_rows]
        model = fit(training, hold_band_pct / 100)
        test_count = sum(is_test for _, is_test in observations)
        if model is None:
            if test_count:
                decisions["insufficient_training_evidence"] += test_count
                adaptive_decisions["insufficient_training_evidence"] += test_count
                context_decisions["insufficient_training_evidence"] += test_count
            continue
        sample = [call for call, _ in observations]
        values = design([call.inputs for call in sample], model.keys)
        matrix = transform(values, model.centers, model.scales)
        linear = matrix @ model.linear
        nonlinear = nonlinear_terms(matrix, model.interaction_indices) @ model.nonlinear
        stage_scores = sigmoid(matrix @ model.two_stage)
        scores = {"linear": linear, "nonlinear": nonlinear, "blend": (linear + nonlinear) / 2}
        forecasts = {name: predictions(result) for name, result in scores.items()}
        chosen = select_model(validation_hits, validation_size, validation_dates)
        features, context_votes = contextual_forecasts(training, sample, scores[chosen], hold_band_pct / 100)
        if test_count and any(call.patterns for call in sample):
            fitted_chart, chart_votes = chart_comparisons(training, sample, scores[chosen], hold_band_pct / 100)
            chart_features.update(fitted_chart)
        else:
            chart_votes = {}
        use_context = context_qualifies(context_history_hits, context_history_count, context_history_dates)
        if test_count:
            context_features.update(features)
            context_selection[month.isoformat()] = {
                "selected": "stock_context" if use_context else "adaptive",
                "prior_settled_paired_calls": context_history_count,
                "prior_distinct_call_dates": len(context_history_dates),
                "context_accuracy_pct": percentage(context_history_hits["context"], context_history_count),
                "adaptive_accuracy_pct": percentage(context_history_hits["adaptive"], context_history_count),
            }
            monthly[month.isoformat()] = {"trained_calls": trained_rows, "active_inputs": len(model.keys)}
            selection[month.isoformat()] = {
                "selected_model": chosen,
                "prior_settled_paired_calls": validation_size,
                "prior_distinct_call_dates": len(validation_dates),
                "prior_accuracy_pct": {
                    name: percentage(validation_hits[name], validation_size) for name in MODELS
                },
            }
        for index, (call, is_test) in enumerate(observations):
            if np.isfinite(values[index]).mean() < MIN_INPUT_COVERAGE:
                if is_test:
                    decisions["missing_test_inputs"] += 1
                    adaptive_decisions["missing_test_inputs"] += 1
                    context_decisions["missing_test_inputs"] += 1
                continue
            candidates = {name: forecast[index] for name, forecast in forecasts.items()}
            if all(margin >= MIN_SCORE_MARGIN for _, margin in candidates.values()):
                actual = outcome_label(call.stock_return, hold_band_pct / 100)
                hits = {name: ACTION_BY_VIEW[view] == actual for name, (view, _) in candidates.items()}
                heappush(pending, (call.settled_on, next(sequence), call.issued_on, hits))
            selected_view, selected_margin = candidates[chosen]
            context_vote = context_votes[index]
            if context_vote is not None and min(context_vote[1], selected_margin) >= MIN_SCORE_MARGIN:
                actual = outcome_label(call.stock_return, hold_band_pct / 100)
                heappush(
                    context_pending,
                    (
                        call.settled_on,
                        next(sequence),
                        call.issued_on,
                        ACTION_BY_VIEW[context_vote[0]] == actual,
                        ACTION_BY_VIEW[selected_view] == actual,
                    ),
                )
            move, up_given_move = stage_scores[index]
            stage_case = TwoStageCase(
                call.stock_return,
                call.view,
                selected_view if selected_margin >= MIN_SCORE_MARGIN else None,
                move,
                up_given_move,
                call.issued_on,
                call.settled_on,
            )
            if not is_test:
                archived_stage_cases.append(stage_case)
                continue
            if observe is not None:
                observe(call, candidates[chosen], chart_votes.get(index))
            if index in chart_votes:
                (chart_view, chart_margin), (control_view, control_margin) = chart_votes[index]
                chart_counts["detected_fitted_pattern"] += 1
                if min(chart_margin, control_margin) >= MIN_SCORE_MARGIN:
                    chart_candidate.append((chart_view, call.stock_return))
                    chart_control.append((control_view, call.stock_return))
                    chart_counts["changed_call"] += int(chart_view != control_view)
            two_stage_cases.append(stage_case)
            linear_view, linear_margin = candidates["linear"]
            adaptive_result = (selected_view, call.stock_return)
            legacy_result = (call.view, call.stock_return)
            context_view, context_margin = context_vote or (selected_view, selected_margin)
            final_view, final_margin = (context_view, context_margin) if use_context else (selected_view, selected_margin)
            if final_margin >= MIN_SCORE_MARGIN:
                final_result = (final_view, call.stock_return)
                context_selected.append(final_result)
                if selected_margin >= MIN_SCORE_MARGIN:
                    context_selected_paired.append(final_result)
                    context_selected_base.append(adaptive_result)
            if context_margin >= MIN_SCORE_MARGIN:
                reason = "issued_with_stock_context" if context_vote is not None else "issued_with_adaptive_fallback"
                context_decisions[reason] += 1
                context_issued.append((context_view, call.stock_return))
                context_incumbent.append(legacy_result)
                if context_vote is not None and selected_margin >= MIN_SCORE_MARGIN:
                    context_paired.append((context_view, call.stock_return))
                    context_base.append(adaptive_result)
            else:
                context_decisions["ambiguous_score"] += 1
            if selected_margin >= MIN_SCORE_MARGIN:
                adaptive_decisions["issued"] += 1
                issued_adaptive.append(adaptive_result)
                incumbent_adaptive.append(legacy_result)
                if selected_margin >= HIGH_MARGIN:
                    high_margin.append(adaptive_result)
                    high_margin_incumbent.append(legacy_result)
                if linear_margin >= MIN_SCORE_MARGIN:
                    paired_adaptive.append(adaptive_result)
                    paired_linear.append((linear_view, call.stock_return))
            else:
                adaptive_decisions["ambiguous_score"] += 1
            if linear_margin < MIN_SCORE_MARGIN:
                decisions["ambiguous_score"] += 1
                continue
            decisions["issued"] += 1
            observed.append((linear_view, call.stock_return))
            incumbent.append(legacy_result)
    skips = {
        reason: decisions[reason]
        for reason in ("insufficient_training_evidence", "missing_test_inputs")
        if reason in decisions
    }
    calibrated, monthly_calibration = calibrate_movement(
        two_stage_cases, archived_stage_cases, hold_band_pct
    )
    return {
        "policy": POLICY,
        "eligible_calls": len(calls),
        "calls_with_parameter_snapshot": sum(bool(call.inputs) for call in calls),
        "coverage_pct": percentage(len(observed), len(calls)),
        "decisions": dict(decisions),
        "monthly_training": monthly,
        "candidate_on_issued_calls": action_accuracy(observed, hold_band_pct),
        "incumbent_on_same_calls": action_accuracy(incumbent, hold_band_pct),
        "chart_pattern_candidate": {
            "policy": CHART_POLICY,
            "active_pattern_ids": sorted(chart_features),
            "calls_with_adjusted_chart_history": sum(bool(call.patterns) for call in calls),
            "calls_with_fitted_pattern": chart_counts["detected_fitted_pattern"],
            "changed_paired_calls": chart_counts["changed_call"],
            "coverage_pct": percentage(len(chart_candidate), len(calls)),
            "candidate_on_same_calls": action_accuracy(chart_candidate, hold_band_pct),
            "control_on_same_calls": action_accuracy(chart_control, hold_band_pct),
        },
        "stock_aware_candidate": {
            "policy": CONTEXT_POLICY,
            "coverage_pct": percentage(len(context_issued), len(calls)),
            "decisions": dict(context_decisions),
            "active_parameter_ids": sorted(context_features),
            "on_issued_calls": action_accuracy(context_issued, hold_band_pct),
            "incumbent_on_same_calls": action_accuracy(context_incumbent, hold_band_pct),
            "paired_with_adaptive_on_context_calls": {
                "stock_aware": action_accuracy(context_paired, hold_band_pct),
                "adaptive": action_accuracy(context_base, hold_band_pct),
            },
        },
        "validated_stock_context_candidate": {
            "policy": CONTEXT_SELECTION_POLICY,
            "eligible_calls": len(calls),
            "coverage_pct": percentage(len(context_selected), len(calls)),
            "monthly_selection": context_selection,
            "on_issued_calls": action_accuracy(context_selected, hold_band_pct),
            "paired_with_adaptive": {
                "validated": action_accuracy(context_selected_paired, hold_band_pct),
                "adaptive": action_accuracy(context_selected_base, hold_band_pct),
            },
        },
        "two_stage_candidate": evaluate_two_stage(
            two_stage_cases, skips, len(calls), hold_band_pct
        ),
        "calibrated_two_stage_candidate": {
            **evaluate_two_stage(calibrated, skips, len(calls), hold_band_pct),
            "policy": CALIBRATION_POLICY,
            "monthly_calibration": monthly_calibration,
        },
        "adaptive_candidate": {
            "policy": ADAPTIVE_POLICY,
            "coverage_pct": percentage(len(issued_adaptive), len(calls)),
            "decisions": dict(adaptive_decisions),
            "monthly_selection": selection,
            "on_issued_calls": action_accuracy(issued_adaptive, hold_band_pct),
            "incumbent_on_same_calls": action_accuracy(incumbent_adaptive, hold_band_pct),
            "paired_with_linear": {
                "adaptive": action_accuracy(paired_adaptive, hold_band_pct),
                "linear": action_accuracy(paired_linear, hold_band_pct),
            },
            "high_margin": {
                "minimum_score_margin": HIGH_MARGIN,
                "coverage_pct": percentage(len(high_margin), len(calls)),
                "on_issued_calls": action_accuracy(high_margin, hold_band_pct),
                "incumbent_on_same_calls": action_accuracy(high_margin_incumbent, hold_band_pct),
            },
        },
    }
