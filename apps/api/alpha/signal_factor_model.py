"""Learn separate stock-level adjustments to the market's base probabilities."""

from collections import Counter
from dataclasses import dataclass
from datetime import date

import numpy as np

from .signal_outcomes import outcome_label
from .signal_parameter_model import ACTIONS
from .signal_two_stage import fit_binary, sigmoid


POLICY = "market-prior-stock-factors-v1"
BUY, SELL, HOLD = (ACTIONS.index(action) for action in ("buy", "sell", "hold"))
MOVE_FACTORS = ("volatility_to_hold_band", "risk_rank", "volatility_change", "drawdown_63", "downside_share")
DIRECTION_FACTORS = (
    "relative_return_rank_5", "relative_return_rank_20", "relative_return_rank_63", "relative_return_rank_126",
    "range_position_20", "drawdown_63", "relative_return_rank_20_x_market_trend",
)
REGIME_FACTORS = ("market_trend_20", "market_trend_63", "market_risk_change", "market_participation")
CONFIGURATIONS = {
    "volatility_only": (MOVE_FACTORS[:1], (), False, .15),
    "stock_factors": (MOVE_FACTORS, DIRECTION_FACTORS, False, .20),
    "pooled_stock_factors": (MOVE_FACTORS, DIRECTION_FACTORS, True, .20),
    "pooled_stock_and_market": (MOVE_FACTORS + REGIME_FACTORS, DIRECTION_FACTORS + REGIME_FACTORS, True, .35),
}


@dataclass(frozen=True)
class FactorCase:
    symbol: str
    issued_on: date
    settled_on: date
    stock_return: float
    factors: dict[str, float]
    prior: np.ndarray


def logit(values):
    values = np.clip(values, .01, .99)
    return np.log(values / (1 - values))


def prior_offsets(cases):
    priors = np.stack([case.prior for case in cases])
    move = priors[:, BUY] + priors[:, SELL]
    up = np.divide(priors[:, BUY], move, out=np.full(len(cases), .5), where=move > 0)
    return logit(move), logit(up)


def design(cases, names):
    return np.array([[1.0, *(case.factors[name] for name in names)] for case in cases])


@dataclass(frozen=True)
class FactorModel:
    move_names: tuple
    direction_names: tuple
    move: np.ndarray
    direction: np.ndarray

    def predict(self, cases):
        move_offset, direction_offset = prior_offsets(cases)
        move = sigmoid(design(cases, self.move_names) @ self.move + move_offset)
        up = sigmoid(design(cases, self.direction_names) @ self.direction + direction_offset)
        probabilities = np.empty((len(cases), len(ACTIONS)))
        probabilities[:, BUY] = move * up
        probabilities[:, SELL] = move * (1 - up)
        probabilities[:, HOLD] = 1 - move
        return probabilities

    def checkpoint(self):
        return {
            "policy": POLICY, "class_order": ACTIONS,
            "move_features": self.move_names, "direction_features": self.direction_names,
            "move_coefficients": self.move.tolist(), "direction_coefficients": self.direction.tolist(),
        }


def fit_factor_model(training, configuration, band):
    move_names, direction_names, _, penalty = CONFIGURATIONS[configuration]
    dates = Counter(case.issued_on for case in training)
    if len(dates) < 8 or len(training) < 150:
        return None
    labels = np.array([ACTIONS.index(outcome_label(case.stock_return, band)) for case in training])
    if min(np.bincount(labels, minlength=len(ACTIONS))) < 12:
        return None
    moved = labels != HOLD
    # The number of companies traded on a date must not determine the fit weight.
    mass = np.array([1 / dates[case.issued_on] for case in training])
    move_offset, up_offset = prior_offsets(training)
    move = fit_binary(design(training, move_names), moved, penalty, sample_weights=mass, offsets=move_offset)
    direction = fit_binary(
        design(training, direction_names)[moved], labels[moved] == BUY, penalty,
        sample_weights=mass[moved], offsets=up_offset[moved],
    )
    return FactorModel(move_names, direction_names, move, direction)
