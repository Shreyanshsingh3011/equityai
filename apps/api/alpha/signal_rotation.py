"""Market direction, sector rotation and error correction for private action ranking."""
from dataclasses import dataclass
from datetime import date

import numpy as np

from .signal_outcomes import HOLD_BAND_PCT, outcome_label
from .signal_parameter_model import ACTIONS
from .signal_selective_actions import HORIZONS

POLICY = 'market-sector-reliability-v1'
FREEZE = date(2025, 1, 1)
SECTORS = {
    'BANKNIFTY': 'Nifty Bank', 'FINNIFTY': 'Nifty Financial Services',
    'NIFTYAUTO': 'Nifty Auto', 'NIFTYFMCG': 'Nifty FMCG', 'NIFTYIT': 'Nifty IT',
    'NIFTYMETAL': 'Nifty Metal', 'NIFTYPHARMA': 'Nifty Pharma', 'NIFTYPSUBANK': 'Nifty PSU Bank',
    'NIFTYREALTY': 'Nifty Realty', 'NIFTYCDTY': 'Nifty Commodities',
}
INDEX_NAMES = {'NIFTY500': 'Nifty 500', 'NIFTY': 'Nifty 50', 'NIFTY100': 'Nifty 100',
               'INDIAVIX': 'India VIX', **SECTORS}
BUY, SELL, HOLD = (ACTIONS.index(a) for a in ('buy', 'sell', 'hold'))


def ridge(x, y, penalty, weights=None):
    x, y = np.asarray(x), np.asarray(y)
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError('Invalid training values')
    w = np.ones(len(y)) if weights is None else np.asarray(weights)
    w = w/w.sum()
    center = w @ x
    scale = np.sqrt(w @ (x-center)**2)
    scale[scale < 1e-7] = 1.
    z = np.clip((x-center)/scale, -3, 3)
    prior = w @ y
    gram = z.T @ (w[:, None]*z)
    beta = np.linalg.solve(gram + penalty*np.eye(len(gram)), (z.T*w) @ (y-prior))
    return lambda a: prior + np.clip((a-center)/scale, -3, 3) @ beta


def context(levels, i):
    """Only through the close on the date of the forecast."""
    if i < 126 or i >= len(levels):
        raise ValueError('Incomplete index history')
    x = levels[i-126:i+1]
    if not np.isfinite(x).all() or (x <= 0).any() or x.shape[1] != len(INDEX_NAMES):
        raise ValueError('Invalid price inputs')
    log = np.log(x)
    daily = np.diff(log, axis=0)
    m = daily[:, 0]
    residual = daily[:, 4:] - m[:, None]
    vix = x[:, 3]
    common = [np.log(vix[-1]), np.log(vix[-1]/vix[-21]), m[-20:].std(),
              m[-20:].std()/max(.001, m.std()), log[-1, 0]-log[:, 0].max()]
    sector = [residual.std(axis=0), residual[-20:].std(axis=0)]
    for n in (5, 20, 63, 126):
        move = log[-1]-log[-1-n]
        excess = move[4:]-move[0]
        common.extend([move[0], move[1]-move[0], move[2]-move[0],
                       np.mean(move[4:] > 0), excess.std()])
        strength = excess/np.maximum(residual.std(axis=0)*np.sqrt(n), .005)
        rank = (np.argsort(np.argsort(excess, kind='stable'), kind='stable')+.5)/len(excess)-.5
        sector.extend([excess, rank, strength, strength*move[0]])
    sector = np.column_stack(sector)
    return np.array(common), sector-sector.mean(axis=0), m, daily[:, 4:]


def exposure(closes, market, sectors):
    """Associate a stock only when both halves support the same residual exposure."""
    if len(closes) != 127 or not np.isfinite(closes).all() or np.min(closes) <= 0:
        return None
    moves = np.diff(np.log(closes))
    centered = market-market.mean()
    variance = max(centered @ centered, 1e-9)
    beta = np.clip(centered @ moves/variance, -1., 3.)
    residual = moves-market*beta
    z = sectors-market[:, None]*(centered @ sectors/variance)
    halves = []
    for piece in (slice(0, 63), slice(63, None)):
        a = residual[piece]-residual[piece].mean()
        b = z[piece]-z[piece].mean(axis=0)
        halves.append(a @ b/np.maximum(np.linalg.norm(a)*np.linalg.norm(b, axis=0), 1e-9))
    both = np.minimum(*halves)
    j = int(both.argmax())
    return float(beta), j if both[j] >= .15 else None, max(0., float(both[j])), moves


def outcome(levels, i, hz):
    end = i+1+HORIZONS[hz]
    returns = levels[end]/levels[i+1]-1
    actual = outcome_label(returns[0], HOLD_BAND_PCT[hz]/100)
    return np.eye(3)[ACTIONS.index(actual)], (returns[4:] > returns[0]).astype(float)


def fit_context(days, levels, hz, cutoff):
    if cutoff > FREEZE:
        raise ValueError('Cannot train on evaluation period')
    dates = [i for i in range(126, len(days)-HORIZONS[hz]-1, 5)
             if days[i+1+HORIZONS[hz]] < cutoff]
    if len(dates) < 100:
        raise ValueError('Insufficient settled index dates')
    market, sectors, targets, relative = [], [], [], []
    for i in dates:
        m, s, _, _ = context(levels, i)
        y, wins = outcome(levels, i, hz)
        market.append(m)
        sectors.append(s)
        targets.append(y)
        relative.append(wins-wins.mean())
    market_fit = ridge(market, targets, 5.)
    sector_fit = ridge(np.vstack(sectors), np.concatenate(relative), 2.)
    prior = np.mean(targets, axis=0)

    def predict(i):
        if days[i] < cutoff:
            raise ValueError('Prediction precedes fit cutoff')
        m, s, common, indices = context(levels, i)
        probs = np.maximum(.01, market_fit(m))
        probs /= probs.sum()
        ranks = sector_fit(s)
        return probs, prior, np.clip(ranks-ranks.mean(), -.20, .20), common, indices

    return predict


@dataclass(frozen=True)
class Evidence:
    symbol: str
    action: str
    sector: str | None
    raw: float
    market: float
    rotation: float
    features: np.ndarray


def evidence(symbol, legacy, closes, context_prediction):
    action = legacy['suggestion']
    if action not in ACTIONS or action != legacy['prediction']:
        raise ValueError('Require an issued suggestion')
    j = ACTIONS.index(action)
    raw = legacy['scores'][action]
    probs, prior, ranks, common, indices = context_prediction
    link = exposure(closes, common, indices)
    if link is None:
        raise ValueError('Missing stock history')
    beta, sector, strength, returns = link
    direction = {BUY: 1., SELL: -1., HOLD: 0.}[j]
    deviation = probs-prior
    adjustment = (.5*direction*(deviation[BUY]-deviation[SELL])*beta
                  if direction else deviation[HOLD])
    rotation = 0. if sector is None else direction*strength*ranks[sector]
    risk = max(.003, returns.std())
    factors = np.r_[np.eye(3)[j], raw, legacy['margin'], beta, risk,
                    returns[-20:].std()/risk, direction*returns[-5:].sum()/risk,
                    direction*returns[-20:].sum()/risk, sector is not None,
                    strength, probs[j], adjustment, rotation]
    return Evidence(symbol, action, None if sector is None else tuple(SECTORS)[sector],
                    raw, float(np.clip(adjustment, -.12, .12)), float(rotation), factors)


def fit_errors(blocks, cutoff=FREEZE):
    """Predict errors on old issued suggestions using only earlier settled outcomes."""
    if cutoff > FREEZE:
        raise ValueError('Invalid error fit cutoff')
    features, labels, weights = [], [], []
    settled = set()
    for day, end, pairs in blocks:
        if day >= end:
            raise ValueError('Invalid settlement')
        if end >= cutoff or not pairs:
            continue
        if day in settled:
            raise ValueError('Overlapping development calendars')
        settled.add(day)
        for info, actual in pairs:
            if actual not in ACTIONS:
                raise ValueError('Missing actual class')
            features.append(info.features)
            labels.append(float(actual == info.action)-info.raw)
            weights.append(1/len(pairs))
    if len(settled) < 20:
        raise ValueError('Need at least 20 settled dates')
    predict = ridge(features, labels, 3., weights)
    return predict, dict(training_dates=len(settled), training_calls=len(labels))


def rank(issued, stock, error_model):
    """Rank prior suggestions. None of the ranking arms can change the underlying action."""
    out = {}
    for info in issued:
        s, a = info.symbol, info.action
        if s in out:
            raise ValueError('Duplicate suggestion')
        support = stock[s]['scores'][a] if s in stock else info.raw
        base = .75*info.raw + .25*support
        market, sector = .35*info.market, .5*info.rotation
        adjust = .5*float(np.clip(error_model(info.features), -.18, .18))
        values = dict(previous=base, raw=info.raw, market=base+market, sector=base+sector,
                      errors=base+adjust, combined=base+market+sector+adjust)
        if not np.isfinite(list(values.values())).all():
            raise ValueError('Invalid rank values')
        out[s] = values
    return out


def choose(scores, quota, variant):
    if not 0 <= quota <= len(scores):
        raise ValueError('Invalid shortlist size')
    return sorted(scores, key=lambda s: (-scores[s][variant], s))[:quota]
