"""Walk-forward move-size and direction estimates with separate evidence for each action."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from math import log, log1p

import numpy as np

from .signal_outcomes import action_accuracy, outcome_label, percentage
from .signal_parameter_model import ACTIONS, VIEW_BY_ACTION
from .signal_recalibration import LOOKBACK_DAYS, MIN_CLASS_OUTCOMES, MIN_DATES, MIN_ROWS
from .signal_two_stage import fit_binary, sigmoid


POLICY = "volatility-action-specialists-v1"
THRESHOLDS = (.40, .50, .60, .70, .80, .90)
DIAGNOSTIC_LEVELS = (.20, .25, .30, .35, *THRESHOLDS)
MIN_ACTION_ROWS = 48
RESEARCH_PRECISION_FLOOR = .55
MIN_BASELINE_LIFT = .03
BUY, _, HOLD = range(len(ACTIONS))


@dataclass(frozen=True)
class ActionCase:
    symbol: str
    issued_on: date
    settled_on: date
    stock_return: float
    trailing_return: float
    horizon_volatility: float
    probabilities: np.ndarray


def log_odds(values):
    probabilities = np.clip(values, .01, .99)
    return np.log(probabilities / (1 - probabilities))


def move_and_direction(rows, band):
    probabilities = np.array([row.probabilities for row in rows])
    move = 1 - probabilities[:, HOLD]
    up = np.divide(probabilities[:, BUY], move, out=np.full_like(move, .5), where=move > 0)
    volatility = [max(row.horizon_volatility, .005) for row in rows]
    risk = np.clip([log(scale / band) for scale in volatility], -4, 4)
    momentum = np.clip([log1p(row.trailing_return) / vol for row, vol in zip(rows, volatility)], -4, 4)
    intercept = np.ones(len(rows))
    return (np.column_stack((intercept, log_odds(move), risk)),
            np.column_stack((intercept, log_odds(up), momentum)))


def specialist_forecasts(training, sample, band):
    counts = Counter(row.issued_on for row in training)
    if len(training) < MIN_ROWS or len(counts) < MIN_DATES:
        return None
    actual = np.array([ACTIONS.index(outcome_label(row.stock_return, band)) for row in training])
    if min(np.bincount(actual, minlength=len(ACTIONS))) < MIN_CLASS_OUTCOMES:
        return None
    past_move, past_direction = move_and_direction(training, band)
    future_move, future_direction = move_and_direction(sample, band)
    weights = np.array([1 / counts[row.issued_on] for row in training])
    moved = actual != HOLD
    move = sigmoid(future_move @ fit_binary(past_move, moved, sample_weights=weights))
    up = sigmoid(future_direction @ fit_binary(
        past_direction[moved], actual[moved] == BUY, sample_weights=weights[moved],
    ))
    return np.column_stack((move * up, move * (1 - up), 1 - move))


def learn_action_thresholds(previous, band):
    """Pick the widest qualifying tier for each action using earlier settled forecasts."""
    policy = {}
    for index, action in enumerate(ACTIONS):
        candidates = [(row, values[index]) for row, values in previous if int(values.argmax()) == index]
        for threshold in THRESHOLDS:
            matched = [row for row, confidence in candidates if confidence >= threshold]
            dates = Counter(row.issued_on for row in matched)
            if len(matched) < MIN_ACTION_ROWS or len(dates) < MIN_DATES:
                break
            actual = [outcome_label(row.stock_return, band) for row in matched]
            momentum = [outcome_label(row.trailing_return, band) for row in matched]
            weights = [1 / dates[row.issued_on] for row in matched]
            precision = np.average([action == label for label in actual], weights=weights)
            always_buy = np.average([label == "buy" for label in actual], weights=weights)
            momentum_precision = np.average([a == b for a, b in zip(actual, momentum)], weights=weights)
            hurdle = momentum_precision if action == "buy" else max(always_buy, momentum_precision)
            if precision >= RESEARCH_PRECISION_FLOOR and precision >= hurdle + MIN_BASELINE_LIFT:
                policy[action] = {
                    "min_probability": threshold, "past_calls": len(matched), "past_dates": len(dates),
                    "past_precision_pct": round(100 * float(precision), 2),
                    "past_always_buy_pct": round(100 * float(always_buy), 2),
                    "past_momentum_pct": round(100 * float(momentum_precision), 2),
                }
                break
    return policy


def compare(group, band_pct):
    band = band_pct / 100
    actual_returns = [row.stock_return for row, _ in group]
    predictions = {
        "specialists": [ACTIONS[int(values.argmax())] for _, values in group],
        "original_blend": [ACTIONS[int(row.probabilities.argmax())] for row, _ in group],
        "always_buy": ["buy"] * len(group),
        "momentum": [outcome_label(row.trailing_return, band) for row, _ in group],
    }
    return {
        name: action_accuracy([(VIEW_BY_ACTION[action], target) for action, target in zip(actions, actual_returns)], band_pct)
        for name, actions in predictions.items()
    }


def action_probability_diagnostics(forecasts, band):
    # Evaluate an action's probabilities even when another action leads the forecast.
    actual = [outcome_label(row.stock_return, band) for row, _ in forecasts]
    result = {}
    for index, action in enumerate(ACTIONS):
        observed = np.array([label == action for label in actual])
        by_model = {}
        for name, estimate in (
            ("specialists", np.array([values[index] for _, values in forecasts])),
            ("original_blend", np.array([row.probabilities[index] for row, _ in forecasts])),
        ):
            tiers = {}
            for threshold in DIAGNOSTIC_LEVELS:
                mask = estimate >= threshold
                hits = int(observed[mask].sum())
                size = int(mask.sum())
                tiers[str(round(100 * threshold))] = {
                    "cases": size, "correct": hits, "precision_pct": percentage(hits, size),
                    "decision_dates": len({row.issued_on for (row, _), included in zip(forecasts, mask) if included}),
                }
            by_model[name] = {
                "binary_brier_score": float(np.mean((estimate - observed) ** 2)) if estimate.size else None,
                "maximum_probability_pct": float(100 * estimate.max()) if estimate.size else None,
                "thresholds": tiers,
            }
        result[action] = by_model
    return result


def replay_action_specialists(cases, hold_band_pct, *, observe=None):
    band = hold_band_pct / 100
    months = defaultdict(list)
    for case in cases:
        months[case.issued_on.replace(day=1)].append(case)
    dated = sorted(cases, key=lambda row: row.settled_on)
    index = 0
    forecasts, selected, policies = [], [], {}
    for month, sample in sorted(months.items()):
        while index < len(dated) and dated[index].settled_on < month:
            index += 1
        earliest = month - timedelta(days=LOOKBACK_DAYS)
        training = [row for row in dated[:index] if row.issued_on >= earliest]
        previous = [item for item in forecasts if item[0].settled_on < month and item[0].issued_on >= earliest]
        values = specialist_forecasts(training, sample, band)
        if values is None:
            if observe is not None:
                for row in sample:
                    observe(row, None, None, "specialist_warmup")
            continue
        policy = learn_action_thresholds(previous, band)
        policies[month.isoformat()] = {
            "training_calls": len(training), "last_training_settlement": max(row.settled_on for row in training),
            "thresholds": policy,
        }
        for row, probabilities in zip(sample, values):
            forecasts.append((row, probabilities))
            best = int(probabilities.argmax())
            action = ACTIONS[best]
            support = policy.get(action)
            if support is None:
                reason = "insufficient_action_evidence"
            elif probabilities[best] < support["min_probability"]:
                reason = "below_action_threshold"
            else:
                selected.append((row, probabilities))
                reason = "issued_for_research"
            if observe is not None:
                observe(row, probabilities, action if reason == "issued_for_research" else None, reason)

    return {
        "policy": POLICY,
        "with_required_inputs": len(cases),
        "specialist_forecasts": len(forecasts),
        "on_same_forecasts": compare(forecasts, hold_band_pct),
        "action_probability_diagnostics": action_probability_diagnostics(forecasts, band),
        "on_same_selected_calls": compare(selected, hold_band_pct),
        "selected_action_comparisons": {
            action: compare([(row, values) for row, values in selected if int(values.argmax()) == index], hold_band_pct)
            for index, action in enumerate(ACTIONS)
        },
        "selected_dates": len({row.issued_on for row, _ in selected}),
        "no_calls": len(cases) - len(selected),
        "selected_input_coverage_pct": percentage(len(selected), len(cases)),
        "monthly_policies": policies,
    }
