"""Experimental cross-sectional action ranking for a point-in-time NSE price panel."""
from dataclasses import dataclass
from datetime import date

import numpy as np

from .signal_outcomes import HOLD_BAND_PCT
from .signal_parameter_model import ACTIONS

POLICY = 'market-and-stock-actions-v1'
FIRST_TEST = date(2025, 1, 1)
CANDIDATES = ('stock', 'market', 'hybrid')
HORIZONS = {'swing': 20, 'long_term': 63}


@dataclass(frozen=True)
class Section:
    day: date
    columns: np.ndarray
    train_count: int
    market: np.ndarray
    features: np.ndarray


@dataclass(frozen=True)
class Batch:
    day: date
    exit: date
    market: np.ndarray
    features: np.ndarray
    labels: np.ndarray


def snapshot(panel, i, extra=()):
    """Build close-of-day features without reading a later price or testing future liquidity."""
    if i < 126 or i >= len(panel.sessions):
        return None
    logp = panel.log_prices[i-126:i+1]
    cash = panel.turnover[i-62:i+1]
    valid = np.flatnonzero(np.isfinite(logp).all(axis=0) & np.isfinite(cash).all(axis=0)
                           & (cash > 0).all(axis=0))
    if len(valid) < 100:
        return None
    liquid = valid[np.argsort(-np.median(cash[-20:, valid], axis=0), kind='stable')[:300]]
    n = len(liquid)
    other = sorted(set(extra).intersection(valid).difference(liquid))
    ids = np.r_[liquid, np.asarray(other, dtype=int)]
    prices = logp[:, ids]
    turn = np.log(cash[:, ids])
    daily = np.clip(np.diff(prices, axis=0), -.25, .25)
    index = daily[:, :n].mean(axis=1)
    risk = np.maximum(.003, daily.std(axis=0))
    z = index - index.mean()
    beta = np.clip(z @ daily / max(z @ z, 1e-8), -1, 3)
    residual = daily - index[:, None] * beta
    vol = np.maximum(.003, residual.std(axis=0))
    downside = np.minimum(0., daily)
    flow = np.clip(turn - np.median(turn, axis=0), -3, 3)
    pressure = np.sign(daily[-63:]) * flow
    dd = (prices[-1] - prices.max(axis=0)) / (risk * np.sqrt(126))
    features = [np.log(risk), np.log(vol), beta, dd, np.mean(turn[-20:], axis=0),
                downside.std(axis=0)/risk, daily.max(axis=0)/risk, daily.min(axis=0)/risk,
                daily[-1]/risk, daily[-5:].std(axis=0)/risk,
                (residual[-20:] * residual[-21:-1]).mean(axis=0)/vol**2]
    market = [np.log(max(index.std(), .001)), np.std(index[-20:]) / max(.001, index.std()),
              np.mean(dd[:n]), np.mean(risk[:n])]
    for w in (5, 20, 63):
        moves = daily[-w:].sum(axis=0)
        breadth = np.mean(moves[:n] > 0)
        relative = np.clip(residual[-w:].sum(axis=0)/(vol*np.sqrt(w)), -4, 4)
        trend = np.clip(moves/(risk*np.sqrt(w)), -4, 4)
        market.extend([moves[:n].mean(), breadth, moves[:n].std(), np.mean(trend[:n] < -1.)])
        features.extend([trend, relative, np.abs(relative), relative**2, relative * (breadth-.5),
                         pressure[-w:].mean(axis=0), flow[-w:].mean(axis=0), trend * flow[-w:].mean(axis=0),
                         (daily[-w:] > 0).mean(axis=0), daily[-w:].std(axis=0)/risk])
    x = np.column_stack(features)
    center = x[:n].mean(axis=0)
    x = np.clip((x - center) / np.maximum(.01, x[:n].std(axis=0)), -3, 3)
    return Section(panel.sessions[i], ids, n, np.asarray(market), x - x[:n].mean(axis=0))


def targets(panel, i, section, hz):
    end = i + 1 + HORIZONS[hz]
    if end >= len(panel.sessions):
        return None
    ids = section.columns[:section.train_count]
    delta = panel.log_prices[end, ids] - panel.log_prices[i+1, ids]
    valid = np.isfinite(delta)
    if valid.sum() < 80:
        return None
    returns = np.expm1(delta[valid])
    band = HOLD_BAND_PCT[hz]/100
    up, down = returns > band + 1e-12, returns < -band - 1e-12
    mapping = {'buy': up, 'sell': down, 'hold': ~(up | down)}
    y = np.column_stack([mapping[a] for a in ACTIONS]).astype(float)
    return Batch(section.day, panel.sessions[end], section.market,
                 section.features[:section.train_count][valid], y)


def ridge(x, y, weights, penalty):
    w = weights[:, None] / weights.sum()
    gram = x.T @ (x*w)
    return np.linalg.solve(gram + penalty*np.eye(len(gram)), x.T @ (w*y))


def fit(batches, cutoff):
    from sklearn.ensemble import HistGradientBoostingRegressor

    history = [b for b in batches if b.exit < cutoff]
    if len(history) < 80:
        raise ValueError('Insufficient settled dates')
    m = np.stack([b.market for b in history])
    mean = m.mean(axis=0)
    scale = np.maximum(m.std(axis=0), 1e-5)
    z = np.clip((m - mean)/scale, -3, 3)
    rates = np.stack([b.labels.mean(axis=0) for b in history])
    prior = rates.mean(axis=0)
    macro = ridge(z, rates - prior, np.ones(len(z)), 4.)
    x = np.vstack([b.features-b.features.mean(axis=0) for b in history])
    y = np.vstack([b.labels-b.labels.mean(axis=0) for b in history])
    w = np.concatenate([np.full(len(b.labels), 1/len(b.labels)) for b in history])
    linear = ridge(x, y, w, .4)
    trees = []
    for j in range(len(ACTIONS)):
        tree = HistGradientBoostingRegressor(max_iter=28, learning_rate=.08, max_leaf_nodes=7,
                                             min_samples_leaf=250, max_bins=64, l2_regularization=8.,
                                             early_stopping=False, random_state=13)
        trees.append(tree.fit(x, y[:, j], sample_weight=w/w.mean()))

    def predict(section):
        if section.day < cutoff:
            raise ValueError('Fit date exceeds prediction date')
        features = section.features
        nonlinear = np.column_stack([tree.predict(features) for tree in trees])
        nonlinear -= nonlinear[:section.train_count].mean(axis=0)
        stock = .5 * (features @ linear + nonlinear)
        tilt = np.clip(np.clip((section.market-mean)/scale, -3, 3) @ macro, -.12, .12)
        return {'stock': prior+stock, 'market': prior+stock+tilt, 'hybrid': prior+stock+.5*tilt}

    return predict


def variants(outputs, market):
    """Compare learned market timing with a bounded contrarian breadth signal."""
    breadth5, breadth20 = market[5], market[9]
    move = np.clip(.25*(.5-breadth20) + .10*(.5-breadth5), -.14, .14)
    extra = np.array([{'buy': move, 'sell': -move, 'hold': 0.}[a] for a in ACTIONS])
    result = {**outputs, 'reversal': outputs['stock']+extra}
    # Shrink the prevailing cross-sectional mix toward equal classes while
    # retaining stock deviations and any market tilt. No imposed class quotas.
    bias = outputs['stock'].mean(axis=0) - 1/len(ACTIONS)
    for key in ('stock', 'hybrid'):
        for weight in (.5, .75, 1.):
            result[f'{key}_{int(weight*100)}'] = outputs[key] - weight*bias
    # Action residuals have different dispersion, especially around Hold.
    center = outputs['stock'].mean(axis=0)
    z = (outputs['stock']-center)/np.maximum(.01, outputs['stock'].std(axis=0))
    for k in (0, 25, 50):
        result[f'scaled_{k}'] = 1/len(ACTIONS) + bias*k/100 + .05*z
    return result


def decisions(symbols, scores):
    if len(set(symbols)) != len(symbols) or scores.shape != (len(symbols), len(ACTIONS)):
        raise ValueError('Expected distinct symbols and one score per action')
    if not np.isfinite(scores).all():
        raise ValueError('Nonfinite model output')
    values = np.maximum(.001, scores)
    values /= values.sum(axis=1, keepdims=True)
    result = {}
    for name, row in zip(symbols, values, strict=True):
        first, second = np.argsort(-row, kind='stable')[:2]
        margin = float(row[first] - row[second])
        result[name] = {'prediction': ACTIONS[first] if margin > 1e-12 else None,
                        'rank': float(row[first]) + .25*margin, 'scores': dict(zip(ACTIONS, row.tolist()))}
    return result


def issue(predictions, mode, history=(), seen=0, issued=0):
    """Use only available scores and previous counts. No outcomes determine the quota."""
    ranked = sorted((s for s, r in predictions.items() if r['prediction'] is not None),
                    key=lambda s: (-predictions[s]['rank'], s))
    size = len(predictions)
    quota = (size+4)//5
    if mode == 'adaptive':
        due = max(0, (seen + size + 4)//5 - issued)
        count = 0
        if len(history) >= 4:
            threshold = np.quantile(np.concatenate(history[-12:]), .8)
            count = sum(predictions[s]['rank'] > threshold for s in ranked)
        quota = max(due, min((size+1)//2, count))
    elif mode == 'diverse':
        # Promote up to one clear leading forecast in each class. Do not
        # change any prediction to fill a slot or issue a tie.
        leaders = {}
        for s in ranked:
            scores = sorted(predictions[s]['scores'].values(), reverse=True)
            if scores[0] - scores[1] >= .02:
                leaders.setdefault(predictions[s]['prediction'], s)
        top = [s for s in ranked if s in leaders.values()]
        ranked = top + [s for s in ranked if s not in top]
    elif mode == 'strict':
        quota = sum(predictions[s]['rank'] >= .60 for s in ranked)
    elif mode == 'all':
        quota = size
    elif mode != 'fifth':
        raise ValueError('Unknown allocation rule')
    return {s: predictions[s]['prediction'] for s in ranked[:quota]}


FROZEN = {'swing': ('scaled_25', 'diverse'), 'long_term': ('scaled_50', 'diverse')}
UNCONSTRAINED = {'swing': ('stock', 'adaptive'), 'long_term': ('stock', 'fifth')}


def shortlist(legacy, pooled, eligible, *, use_pool=True):
    """Rerank the existing suggestions without changing or creating a direction."""
    if eligible < len(legacy):
        raise ValueError('Invalid eligible count')
    scores = {}
    for symbol, row in legacy.items():
        action = row['suggestion']
        if action is None:
            continue
        if action not in ACTIONS or action != row['prediction']:
            raise ValueError('Expected an unchanged three-way prediction')
        raw = row['scores'][action]
        if not np.isfinite(raw) or not 0 <= raw <= 1:
            raise ValueError('Invalid archived score')
        # Forecast strength on the original scale. Do not interpret the
        # frequency correction for class selection as a probability.
        support = pooled[symbol]['scores'][action] if use_pool and symbol in pooled else raw
        if not np.isfinite(support) or not 0 <= support <= 1:
            raise ValueError('Invalid pooled score')
        scores[symbol] = .75*raw + .25*support
    ranked = sorted(scores, key=lambda s: (-scores[s], s))
    return {s: legacy[s]['suggestion'] for s in ranked[:(eligible+4)//5]}
