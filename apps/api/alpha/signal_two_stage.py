"""Separate the likelihood of a meaningful move from its direction."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date

import numpy as np

from .signal_outcomes import action_accuracy, outcome_label, percentage


POLICY = "two-stage-move-direction-v1"
CALIBRATION_POLICY = "two-stage-calibrated-move-v1"
LOW_PROBABILITY = 0.40
HIGH_PROBABILITY = 0.60
REGULARIZATION = 0.10
MAX_FIT_STEPS = 16
MIN_CALIBRATION_CALLS = 60
MIN_CALIBRATION_OUTCOMES = 12
MIN_CALIBRATION_DATES = 4


def sigmoid(logits):
    return 1.0 / (1.0 + np.exp(-np.clip(logits, -35.0, 35.0)))


def fit_binary(matrix, target, regularization=REGULARIZATION, *, sample_weights=None, offsets=None):
    # All training classes have support before these two fits are attempted.
    mass = np.ones(len(matrix)) if sample_weights is None else sample_weights
    weights = np.zeros(matrix.shape[1])
    base_rate = np.average(target, weights=mass)
    base_logit = np.log(base_rate / (1.0 - base_rate))
    fixed = 0 if offsets is None else np.asarray(offsets)
    weights[0] = base_logit - (0 if offsets is None else np.average(fixed, weights=mass))
    penalty = np.eye(matrix.shape[1]) * regularization * mass.sum()
    penalty[0, 0] = 0.0
    for _ in range(MAX_FIT_STEPS):
        estimated = sigmoid(matrix @ weights + fixed)
        slope = mass * estimated * (1.0 - estimated)
        gradient = matrix.T @ (mass * (estimated - target)) + penalty @ weights
        hessian = (matrix.T * slope) @ matrix + penalty
        step = np.linalg.solve(hessian, gradient)
        if np.max(np.abs(step)) < 1e-7:
            break
        # Bound the largest logit change so the Newton step stays local.
        change = np.max(np.abs(matrix @ step))
        weights -= step * min(1.0, 3.0 / max(change, 1e-12))
    return weights


def fit_two_stage(matrix, moved, rose, *, sample_weights=None, regularization=REGULARIZATION):
    move_weights = sample_weights[moved] if sample_weights is not None else None
    return np.column_stack((
        fit_binary(matrix, moved, regularization, sample_weights=sample_weights),
        fit_binary(matrix[moved], rose[moved], regularization, sample_weights=move_weights),
    ))


def decide(move, up_given_move):
    if move <= LOW_PROBABILITY:
        return "mixed", "issued"
    if move < HIGH_PROBABILITY:
        return None, "uncertain_move_size"
    if up_given_move >= HIGH_PROBABILITY:
        return "bullish", "issued"
    if up_given_move <= LOW_PROBABILITY:
        return "bearish", "issued"
    return None, "uncertain_direction"


@dataclass(frozen=True)
class TwoStageCase:
    stock_return: float
    incumbent_view: str
    adaptive_view: str | None
    move: float
    up_given_move: float
    issued_on: date
    settled_on: date


def calibration_design(cases):
    probabilities = np.clip([case.move for case in cases], 1e-6, 1 - 1e-6)
    return np.column_stack((np.ones(len(cases)), np.log(probabilities / (1 - probabilities))))


def calibrate_movement(cases, archived, hold_band_pct):
    if not cases:
        return [], {}
    by_month = defaultdict(list)
    for case in cases:
        by_month[case.issued_on.replace(day=1)].append(case)
    available = sorted([*archived, *cases], key=lambda case: case.settled_on)
    counts = {}
    calibrated = []
    end = 0
    for month, sample in sorted(by_month.items()):
        while end < len(available) and available[end].settled_on < month:
            end += 1
        training = available[:end]
        enough = (
            end >= MIN_CALIBRATION_CALLS
            and len({case.issued_on for case in training}) >= MIN_CALIBRATION_DATES
        )
        if enough:
            moved = np.array([
                outcome_label(case.stock_return, hold_band_pct / 100) != "hold" for case in training
            ])
            enough = min(moved.sum(), len(moved) - moved.sum()) >= MIN_CALIBRATION_OUTCOMES
        counts[month.isoformat()] = {"settled_calls": end, "fitted": bool(enough)}
        if enough:
            weights = fit_binary(calibration_design(training), moved, regularization=0.02)
            estimates = sigmoid(calibration_design(sample) @ weights)
            calibrated.extend(replace(case, move=estimate) for case, estimate in zip(sample, estimates))
        else:
            calibrated.extend(sample)
    return calibrated, counts


def evaluate_two_stage(cases, model_skips, eligible, hold_band_pct):
    decisions = Counter(model_skips)
    issued, incumbent, paired, adaptive = [], [], [], []
    move_squared_error = 0.0
    direction_squared_error = 0.0
    moved_count = 0
    for case in cases:
        actual = outcome_label(case.stock_return, hold_band_pct / 100)
        moved = actual != "hold"
        move_squared_error += float(case.move - moved) ** 2
        if moved:
            moved_count += 1
            direction_squared_error += float(case.up_given_move - (actual == "buy")) ** 2

        view, reason = decide(case.move, case.up_given_move)
        decisions[reason] += 1
        if view is None:
            continue
        issued.append((view, case.stock_return))
        incumbent.append((case.incumbent_view, case.stock_return))
        if case.adaptive_view is not None:
            paired.append((view, case.stock_return))
            adaptive.append((case.adaptive_view, case.stock_return))

    return {
        "policy": POLICY,
        "limits": {"low": LOW_PROBABILITY, "high": HIGH_PROBABILITY},
        "eligible_calls": eligible,
        "coverage_pct": percentage(len(issued), eligible),
        "decisions": dict(decisions),
        "on_issued_calls": action_accuracy(issued, hold_band_pct),
        "incumbent_on_same_calls": action_accuracy(incumbent, hold_band_pct),
        "paired_with_adaptive": {
            "two_stage": action_accuracy(paired, hold_band_pct),
            "adaptive": action_accuracy(adaptive, hold_band_pct),
        },
        "brier_scores": {
            "move_size": {"calls": len(cases), "score": round(move_squared_error / len(cases), 6) if cases else None},
            "direction_given_move": {
                "calls": moved_count,
                "score": round(direction_squared_error / moved_count, 6) if moved_count else None,
            },
        },
    }
