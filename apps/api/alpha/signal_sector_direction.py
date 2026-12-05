"""Estimate conditional direction from market, sector and stock residuals."""

from collections import Counter
from dataclasses import dataclass
from math import isfinite, sqrt

import numpy as np

from .signal_outcomes import outcome_label
from .signal_two_stage import fit_binary, sigmoid


POLICY = "market-sector-residual-direction-v1"
LOOKBACK = 126
MIN_TRAIN_DATES = 8
MIN_SIDE_ROWS = 20
ARMS = ("market", "market_sector", "stock_residual")
MARKET_KEYS = ("market_20", "market_63", "market_vol_change", "market_beta")
SECTOR_KEYS = ("sector_20", "sector_63", "sector_beta")
STOCK_KEYS = ("residual_20", "residual_63", "residual_drawdown", "residual_down_days")
FEATURES = {
    "market": MARKET_KEYS,
    "market_sector": MARKET_KEYS + SECTOR_KEYS,
    "stock_residual": MARKET_KEYS + SECTOR_KEYS + STOCK_KEYS,
}


@dataclass(frozen=True)
class FactorInputs:
    values: dict[str, float]
    sector: str | None
    daily_volatility: float


def _log_moves(closes):
    closes = np.asarray(closes, dtype=float)
    if len(closes) != LOOKBACK + 1:
        return None
    if not np.isfinite(closes).all() or np.any(closes <= 0):
        return None
    return np.diff(np.log(closes))


def _beta(target, factor):
    centered = factor - factor.mean()
    variance = np.dot(centered, centered)
    return float(np.dot(centered, target - target.mean()) / variance) if variance > 1e-12 else 0.0


def _correlation(target, factor):
    a, b = target - target.mean(), factor - factor.mean()
    scale = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / scale) if scale > 1e-12 else 0.0


def _standard_move(series, window):
    recent = series[-window:]
    deviation = max(.001, recent.std(ddof=1))
    return float(np.clip(recent.sum() / (deviation * sqrt(window)), -5, 5))


def factor_inputs(stock_closes, market_closes, sector_closes):
    """Resolve exposure using only the complete trailing price windows supplied."""
    returns, market = _log_moves(stock_closes), _log_moves(market_closes)
    if returns is None or market is None or market.var() < 1e-12:
        return None
    beta_market = _beta(returns, market)
    unexplained = returns - beta_market * market
    values = {
        "market_20": _standard_move(market, 20),
        "market_63": _standard_move(market, 63),
        "market_vol_change": float(np.log((market[-20:].std() + .001) / (market[-63:].std() + .001))),
        "market_beta": float(np.clip(beta_market, -3, 3)),
    }
    strongest, sector, sector_returns = 0.0, None, None
    half = LOOKBACK // 2
    for name, closes in sorted(sector_closes.items()):
        moves = _log_moves(closes)
        if moves is None:
            continue
        residual = moves - _beta(moves, market) * market
        agreement = min(_correlation(unexplained[:half], residual[:half]),
                        _correlation(unexplained[half:], residual[half:]))
        if agreement > strongest:
            strongest, sector, sector_returns = agreement, name, residual
    if sector_returns is None:
        return FactorInputs(values, None, float(returns[-20:].std(ddof=1)))

    beta_sector = _beta(unexplained, sector_returns)
    systematic = beta_market * market + beta_sector * sector_returns
    residual = returns - systematic
    recent_position = np.r_[0.0, np.cumsum(residual[-20:])]
    values.update({
        "sector_20": _standard_move(sector_returns, 20),
        "sector_63": _standard_move(sector_returns, 63),
        "sector_beta": float(np.clip(beta_sector, -3, 3)),
        "residual_20": _standard_move(residual, 20),
        "residual_63": _standard_move(residual, 63),
        "residual_drawdown": float((recent_position[-1] - recent_position.max()) / .05),
        "residual_down_days": float(np.mean(residual[-20:] < 0)),
    })
    variance = systematic[-20:].var(ddof=1) + residual[-63:].var(ddof=1)
    return FactorInputs(values, sector, sqrt(variance))


@dataclass(frozen=True)
class DirectionFit:
    keys: tuple[str, ...]
    center: np.ndarray
    scale: np.ndarray
    coefficients: np.ndarray

    def predict(self, values):
        raw = np.array([values[key] for key in self.keys])
        matrix = np.r_[1.0, np.clip((raw - self.center) / self.scale, -4, 4)]
        return float(sigmoid(matrix @ self.coefficients))


def fit_direction(cases, cutoff, band, arm, *, equal_side_weight=False):
    keys = FEATURES[arm]
    rows = []
    for call, evidence in cases:
        if not call.issued_on < call.settled_on < cutoff or not isfinite(call.stock_return):
            continue
        label = outcome_label(call.stock_return, band)
        if label != "hold" and all(key in evidence.values for key in keys):
            rows.append((call.issued_on, label == "buy", [evidence.values[key] for key in keys]))
    dates = Counter(day for day, _, _ in rows)
    target = np.array([label for _, label, _ in rows], dtype=bool)
    if len(dates) < MIN_TRAIN_DATES or min(int(target.sum()), len(target) - int(target.sum())) < MIN_SIDE_ROWS:
        return None
    raw = np.array([values for _, _, values in rows])
    weights = np.array([1 / dates[day] for day, _, _ in rows])
    if equal_side_weight:
        mass = np.bincount(target, weights=weights, minlength=2)
        weights = weights * (weights.sum() / (2 * mass[target.astype(int)]))
    center = np.average(raw, axis=0, weights=weights)
    scale = np.maximum(.05, np.sqrt(np.average((raw - center) ** 2, axis=0, weights=weights)))
    matrix = np.column_stack((np.ones(len(raw)), np.clip((raw - center) / scale, -4, 4)))
    return DirectionFit(keys, center, scale, fit_binary(matrix, target, .20, sample_weights=weights))
