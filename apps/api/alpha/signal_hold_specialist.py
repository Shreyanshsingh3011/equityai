"""Forecast the mass inside the original Hold band using a volatility prior."""

from collections import Counter
from dataclasses import dataclass
from math import erf, isfinite, log, log1p, sqrt

import numpy as np

from .signal_outcomes import ACTION_BY_VIEW, outcome_label
from .signal_two_stage import fit_binary, sigmoid


POLICY = "volatility-prior-hold-v1"
ACTIONS = tuple(ACTION_BY_VIEW.values())
HOLD = ACTIONS.index("hold")
BUY = ACTIONS.index("buy")
SELL = ACTIONS.index("sell")
MIN_TRAIN_DATES = 8
MIN_CLASS_ROWS = 20


def hold_inputs(values, band, sessions):
    """Return a zero-drift Normal prior and a small set of pre-issue corrections."""
    volatility, slow, trend, market = (
        values.get(key) for key in (
            "stock_volatility_20", "stock_volatility_63",
            f"stock_return_{sessions}", f"market_return_{sessions}",
        )
    )
    if any(value is None or not isfinite(value) for value in (volatility, slow, trend, market)):
        return None
    if volatility < 0 or slow < 0:
        return None
    sigma = max(.005, volatility * sqrt(sessions))
    scale = sqrt(2) * sigma
    mass = (erf(log1p(band) / scale) - erf(log1p(-band) / scale)) / 2
    prior = float(np.clip(mass, .01, .99))
    offset = log(prior / (1 - prior))
    features = np.array([
        1.0,
        np.clip(log(sigma / band), -4, 4),
        np.clip(log((volatility + .001) / (slow + .001)), -3, 3),
        np.clip(log1p(abs(trend) / band), 0, 4),
        np.clip(log1p(abs(market) / band), 0, 4),
    ])
    return features, offset


@dataclass(frozen=True)
class HoldFit:
    band: float
    sessions: int
    coefficients: np.ndarray

    def predict(self, inputs):
        result = hold_inputs(inputs, self.band, self.sessions)
        if result is None:
            return None
        features, offset = result
        return float(sigmoid(features @ self.coefficients + offset))


def fit_hold(calls, cutoff, band, sessions):
    if not 0 < band < 1 or sessions < 1:
        raise ValueError("Expected a fractional Hold band and a positive horizon")
    observed = []
    for call in calls:
        if not call.issued_on < call.settled_on < cutoff or not isfinite(call.stock_return):
            continue
        inputs = hold_inputs(call.inputs | call.context, band, sessions)
        if inputs is not None:
            observed.append((call, *inputs))
    counts = Counter(call.issued_on for call, _, _ in observed)
    target = np.array([outcome_label(call.stock_return, band) == "hold" for call, _, _ in observed])
    if len(counts) < MIN_TRAIN_DATES or min(target.sum(), len(target) - target.sum()) < MIN_CLASS_ROWS:
        return None
    matrix = np.stack([features for _, features, _ in observed])
    offsets = np.array([offset for _, _, offset in observed])
    weights = np.array([1 / counts[call.issued_on] for call, _, _ in observed])
    return HoldFit(band, sessions, fit_binary(matrix, target, sample_weights=weights, offsets=offsets))


def replace_hold(original, hold_probability):
    """Keep the original odds of Buy versus Sell conditional on a move."""
    result = np.asarray(original, dtype=float).copy()
    direction_mass = result[BUY] + result[SELL]
    up = result[BUY] / direction_mass if direction_mass > 0 else .5
    result[BUY] = (1 - hold_probability) * up
    result[SELL] = (1 - hold_probability) * (1 - up)
    result[HOLD] = hold_probability
    return result
