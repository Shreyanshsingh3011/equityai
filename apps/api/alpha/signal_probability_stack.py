"""Calibrate an ensemble from earlier out-of-sample stock forecasts."""

from collections import Counter
from dataclasses import dataclass

import numpy as np

from .signal_factor_model import BUY, HOLD, SELL, logit
from .signal_outcomes import outcome_label
from .signal_parameter_model import ACTIONS
from .signal_two_stage import fit_binary, sigmoid


POLICY = "settled-stock-probability-stack-v1"
MEMBERS = ("return_distribution", "two_stage")
MOVE_FEATURES = ("member_move_disagreement", "volatility_to_hold_band", "volatility_change")
DIRECTION_FEATURES = ("member_direction_disagreement", "relative_return_rank_20", "market_trend_20")
MIN_DATES = 6


def consensus(rows):
    return weighted_mix(rows, .5)


def weighted_mix(rows, weight):
    return np.array([weight * sources[MEMBERS[0]] + (1 - weight) * sources[MEMBERS[1]] for _, sources in rows])


def fit_mix_weight(rows, band):
    """Fit a single convex weight using date-weighted Brier loss and shrinkage."""
    counts = Counter(case.issued_on for case, _ in rows)
    if len(counts) < MIN_DATES or len(rows) < 150:
        return .5
    first = np.stack([values[MEMBERS[0]] for _, values in rows])
    second = np.stack([values[MEMBERS[1]] for _, values in rows])
    actual = np.eye(len(ACTIONS))[[ACTIONS.index(outcome_label(case.stock_return, band)) for case, _ in rows]]
    weights = np.array([1 / counts[case.issued_on] for case, _ in rows])
    difference = first - second
    informative = np.dot(weights, (difference ** 2).sum(axis=1))
    target = np.dot(weights, (difference * (actual - second)).sum(axis=1))
    penalty = .015 * len(counts)
    return float(np.clip((target + .5 * penalty) / (informative + penalty), 0, 1))


def components(probabilities):
    move = probabilities[:, BUY] + probabilities[:, SELL]
    return logit(move), logit(np.divide(probabilities[:, BUY], move, out=np.full_like(move, .5), where=move > 0))


def inputs(rows):
    anchor = components(consensus(rows))
    member = components(np.stack([sources[MEMBERS[0]] for _, sources in rows]))
    peer = components(np.stack([sources[MEMBERS[1]] for _, sources in rows]))
    move, direction = (
        np.column_stack((
            np.ones(len(rows)), np.clip(left - right, -3, 3),
            *([case.factors[name] for case, _ in rows] for name in features[1:]),
        ))
        for left, right, features in zip(member, peer, (MOVE_FEATURES, DIRECTION_FEATURES))
    )
    return move, direction, anchor


@dataclass(frozen=True)
class ProbabilityStack:
    move: np.ndarray
    direction: np.ndarray

    def predict(self, rows):
        move_design, direction_design, (move_offset, up_offset) = inputs(rows)
        move, up = sigmoid(move_design @ self.move + move_offset), sigmoid(direction_design @ self.direction + up_offset)
        probabilities = np.empty((len(rows), len(ACTIONS)))
        probabilities[:, BUY], probabilities[:, SELL], probabilities[:, HOLD] = move * up, move * (1 - up), 1 - move
        return probabilities

    def checkpoint(self):
        return {"policy": POLICY, "members": MEMBERS, "class_order": ACTIONS, "move_features": MOVE_FEATURES,
                "direction_features": DIRECTION_FEATURES, "move_coefficients": self.move.tolist(),
                "direction_coefficients": self.direction.tolist()}


def fit_probability_stack(training, band):
    counts = Counter(case.issued_on for case, _ in training)
    if len(counts) < MIN_DATES or len(training) < 150:
        return None
    labels = np.array([ACTIONS.index(outcome_label(case.stock_return, band)) for case, _ in training])
    if min(np.bincount(labels, minlength=len(ACTIONS))) < 12:
        return None
    moved = labels != HOLD
    weights = np.array([1 / counts[case.issued_on] for case, _ in training])
    move, direction, (move_offset, up_offset) = inputs(training)
    return ProbabilityStack(
        fit_binary(move, moved, .65, sample_weights=weights, offsets=move_offset),
        fit_binary(direction[moved], labels[moved] == BUY, .65, sample_weights=weights[moved], offsets=up_offset[moved]),
    )
