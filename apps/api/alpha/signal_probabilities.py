"""Probability forecasts for price moves, evaluated on chronological market outcomes."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from heapq import heappop, heappush
from itertools import count
from math import isfinite, log1p, sqrt

import numpy as np

from .signal_outcomes import action_accuracy, outcome_label, percentage
from .signal_parameter_model import (
    ACTIONS, MIN_INPUT_COVERAGE, RIDGE_PENALTY, VIEW_BY_ACTION,
    design, ridge, training_design, transform,
)
from .signal_two_stage import fit_two_stage, sigmoid


POLICY = "volatility-scaled-return-distribution-v1"
MIN_ERROR_ROWS = 90
MIN_ERROR_DATES = 6
CALIBRATION_DAYS = 730
PROBABILITY_LEVELS = (0.50, 0.60, 0.70, 0.80, 0.90)
MODELS = ("return_distribution", "two_stage", "settled_frequency")
BLEND_MODEL = "settled_brier_blend"
BLEND_POLICY = "settled-brier-pool-v1"
RECENT_DATES = 8
BLEND_WEIGHTS = np.array([
    (distribution / 4, stage / 4, (4 - distribution - stage) / 4)
    for distribution in range(5) for stage in range(5 - distribution)
])


@dataclass(frozen=True)
class ProbabilityInput:
    issued_on: date
    inputs: dict[str, float]
    context: dict[str, float]


def blend_weights(settled, month):
    """Use only forecasts settled before the new month and weight dates equally."""
    earliest = month - timedelta(days=CALIBRATION_DAYS)
    comparable = [item for item in settled if item[0] >= earliest]
    counts = Counter(day for day, _, _ in comparable)
    if len(counts) < MIN_ERROR_DATES or len(comparable) < MIN_ERROR_ROWS:
        return BLEND_WEIGHTS[0]
    models = np.array([values for _, _, values in comparable])
    actual = np.eye(len(ACTIONS))[[label for _, label, _ in comparable]]
    pooled = np.einsum("wm,nmc->nwc", BLEND_WEIGHTS, models)
    losses = ((pooled - actual[:, None, :]) ** 2).sum(axis=2)
    date_weights = [1 / counts[day] for day, _, _ in comparable]
    return BLEND_WEIGHTS[np.argmin(np.average(losses, weights=date_weights, axis=0))]


def observed_outcome(call, band):
    return ACTIONS.index(outcome_label(call.stock_return, band))


def call_volatility(call, sessions):
    daily = (call.inputs | call.context).get(f"stock_volatility_{sessions}")
    if daily is None or not isfinite(daily) or daily < 0:
        return None
    return max(0.005, daily * sqrt(sessions))


def fit_forecasts(training, sample, band, sessions):
    train_with_scale = [
        (call, volatility)
        for call in training
        if (volatility := call_volatility(call, sessions)) is not None and call.stock_return > -1
    ]
    train = [call for call, _ in train_with_scale]
    data = training_design(train, [call.inputs | call.context for call in train], band)
    if data is None:
        return {}
    keys, centers, scales, matrix, _, _, labels = data
    targets = np.array([log1p(call.stock_return) / volatility for call, volatility in train_with_scale])
    limits = np.percentile(targets, [2, 98])
    date_counts = Counter(call.issued_on for call in train)
    weights = np.array([len(train) / (len(date_counts) * date_counts[call.issued_on]) for call in train])
    location = ridge(matrix, weights, np.clip(targets, *limits), RIDGE_PENALTY)
    moved = labels != ACTIONS.index("hold")
    up = labels == ACTIONS.index("buy")
    binary = fit_two_stage(matrix, moved, up)
    forecasts = {}
    for index, call in enumerate(sample):
        volatility = call_volatility(call, sessions)
        if volatility is not None:
            forecasts[index] = volatility
    if not forecasts:
        return {}
    indices = list(forecasts)
    raw = design([sample[i].inputs | sample[i].context for i in indices], keys)
    ready = np.isfinite(raw).mean(axis=1) >= MIN_INPUT_COVERAGE
    features = transform(raw, centers, scales)
    centers_out = features @ location
    stage = sigmoid(features @ binary)
    return {
        index: (float(center), forecasts[index], move * up_given_move, move * (1 - up_given_move), 1 - move)
        for index, valid, center, (move, up_given_move) in zip(indices, ready, centers_out, stage) if valid
    }


def distribution_probabilities(errors, location, volatility, band):
    lower = np.searchsorted(errors, log1p(-band) / volatility - location, side="left")
    upper = np.searchsorted(errors, log1p(band) / volatility - location, side="right")
    return (np.array([len(errors) - upper, lower, upper - lower]) + 1) / (len(errors) + 3)


def summarize(rows, name, eligible, band_pct):
    predicted = np.array([row[1][name] for row in rows]).reshape((-1, len(ACTIONS)))
    actual = np.array([observed_outcome(call, band_pct / 100) for call, _ in rows], dtype=int)
    best = np.argmax(predicted, axis=1)
    confidence = predicted[np.arange(len(best)), best]
    comparison = [(VIEW_BY_ACTION[ACTIONS[index]], call.stock_return) for index, (call, _) in zip(best, rows)]
    hits = best == actual
    thresholds = {}
    for minimum in PROBABILITY_LEVELS:
        mask = confidence >= minimum
        matching = int(mask.sum())
        correct = int(hits[mask].sum())
        thresholds[str(round(minimum * 100))] = {
            "calls": matching,
            "correct": correct,
            "accuracy_pct": percentage(correct, matching),
            "eligible_coverage_pct": percentage(matching, eligible),
            "decision_dates": len({call.issued_on for (call, _), covered in zip(rows, mask) if covered}),
        }
    brier = np.mean(np.square(predicted - np.eye(len(ACTIONS))[actual]).sum(axis=1)) if len(rows) else None
    return {
        "brier_score": float(brier) if brier is not None else None,
        "accuracy": action_accuracy(comparison, band_pct),
        "maximum_probability_pct": float(confidence.max() * 100) if len(rows) else None,
        "confidence_thresholds": thresholds,
    }


def walk_forward_probabilities(calls, archived, hold_band_pct, sessions, *, observe=None, future=(), observe_future=None):
    if not 0 < hold_band_pct < 100:
        return None
    band = hold_band_pct / 100
    months = defaultdict(list)
    for is_test, history in ((False, archived), (True, calls)):
        for call in history:
            months[call.issued_on.replace(day=1)].append((call, is_test))
    for call in future:
        months[call.issued_on.replace(day=1)].append((call, None))
    available = sorted((call for call in [*archived, *calls] if call.inputs), key=lambda call: call.settled_on)
    settled = 0
    pending = []
    errors = []
    pending_blend = []
    settled_blend = []
    sequence = count()
    recent_outcomes = defaultdict(Counter)
    rows = []
    monthly_weights = {}
    for month, observations in sorted(months.items()):
        while settled < len(available) and available[settled].settled_on < month:
            call = available[settled]
            recent_outcomes[call.issued_on][observed_outcome(call, band)] += 1
            settled += 1
        while pending and pending[0][0] < month:
            _, _, issued, error = heappop(pending)
            errors.append((issued, error))
        while pending_blend and pending_blend[0][0] < month:
            _, _, issued, actual, values = heappop(pending_blend)
            settled_blend.append((issued, actual, values))
        earliest = month - timedelta(days=CALIBRATION_DAYS)
        errors = [item for item in errors if item[0] >= earliest]
        calibrated = len(errors) >= MIN_ERROR_ROWS and len({day for day, _ in errors}) >= MIN_ERROR_DATES
        empirical_errors = np.sort([value for _, value in errors]) if calibrated else None
        settled_blend = [item for item in settled_blend if item[0] >= earliest]
        weights = blend_weights(settled_blend, month)
        if any(is_test is not False for _, is_test in observations):
            monthly_weights[month.isoformat()] = dict(zip(MODELS, weights.tolist()))
        counts = Counter()
        for day in sorted(recent_outcomes)[-RECENT_DATES:]:
            counts.update(recent_outcomes[day])
        priors = (np.array([counts[i] for i in range(len(ACTIONS))]) + 1) / (counts.total() + len(ACTIONS))
        sample = [call for call, _ in observations]
        fitted = fit_forecasts(available[:settled], sample, band, sessions)
        for index, (location, scale, buy, sell, hold) in fitted.items():
            call, is_test = observations[index]
            if is_test is not None and call.stock_return > -1:
                error = log1p(call.stock_return) / scale - location
                heappush(pending, (call.settled_on, next(sequence), call.issued_on, error))
            if empirical_errors is None:
                continue
            probabilities = np.array([
                distribution_probabilities(empirical_errors, location, scale, band),
                [buy, sell, hold],
                priors,
            ])
            forecasts = dict(zip(MODELS, probabilities))
            forecasts[BLEND_MODEL] = weights @ probabilities
            if is_test is None and observe_future is not None:
                observe_future(call, forecasts)
            elif is_test is not None:
                heappush(pending_blend, (
                    call.settled_on, next(sequence), call.issued_on, observed_outcome(call, band), probabilities
                ))
            if is_test:
                rows.append((call, forecasts))
                if observe is not None:
                    observe(call, forecasts)
    return {
        "policy": POLICY,
        "blend_policy": BLEND_POLICY,
        "eligible_calls": len(calls),
        "matched_probabilities": len(rows),
        "matched_coverage_pct": percentage(len(rows), len(calls)),
        "models": {name: summarize(rows, name, len(calls), hold_band_pct) for name in (*MODELS, BLEND_MODEL)},
        "monthly_blend_weights": monthly_weights,
    }
