"""Fit on staggered stock windows while controlling the weight of overlapping periods."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from math import log1p

import numpy as np

from .signal_outcomes import outcome_label
from .signal_parameter_model import ACTIONS, ridge
from .signal_two_stage import fit_two_stage, sigmoid


POLICY = "staggered-market-and-stock-v1"
BUY, SELL, HOLD = (ACTIONS.index(action) for action in ("buy", "sell", "hold"))


@dataclass(frozen=True)
class WindowBatch:
    day: date
    settled_on: date
    block: int
    symbols: tuple
    returns: np.ndarray
    risk: np.ndarray
    stock: np.ndarray
    market: np.ndarray
    market_return: float
    market_risk: float
    market_trend: float
    activity: np.ndarray | None = None


def date_weights(batches):
    counts = Counter(batch.block for batch in batches)
    return np.array([1 / counts[batch.block] for batch in batches])


def design(batches, use_activity=False):
    # Broad market values repeat across stocks. Weighting is applied by date and holding block.
    groups = []
    for batch in batches:
        columns = [batch.stock, np.tile(batch.market[1:], (len(batch.symbols), 1))]
        if use_activity:
            if batch.activity is None:
                raise ValueError("Trading-activity fit requires a column for data availability")
            columns.append(batch.activity)
        groups.append(np.column_stack(columns))
    return np.concatenate(groups)


def two_stage_fit(batches, band, *, use_activity=False):
    matrix = design(batches, use_activity)
    labels = np.array([
        ACTIONS.index(outcome_label(value, band)) for batch in batches for value in batch.returns
    ])
    if min(np.bincount(labels, minlength=len(ACTIONS))) < 12:
        return None
    weights = np.repeat(date_weights(batches) / [len(batch.symbols) for batch in batches],
                        [len(batch.symbols) for batch in batches])
    return fit_two_stage(matrix, labels != HOLD, labels == BUY, regularization=.20, sample_weights=weights)


def two_stage_predict(model, batch, *, use_activity=False):
    move, up = sigmoid(design([batch], use_activity) @ model).T
    values = np.empty((len(move), len(ACTIONS)))
    values[:, BUY], values[:, SELL], values[:, HOLD] = move * up, move * (1 - up), 1 - move
    return values


@dataclass(frozen=True)
class MarketStockFit:
    market: np.ndarray
    stock: np.ndarray

    def location(self, batch):
        predicted_market = (batch.market @ self.market) * batch.market_risk
        return predicted_market + (batch.stock @ self.stock) * batch.risk


def market_stock_fit(batches):
    date_mass = date_weights(batches)
    market_target = np.array([batch.market_return / batch.market_risk for batch in batches])
    market = ridge(np.stack([batch.market for batch in batches]), date_mass * len(batches) / date_mass.sum(),
                   np.clip(market_target, -3, 3), .35)
    stock_target = np.concatenate([(np.log1p(batch.returns) - batch.market_return) / batch.risk for batch in batches])
    counts = np.array([len(batch.symbols) for batch in batches])
    mass = np.repeat(date_mass / counts, counts) * counts.sum() / date_mass.sum()
    stock = ridge(np.concatenate([batch.stock for batch in batches]), mass,
                  np.clip(stock_target, -3, 3), .20)
    return MarketStockFit(market, stock)


def calibrated_probabilities(errors, predicted, risk, band):
    """Estimate both tails from earlier standardized out-of-sample errors."""
    lower = np.searchsorted(errors, (log1p(-band) - predicted) / risk, side="left")
    upper = np.searchsorted(errors, (log1p(band) - predicted) / risk, side="right")
    values = np.empty((len(predicted), len(ACTIONS)))
    values[:, BUY] = len(errors) - upper + 1
    values[:, SELL] = lower + 1
    values[:, HOLD] = upper - lower + 1
    return values / (len(errors) + len(ACTIONS))
