"""Re-estimate stock forecast probabilities from dated, settled past predictions."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

from .signal_outcomes import ACTION_BY_VIEW, action_accuracy, outcome_label, percentage
from .signal_parameter_model import ACTIONS, VIEW_BY_ACTION
from .signal_probabilities import summarize
from .signal_two_stage import fit_binary, sigmoid


POLICY = "settled-move-direction-recalibration-v1"
MODELS = ("transformer", "linear_snapshot")
MIN_ROWS = 96
MIN_DATES = 6
MIN_CLASS_OUTCOMES = 12
LOOKBACK_DAYS = 730
ISSUE_THRESHOLD = 0.60


@dataclass(frozen=True)
class HistoricalForecast:
    symbol: str
    issued_on: date
    settled_on: date
    stock_return: float
    probabilities: dict[str, np.ndarray]


def odds_inputs(rows):
    raw = np.array([[row.probabilities[name] for name in MODELS] for row in rows])
    buy, sell = raw[:, :, 0], raw[:, :, 1]
    move = buy + sell
    up = np.divide(buy, move, out=np.full_like(move, .5), where=move > 0)
    columns = []
    for probabilities in (move, up):
        values = np.clip(probabilities, .01, .99)
        columns.append(np.column_stack((np.ones(len(rows)), np.log(values / (1 - values)))))
    return tuple(columns)


def fit_recalibration(training, band):
    dates = Counter(row.issued_on for row in training)
    if len(training) < MIN_ROWS or len(dates) < MIN_DATES:
        return None
    actual = np.array([ACTIONS.index(outcome_label(row.stock_return, band)) for row in training])
    if min(np.bincount(actual, minlength=len(ACTIONS))) < MIN_CLASS_OUTCOMES:
        return None
    weights = np.array([1 / dates[row.issued_on] for row in training])
    moved = actual != ACTIONS.index("hold")
    up = actual == ACTIONS.index("buy")
    move_inputs, up_inputs = odds_inputs(training)
    return (
        fit_binary(move_inputs, moved, sample_weights=weights),
        fit_binary(up_inputs[moved], up[moved], sample_weights=weights[moved]),
    )


def recalibrated_probabilities(sample, fitted):
    move_inputs, up_inputs = odds_inputs(sample)
    move, up = sigmoid(move_inputs @ fitted[0]), sigmoid(up_inputs @ fitted[1])
    return np.column_stack((move * up, move * (1 - up), 1 - move))


def action_for(probabilities):
    return VIEW_BY_ACTION[ACTIONS[int(probabilities.argmax())]]


def comparison(match, name, hold_band_pct):
    return action_accuracy([(action_for(values[name]), row.stock_return) for row, values in match], hold_band_pct)


def walk_forward_recalibration(calls, hold_band_pct, *, observe=None):
    by_month = defaultdict(list)
    for call in calls:
        by_month[call.issued_on.replace(day=1)].append(call)
    by_settlement = sorted(calls, key=lambda row: row.settled_on)
    index = 0
    matched = []
    selected = []
    fits = {}
    for month, sample in sorted(by_month.items()):
        while index < len(by_settlement) and by_settlement[index].settled_on < month:
            index += 1
        earliest = month - timedelta(days=LOOKBACK_DAYS)
        training = [row for row in by_settlement[:index] if row.issued_on >= earliest]
        fitted = fit_recalibration(training, hold_band_pct / 100)
        if fitted is None:
            continue
        fits[month.isoformat()] = {
            "training_calls": len(training),
            "training_dates": len({row.issued_on for row in training}),
            "latest_settlement": max(row.settled_on for row in training).isoformat(),
        }
        for row, probabilities in zip(sample, recalibrated_probabilities(sample, fitted)):
            values = {**row.probabilities, "recalibrated": probabilities}
            matched.append((row, values))
            issued = bool(probabilities.max() >= ISSUE_THRESHOLD)
            if issued:
                selected.append((row, values))
            if observe is not None:
                observe(row, probabilities, action_for(probabilities) if issued else None)
    return {
        "policy": POLICY,
        "eligible_calls": len(calls),
        "matched_calls": len(matched),
        "coverage_pct": percentage(len(matched), len(calls)),
        "models": {name: summarize(matched, name, len(calls), hold_band_pct) for name in (*MODELS, "recalibrated")},
        "fixed_60_pct_tier": {
            "coverage_pct": percentage(len(selected), len(calls)),
            "issued_date_count": len({row.issued_on for row, _ in selected}),
            "on_same_calls": {name: comparison(selected, name, hold_band_pct) for name in (*MODELS, "recalibrated")},
            "no_call_due_to_low_probability": len(matched) - len(selected),
            "no_call_due_to_insufficient_history": len(calls) - len(matched),
        },
        "monthly_fits": fits,
    }
