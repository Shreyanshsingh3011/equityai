"""Train a market direction prior on index history independent of stock labels."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from math import log, sqrt

import numpy as np

from .signal_hold_specialist import BUY, HOLD, SELL
from .signal_two_stage import fit_binary, sigmoid


POLICY = "index-history-direction-transfer-v1"
LOOKBACK = 126
STEP = 5
RECENT_DAYS = 1826
MIN_BLOCKS = 8
MIN_SIDE_BLOCKS = 3


@dataclass(frozen=True)
class MarketWindow:
    issued_on: date
    settled_on: date
    block: int
    features: np.ndarray
    observed_return: float


def market_features(closes):
    if len(closes) != LOOKBACK + 1 or not np.isfinite(closes).all() or np.any(closes <= 0):
        return None
    log_closes = np.log(closes)
    changes = np.diff(log_closes)
    long_vol = max(.001, changes[-63:].std(ddof=1))
    moves = [(log_closes[-1] - log_closes[-1 - n]) / (long_vol * sqrt(n)) for n in (5, 20, 63, 126)]
    relative_vol = np.log((changes[-20:].std(ddof=1) + .001) / (long_vol + .001))
    drawdown = (log_closes[-1] - log_closes.max()) / (long_vol * sqrt(LOOKBACK))
    return np.r_[1.0, np.clip([*moves, relative_vol, drawdown], -4, 4)]


def market_history(prices, horizon):
    days = sorted(prices)
    closes = np.array([prices[day] for day in days], dtype=float)
    features = {}
    outcomes = {}
    windows = []
    for i in range(LOOKBACK, len(closes)):
        day = days[i]
        features[day] = market_features(closes[i - LOOKBACK:i + 1])
        exit_index = i + 1 + horizon
        if exit_index < len(days):
            observed = closes[exit_index] / closes[i + 1] - 1
            outcomes[day] = days[exit_index], observed
            if (i - LOOKBACK) % STEP == 0:
                windows.append(MarketWindow(
                    day, days[exit_index], (i - LOOKBACK) // (horizon + 1), features[day], observed,
                ))
    return features, outcomes, windows


@dataclass(frozen=True)
class MarketFit:
    coefficients: np.ndarray
    prior: float
    blocks: int
    count: int
    first_issue: date
    last_outcome: date

    def chance_up(self, features):
        return float(sigmoid(features @ self.coefficients))

    def evidence_shift(self, probability):
        # Center the index model on its own unconditional up rate.
        return _log_odds(probability) - _log_odds(self.prior)


def fit_market(windows, cutoff, band, *, recent=False):
    start = cutoff - timedelta(days=RECENT_DAYS) if recent else date.min
    training = [
        window for window in windows
        if start <= window.issued_on < window.settled_on < cutoff and abs(window.observed_return) > band
    ]
    mass = Counter(window.block for window in training)
    up_blocks = {window.block for window in training if window.observed_return > 0}
    down_blocks = {window.block for window in training if window.observed_return < 0}
    if len(mass) < MIN_BLOCKS or min(len(up_blocks), len(down_blocks)) < MIN_SIDE_BLOCKS:
        return None
    weights = np.array([1 / mass[window.block] for window in training])
    targets = np.array([window.observed_return > 0 for window in training], dtype=float)
    matrix = np.stack([window.features for window in training])
    coefficients = fit_binary(matrix, targets, .35, sample_weights=weights)
    return MarketFit(
        coefficients, float(np.average(targets, weights=weights)), len(mass), len(training),
        min(window.issued_on for window in training), max(window.settled_on for window in training),
    )


def _log_odds(probability):
    probability = float(np.clip(probability, .001, .999))
    return log(probability / (1 - probability))


def transfer_direction(stock, shift, exposure):
    """Tilt only the odds among moving outcomes, with a capped index contribution."""
    result = stock.copy()
    move = 1 - result[HOLD]
    if move <= 0 or exposure <= 0 or shift == 0:
        return result
    adjustment = np.clip(shift * exposure, -.75, .75)
    up = float(sigmoid(_log_odds(result[BUY] / move) + adjustment))
    result[BUY], result[SELL] = move * up, move * (1 - up)
    return result


def market_exposure(stock_closes, market_closes):
    """Estimate positive index exposure from aligned 63-session daily returns."""
    stock, market = np.diff(np.log(stock_closes)), np.diff(np.log(market_closes))
    available = np.isfinite(stock) & np.isfinite(market)
    if available.sum() < 45:
        return None
    centered_market = market[available] - market[available].mean()
    centered_stock = stock[available] - stock[available].mean()
    variance = centered_market @ centered_market
    if variance <= 1e-12:
        return None
    beta = (centered_market @ centered_stock) / variance
    return float(np.clip(beta * .8, 0, 1.5))
