"""Learn when a stock forecast should defer to a competing model."""

from collections import Counter
from dataclasses import dataclass

import numpy as np

from .signal_outcomes import outcome_label
from .signal_parameter_model import ACTIONS
from .signal_probability_stack import MEMBERS


POLICY = "settled-stock-disagreement-selector-v1"
MIN_SWITCH_GAIN = .03
MIN_ROWS = 150
MIN_DATES = 8
MIN_DISAGREEMENTS = 70
PAIR_MIN_DATES = 4
PAIR_MIN_ROWS = 24
ACTION_PAIRS = tuple(
    (left, right) for left in range(len(ACTIONS)) for right in range(len(ACTIONS)) if left != right
)
STOCK_FIELDS = (
    "volatility_to_hold_band", "volatility_change", "relative_return_rank_20",
    "market_trend_20", "market_trend_63", "downside_share",
)
FEATURE_NAMES = (
    "intercept", *(f"{ACTIONS[left]}_to_{ACTIONS[right]}" for left, right in ACTION_PAIRS),
    "confidence_gap_times_three", "probability_absolute_difference", *STOCK_FIELDS,
)


def forecast_inputs(rows, incumbent):
    alternate = next(member for member in MEMBERS if member != incumbent)
    baseline = np.array([sources[incumbent] for _, sources in rows])
    challenger = np.array([sources[alternate] for _, sources in rows])
    first, second = baseline.argmax(axis=1), challenger.argmax(axis=1)
    pairs = np.column_stack((first, second))
    action_bits = [(first == a) & (second == b) for a, b in ACTION_PAIRS]
    features = np.array([[case.factors[field] for field in STOCK_FIELDS] for case, _ in rows])
    matrix = np.column_stack((
        np.ones(len(rows)), *action_bits,
        (challenger.max(axis=1) - baseline.max(axis=1)) * 3,
        np.abs(challenger - baseline).sum(axis=1),
        features,
    ))
    return baseline, challenger, pairs, matrix


def date_weights(rows, valid):
    dates = [case.issued_on for (case, _), include in zip(rows, valid) if include]
    counts = Counter(dates)
    return np.array([1 / counts[day] for day in dates])


def normalized_fit(matrix, weights, target, penalty):
    regularizer = np.eye(matrix.shape[1]) * weights.sum() * penalty
    adjusted = matrix.T * weights
    return np.linalg.solve(adjusted @ matrix + regularizer, adjusted @ target)


@dataclass(frozen=True)
class StockSelector:
    incumbent: str
    decisions: np.ndarray
    mix: np.ndarray
    supported_pairs: frozenset

    def predict(self, rows):
        anchor, alternative, pairs, matrix = forecast_inputs(rows, self.incumbent)
        estimated_lift = matrix @ self.decisions
        supported = np.array([tuple(pair) in self.supported_pairs for pair in pairs], dtype=bool)
        switched = supported & (estimated_lift >= MIN_SWITCH_GAIN)
        selected = np.where(switched[:, None], alternative, anchor)
        weight = np.clip(.5 + matrix @ self.mix, 0, 1)[:, None]
        mixed = (1 - weight) * anchor + weight * alternative
        return selected, mixed, switched, estimated_lift


def fit_stock_selector(rows, incumbent, band):
    if len(rows) < MIN_ROWS or len({case.issued_on for case, _ in rows}) < MIN_DATES:
        return None
    anchor, alternative, pairs, matrix = forecast_inputs(rows, incumbent)
    outcomes = np.array([ACTIONS.index(outcome_label(case.stock_return, band)) for case, _ in rows])
    different = pairs[:, 0] != pairs[:, 1]
    realized_lift = (pairs[:, 1] == outcomes).astype(float) - (pairs[:, 0] == outcomes)
    decision_matrix = matrix[different]
    decision_weights = date_weights(rows, different)
    supported_pairs = frozenset(
        (left, right) for left, right in ACTION_PAIRS
        if (mask := np.all(pairs == (left, right), axis=1)).sum() >= PAIR_MIN_ROWS
        and len({case.issued_on for (case, _), include in zip(rows, mask) if include}) >= PAIR_MIN_DATES
    )
    decisions = (
        normalized_fit(decision_matrix, decision_weights, realized_lift[different], .25)
        if different.sum() >= MIN_DISAGREEMENTS else np.zeros(matrix.shape[1])
    )

    # Optimize Brier loss around the equal blend while shrinking coefficients toward zero.
    weights = date_weights(rows, np.ones(len(matrix), dtype=bool))
    disagreement = alternative - anchor
    midpoint_error = np.eye(len(ACTIONS))[outcomes] - (anchor + alternative) / 2
    curvature = np.square(disagreement).sum(axis=1)
    gradient = (disagreement * midpoint_error).sum(axis=1)
    regularizer = np.eye(matrix.shape[1]) * weights.sum() * .02
    mix = np.linalg.solve(
        (matrix.T * (weights * curvature)) @ matrix + regularizer,
        matrix.T @ (weights * gradient),
    )
    return StockSelector(incumbent, decisions, mix, supported_pairs)
