"""Small, date-regularized market-regime trees for Buy/Sell/Hold forecasts."""

from math import isfinite

import numpy as np

from .signal_outcomes import ACTION_BY_VIEW, outcome_label


REGIME_MODEL = "regime_tree"
REGIME_POLICY = "date-shrunk-regime-trees-v1"
MIN_TRAIN_ROWS = 90
MIN_TRAIN_DATES = 8
MIN_NODE_ROWS = 24
MIN_NODE_DATES = 4
PRIOR_DATES = 6
ACTIONS = tuple(ACTION_BY_VIEW.values())


def _rows(calls, keys):
    inputs = [call.inputs | call.context for call in calls]
    return np.array([[row.get(key, np.nan) for key in keys] for row in inputs], dtype=float)


def _node_probabilities(labels, dates, mask, parent):
    if mask.sum() < MIN_NODE_ROWS:
        return parent
    days, inverse, counts = np.unique(dates[mask], return_inverse=True, return_counts=True)
    if len(days) < MIN_NODE_DATES:
        return parent
    # A large batch of overlapping stock forecasts still contributes one date.
    rates = np.bincount(labels[mask], weights=1 / counts[inverse], minlength=len(ACTIONS))
    return (rates + PRIOR_DATES * parent) / (len(days) + PRIOR_DATES)


def _partition(train, test, labels, dates, prior):
    forecasts = np.zeros((len(test), len(ACTIONS)))
    tree_count = 0
    for root in range(2):
        root_available = np.isfinite(train[:, root])
        if not root_available.any():
            continue
        # Trend uses the zero-return boundary. Volatility uses its past median.
        root_split = 0 if root == 0 else np.median(train[root_available, root])
        train_sides = train[:, root] > root_split
        test_sides = test[:, root] > root_split
        test_root_available = np.isfinite(test[:, root])
        for child in range(2, train.shape[1]):
            # Missing inputs follow the last supported node, including the forest prior.
            tree = np.tile(prior, (len(test), 1))
            for upper in (False, True):
                branch = root_available & (train_sides == upper)
                destination = test_root_available & (test_sides == upper)
                branch_prior = _node_probabilities(labels, dates, branch, prior)
                tree[destination] = branch_prior

                child_available = branch & np.isfinite(train[:, child])
                if not child_available.any():
                    continue
                split = np.median(train[child_available, child])
                child_sides = train[:, child] > split
                test_child_sides = test[:, child] > split
                test_child_available = destination & np.isfinite(test[:, child])
                for high in (False, True):
                    leaf = child_available & (child_sides == high)
                    applies = test_child_available & (test_child_sides == high)
                    tree[applies] = _node_probabilities(labels, dates, leaf, branch_prior)
            forecasts += tree
            tree_count += 1
    return forecasts / tree_count if tree_count else np.tile(prior, (len(test), 1))


def fit_regime_forecasts(training, sample, band, sessions):
    """Return row-indexed probabilities using outcomes settled before the fit month."""
    if not sample or not 0 < band < 1:
        return {}
    cutoff = min(call.issued_on for call in sample).replace(day=1)
    keys = (
        f"market_return_{sessions}", f"market_volatility_{sessions}",
        f"stock_return_{sessions}", f"stock_relative_return_{sessions}", f"stock_volatility_{sessions}",
        f"stock_log_drawdown_{sessions}", f"stock_beta_{sessions}",
    )
    training = [
        call for call in training if call.settled_on < cutoff and isfinite(call.stock_return)
    ]
    if len(training) < MIN_TRAIN_ROWS:
        return {}
    train = _rows(training, keys)
    train_ready = np.isfinite(train[:, :2]).any(axis=1) & np.isfinite(train[:, 2:]).any(axis=1)
    supported = [call for call, ready in zip(training, train_ready) if ready]
    dates = np.array([call.issued_on.toordinal() for call in supported])
    if len(supported) < MIN_TRAIN_ROWS or len(np.unique(dates)) < MIN_TRAIN_DATES:
        return {}
    labels = np.array([ACTIONS.index(outcome_label(call.stock_return, band)) for call in supported])
    prior = _node_probabilities(labels, dates, np.ones(len(labels), dtype=bool), np.full(len(ACTIONS), 1 / len(ACTIONS)))
    test = _rows(sample, keys)
    test_ready = np.isfinite(test[:, :2]).any(axis=1) & np.isfinite(test[:, 2:]).any(axis=1)
    indices = np.flatnonzero(test_ready)
    forecasts = _partition(train[train_ready], test[test_ready], labels, dates, prior)
    return dict(zip(indices.tolist(), forecasts))
