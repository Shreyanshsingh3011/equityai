"""Separate market conditions from stock-level deviations for each of the three outcomes."""

from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256

import numpy as np

from scripts.replay_positioning import ACTIONS, HOLD_BAND_PCT, HORIZONS, label_matrix

HISTORY = timedelta(days=6 * 365)
STRIDE = 10
MIN_DATES = 40
MIN_NAMES = 100


def reserved(symbol):
    return int(sha256(symbol.encode('utf-8')).hexdigest(), 16) % 5 == 0


def quarter(day):
    return day.replace(month=1 + 3 * ((day.month - 1) // 3), day=1)


@dataclass(frozen=True)
class Section:
    columns: np.ndarray
    train: np.ndarray
    check: np.ndarray
    market: np.ndarray
    x: np.ndarray


@dataclass(frozen=True)
class Batch:
    issued: date
    exit: date
    market: np.ndarray
    x: np.ndarray
    y: np.ndarray


def tape_inputs(panel, files):
    """Use daily price location, open-to-close return and trade count. No inferred order identities."""
    import duckdb

    out = np.full((*panel.log_prices.shape, 3), np.nan, dtype=np.float32)
    symbols = np.asarray(panel.symbols)
    dates = np.array(panel.sessions, dtype='datetime64[D]')
    with duckdb.connect(config={'threads': 3}) as con:
        for path in files:
            con.read_parquet(str(path)).create_view('tape', replace=True)
            rows = con.execute("""
                SELECT date, symbol, min(trades) AS n, min(ln(close / open)) AS intraday,
                    min(CASE WHEN high = low THEN 0 ELSE (2*close-high-low)/(high-low) END) AS pressure
                FROM tape WHERE series='EQ' AND regexp_full_match(isin, 'INE[A-Z0-9]{9}')
                    AND adj_close>0 AND turnover>0 AND trades>0 AND low>0
                    AND close BETWEEN low AND high AND open BETWEEN low AND high
                GROUP BY date, symbol HAVING count(*)=1
            """).fetchnumpy()
            i = np.searchsorted(dates, rows['date'].astype('datetime64[D]'))
            j = np.searchsorted(symbols, rows['symbol'])
            use = (i < len(dates)) & (j < len(symbols))
            use[use] &= ((symbols[j[use]] == rows['symbol'][use]) &
                         (dates[i[use]] == rows['date'][use].astype('datetime64[D]')))
            out[i[use], j[use]] = np.column_stack([rows[k][use] for k in ('n', 'intraday', 'pressure')])
    return out


def section(panel, tape, held, i, requested=()):
    """Compute from the 127 closes ending one session before issue."""
    if i < 127:
        return None
    prices = panel.log_prices[i-127:i]
    turnover = panel.turnover[i-63:i]
    valid = np.isfinite(prices).all(axis=0) & np.isfinite(turnover).all(axis=0) & (turnover > 0).all(axis=0)
    cols = np.flatnonzero(valid)
    value = np.median(turnover[-20:, cols], axis=0)
    liquid = cols[np.argsort(-value, kind='stable')]
    train = liquid[~held[liquid]][:300]
    check = liquid[held[liquid]][:75]
    if len(train) < MIN_NAMES:
        return None
    extra = sorted(set(requested).intersection(cols).difference(train, check))
    columns = np.r_[train, check, np.asarray(extra, dtype=int)]
    ref = slice(0, len(train))
    levels = prices[:, columns]
    daily = np.clip(np.diff(levels, axis=0), -.25, .25)
    market = daily[:, ref].mean(axis=1)
    centered = market - market.mean()
    beta = (centered @ daily) / max(centered @ centered, 1e-8)
    residual = daily - market[:, None] * beta
    vol = np.maximum(.001, residual.std(axis=0))
    risk = np.maximum(.001, daily.std(axis=0))
    breadth = [np.mean(daily[-n:, ref].sum(axis=0) > 0) for n in (5, 20, 63)]
    regime = np.array([*breadth, market[-20:].sum(), market[-63:].sum(), market[-20:].std(),
                       market[-20:].std() / max(.001, market.std()), daily[-20:, ref].sum(axis=0).std(),
                       np.minimum(market[-63:], 0).std()])
    # Find peers from older market-neutral returns. Measure spillover only in later sessions.
    z = residual[:-20] - residual[:-20].mean(axis=0)
    z /= np.maximum(np.linalg.norm(z, axis=0), 1e-8)
    corr = z.T @ z[:, ref]
    np.fill_diagonal(corr, -np.inf)
    peers = np.argpartition(-corr, kth=7, axis=1)[:, :8]
    strength = np.take_along_axis(corr, peers, axis=1).mean(axis=1)
    features = [beta, risk, vol, daily[-20:].std(axis=0) / risk,
                np.minimum(daily[-63:], 0).std(axis=0) / risk,
                (levels[-1] - levels.max(axis=0)) / risk, strength]
    for n in (5, 20, 63):
        move = residual[-n:].sum(axis=0) / vol
        group = move[peers].mean(axis=1)
        features.extend([move, group, group - move])
    cash = turnover[:, columns]
    trades, session, pressure = tape[i-63:i, columns].transpose(2, 0, 1).astype(float)
    valid_tape = np.isfinite(trades) & (trades > 0) & np.isfinite(pressure) & np.isfinite(session)
    size = np.log(cash / np.where(valid_tape, trades, 1.))
    size = np.where(valid_tape, size, 0.)
    baseline = size[:-5].sum(axis=0) / np.maximum(valid_tape[:-5].sum(axis=0), 1)
    large = np.where(valid_tape[-5:], size[-5:] - baseline, 0.)
    close = np.where(valid_tape[-5:], pressure[-5:], 0.)
    session = np.where(valid_tape, session, 0.)
    for n in (5, 20):
        features.extend([session[-n:].sum(axis=0) / risk, (daily[-n:] - session[-n:]).sum(axis=0) / risk])
    features.extend([np.log(np.median(cash[-20:], axis=0)), np.log(cash[-5:].mean(axis=0) / cash.mean(axis=0)),
                     large.mean(axis=0), close.mean(axis=0), (large * close).mean(axis=0), valid_tape.mean(axis=0)])
    # Standardize only against the non-reserved liquid group.
    x = np.column_stack(features)
    x = np.clip((x - x[ref].mean(axis=0)) / np.maximum(.0001, x[ref].std(axis=0)), -4, 4)
    return Section(columns, np.arange(len(train)), np.arange(len(train), len(train) + len(check)), regime, x)


def training_batch(panel, i, snap, hz):
    length = HORIZONS[hz]
    if i + length + 1 >= len(panel.sessions):
        return None
    known, y = label_matrix(panel, i, snap.columns[snap.train], length, HOLD_BAND_PCT[hz] / 100)
    if len(y) < MIN_NAMES:
        return None
    return Batch(panel.sessions[i], panel.sessions[i + length + 1], snap.market, snap.x[snap.train][known], y)


def fit(batches, cutoff):
    rows = [b for b in batches if cutoff - HISTORY <= b.issued and b.exit < cutoff]
    info = dict(dates=len(rows), observations=sum(len(r.x) for r in rows),
                latest_exit=max((r.exit.isoformat() for r in rows), default=None))
    if len(rows) < MIN_DATES:
        return None, info
    from sklearn.ensemble import HistGradientBoostingRegressor

    markets = np.stack([r.market for r in rows])
    center, scale = markets.mean(axis=0), np.maximum(.0001, markets.std(axis=0))
    z = np.clip((markets - center) / scale, -3, 3)
    shares = np.stack([r.y.mean(axis=0) for r in rows])
    prior = shares.mean(axis=0)
    weights = np.linalg.solve(z.T @ z + 2 * len(z) * np.eye(z.shape[1]), z.T @ (shares - prior))
    x = np.vstack([r.x for r in rows])
    y = np.vstack([r.y - share for r, share in zip(rows, shares)])
    date_weight = np.concatenate([np.full(len(r.x), len(x) / (len(rows) * len(r.x))) for r in rows])
    specialists = []
    for j in range(len(ACTIONS)):
        reg = HistGradientBoostingRegressor(max_iter=32, max_leaf_nodes=7, max_bins=63, min_samples_leaf=150,
                                            learning_rate=.08, l2_regularization=20., early_stopping=False,
                                            random_state=17)
        specialists.append(reg.fit(x, y[:, j], sample_weight=date_weight))
    return (center, scale, prior, weights, specialists), info


def normalize(scores):
    x = np.clip(scores, .01, 1.)
    return x / x.sum(axis=-1, keepdims=True)


def predict(snap, model):
    center, scale, prior, weights, specialists = model
    adjustment = np.clip((snap.market - center) / scale, -3, 3) @ weights
    offsets = np.column_stack([m.predict(snap.x) for m in specialists])
    offsets -= offsets.mean(axis=1, keepdims=True)
    specialist = normalize(prior + adjustment + offsets)
    ratios = specialist / np.maximum(.01, prior)
    relative = ratios / ratios.sum(axis=1, keepdims=True)
    return normalize(prior + offsets), specialist, relative
