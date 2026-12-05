"""Estimate whether a stock-level consensus call is likely to be correct."""

from collections import Counter
from dataclasses import dataclass

import numpy as np

from .signal_factor_model import logit
from .signal_outcomes import outcome_label
from .signal_parameter_model import ACTIONS
from .signal_probability_stack import MEMBERS, consensus
from .signal_two_stage import fit_binary, sigmoid


POLICY = "settled-call-reliability-v1"
TIERS = (.50, .55, .60, .65, .70, .80, .90)
FEATURES = ("volatility_to_hold_band", "market_trend_20", "market_trend_63", "relative_return_rank_20")


def reliability_design(rows):
    pooled = consensus(rows)
    calls = np.argmax(pooled, axis=1)
    selected = np.arange(len(rows)), calls
    first, second = (np.stack([sources[name] for _, sources in rows]) for name in MEMBERS)
    margins = np.sort(pooled, axis=1)
    action_bits = np.eye(len(ACTIONS))[calls]
    matrix = np.column_stack((
        np.ones(len(rows)), action_bits[:, 1:], first.argmax(axis=1) == second.argmax(axis=1),
        margins[:, -1] - margins[:, -2], np.abs(first[selected] - second[selected]),
        [[case.factors[name] for name in FEATURES] for case, _ in rows],
    ))
    return matrix, calls, pooled[selected]


@dataclass(frozen=True)
class CallReliability:
    weights: np.ndarray

    def predict(self, rows):
        matrix, calls, confidence = reliability_design(rows)
        return calls, sigmoid(matrix @ self.weights + logit(confidence))


def fit_call_reliability(rows, band):
    dates = Counter(case.issued_on for case, _ in rows)
    if len(dates) < 6 or len(rows) < 150:
        return None
    matrix, calls, confidence = reliability_design(rows)
    outcomes = np.array([ACTIONS.index(outcome_label(case.stock_return, band)) for case, _ in rows])
    correct = outcomes == calls
    if min(correct.sum(), len(correct) - correct.sum()) < 12:
        return None
    weights = np.array([1 / dates[case.issued_on] for case, _ in rows])
    return CallReliability(fit_binary(matrix, correct, .50, sample_weights=weights, offsets=logit(confidence)))
