"""Evaluate stock forecasts trained on a broader, liquidity-ranked NSE cohort."""

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label
from alpha.signal_parameter_model import ACTIONS
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_market_accuracy import HORIZONS
from scripts.replay_regime_analogues import paired_lift
from scripts.replay_stock_selector import INCUMBENTS, fit_for_month, score
from scripts.train_stock_factors import FINAL_FROM, baseline_cases, build_cases, months_of, read_panel


TRAIN_EVERY = 10
HISTORY = timedelta(days=1461)
HALF_LIFE_DAYS = 730
MAX_TRAIN_NAMES = 350
RESEARCH_MODELS = ('pooled_price', 'pooled_liquidity', 'liquidity_blend', 'cohort_blend', 'cohort_direction',
                   'relative_pool', 'relative_direction')
CONTROLS = ('selector', 'always_buy', 'momentum')
PRICE_FEATURES = (
    'return_5', 'return_20', 'return_63', 'momentum_skip_month', 'relative_return_20', 'relative_return_63',
    'realized_risk', 'risk_change', 'drawdown_63', 'market_correlation_63', 'market_return_20',
    'market_return_63', 'market_breadth_20', 'market_risk_20',
)
LIQUIDITY_FEATURES = ('median_turnover_20', 'relative_turnover_20', 'turnover_change', 'log_amihud_20',
                      'liquidity_x_short_momentum')


@dataclass(frozen=True)
class Panel:
    sessions: tuple[date, ...]
    symbols: tuple[str, ...]
    log_prices: np.ndarray
    turnover: np.ndarray
    market: np.ndarray


@dataclass(frozen=True)
class Snapshot:
    index: int
    columns: np.ndarray
    features: np.ndarray
    turnover: np.ndarray


def load_panel(files):
    import duckdb

    with duckdb.connect(config={'threads': 3}) as con:
        con.read_parquet([str(file) for file in files], union_by_name=True).create_view('quotes')
        rows = con.execute('''
            SELECT date, symbol, min(adj_close) AS adjusted_close, min(turnover) AS value_traded
            FROM quotes
            WHERE series = 'EQ' AND regexp_full_match(isin, 'INE[A-Z0-9]{9}')
                AND adj_close > 0 AND isfinite(adj_close) AND turnover > 0 AND isfinite(turnover)
            GROUP BY date, symbol
            HAVING count(DISTINCT isin) = 1 AND min(adj_close) = max(adj_close) AND min(turnover) = max(turnover)
        ''').fetchnumpy()
    day, i = np.unique(rows['date'], return_inverse=True)
    symbol, j = np.unique(rows['symbol'], return_inverse=True)
    log_prices = np.full((len(day), len(symbol)), np.nan)
    turnover = np.full_like(log_prices, np.nan)
    log_prices[i, j] = np.log(rows['adjusted_close'])
    turnover[i, j] = rows['value_traded']
    returns = np.diff(log_prices, axis=0)
    counts = np.isfinite(returns).sum(axis=1)
    if (counts == 0).any():
        raise ValueError('NSE archive includes dates without any matched prior quotes')
    market = np.r_[0., np.cumsum(np.nansum(np.clip(returns, -.25, .25), axis=1) / counts)]
    return Panel(tuple(date.fromisoformat(str(d)[:10]) for d in day), tuple(symbol), log_prices, turnover, market)


def centered_rank(values):
    from scipy.stats import rankdata

    return (2 * rankdata(values) - 1) / len(values) - 1


def snapshot(panel, i):
    if i < 63:
        raise ValueError('The snapshot requires 63 earlier exchange sessions')
    window = panel.log_prices[i - 63:i + 1]
    columns = np.flatnonzero(np.isfinite(window).all(axis=0))
    if not len(columns):
        return Snapshot(i, columns, np.empty((0, len(PRICE_FEATURES) + len(LIQUIDITY_FEATURES))), np.empty(0))
    levels = window[:, columns]
    changes = np.diff(levels, axis=0)
    # Clip daily returns used in risk and liquidity estimates to limit corporate-action outliers.
    clipped = np.clip(changes, -.25, .25)
    risk20 = np.maximum(.001, clipped[-20:].std(axis=0))
    risk63 = np.maximum(.001, clipped.std(axis=0))
    market = panel.market[i - 63:i + 1]
    market_changes = np.diff(market)
    risk_market = max(.001, market_changes.std())
    correlation = np.mean((clipped - clipped.mean(axis=0)) * (market_changes - market_changes.mean())[:, None],
                          axis=0) / (risk63 * risk_market)
    past = [levels[-1] - levels[-1 - span] for span in (5, 20, 63)]
    older = levels[-21] - panel.log_prices[i - 252, columns] if i >= 252 else np.full(len(columns), np.nan)
    prices = (*past, older, centered_rank(past[1]), centered_rank(past[2]), np.log(risk20),
              np.log(risk20 / risk63), levels[-1] - levels.max(axis=0), correlation)
    common = np.broadcast_to([market[-1] - market[-21], market[-1] - market[0],
                              (past[1] > 0).mean(), market_changes[-20:].std()], (len(columns), 4))
    traded = panel.turnover[i - 62:i + 1, columns]
    turnover20 = np.median(traded[-20:], axis=0)
    turnover63 = np.median(traded, axis=0)
    relative_liquidity = centered_rank(turnover20)
    illiquidity = np.log1p(np.median(np.abs(clipped[-20:]) * 1e7 / traded[-20:], axis=0))
    liquidity = (np.log(turnover20), relative_liquidity, np.log(turnover20 / turnover63), illiquidity,
                 relative_liquidity * centered_rank(past[0]))
    return Snapshot(i, columns, np.column_stack((*prices, common, *liquidity)), turnover20)


def learning_batches(panel, snapshots, horizon, band):
    batches = []
    for sample in snapshots.values():
        i = sample.index
        if i % TRAIN_EVERY or i + 1 + horizon >= len(panel.sessions):
            continue
        # Cohort membership uses only recent turnover at the issue date. A missing later exit
        # removes the training label without bringing in a lower-ranked replacement.
        ranked = np.argsort(-sample.turnover, kind='stable')[:MAX_TRAIN_NAMES]
        future_log = panel.log_prices[i + 1 + horizon, sample.columns[ranked]] - panel.log_prices[i + 1, sample.columns[ranked]]
        observed = np.isfinite(future_log)
        if not observed.any():
            continue
        realized = np.expm1(future_log[observed])
        labels = [ACTIONS.index(outcome_label(value, band)) for value in realized]
        batches.append((panel.sessions[i], panel.sessions[i + horizon + 1], i // (horizon + 1),
                        sample.features[ranked[observed]], np.asarray(labels)))
    return batches


def fit_quarter(batches, cutoff):
    from sklearn.ensemble import HistGradientBoostingClassifier

    eligible = [row for row in batches if cutoff - HISTORY <= row[0] and row[1] < cutoff]
    blocks, counts = np.unique([row[2] for row in eligible], return_counts=True)
    if len(blocks) < 10:
        return None, {'fit_blocks': len(blocks), 'fit_calls': 0, 'latest_training_exit': None}
    block_counts = dict(zip(blocks, counts))
    inputs = np.concatenate([row[3] for row in eligible])
    labels = np.concatenate([row[4] for row in eligible])
    if len(np.unique(labels)) != len(ACTIONS):
        return None, {'fit_blocks': len(blocks), 'fit_calls': 0, 'latest_training_exit': None}
    weights = np.concatenate([np.full(len(y), 2 ** (-(cutoff - issued).days / HALF_LIFE_DAYS)
                                      / (len(y) * block_counts[block]))
                              for issued, _, block, _, y in eligible])
    weights /= weights.mean()
    models = []
    for width in (len(PRICE_FEATURES), inputs.shape[1]):
        model = HistGradientBoostingClassifier(max_iter=55, max_leaf_nodes=9, min_samples_leaf=90,
                                               l2_regularization=12, early_stopping=False, random_state=900)
        models.append(model.fit(inputs[:, :width], labels, sample_weight=weights))
    return models, {'fit_blocks': len(blocks), 'fit_calls': len(labels),
                    'latest_training_exit': max(row[1] for row in eligible).isoformat()}


def archived_panel(prices, baseline):
    meta, histories = read_panel(prices, baseline)
    sessions = sorted({day for rows in histories.values() for day in rows})
    start = date.fromisoformat(meta['training_scheduled_from'])
    data = {}
    for hz, window in HORIZONS.items():
        band = HOLD_BAND_PCT[hz] / 100
        available = {(row.symbol, row.issued_on): row for row in build_cases(histories, sessions, start, window, band)}
        file = baseline / f'{hz}-calls.csv'
        data[hz] = (*baseline_cases(file, available, band)[:2], file_digest(file))
    return meta, data


def selector_forecasts(available, archived, horizon):
    band = HOLD_BAND_PCT[horizon] / 100
    incumbent = INCUMBENTS[horizon]
    history = [(case, archived[key]) for key, case in available.items()]
    forecasts = []
    for month, sample in months_of(available.values()):
        model, _ = fit_for_month(history, month, incumbent, band)
        group = [(case, archived[(case.symbol, case.issued_on)]) for case in sample]
        reference = np.stack([values[incumbent] for _, values in group]) if model is None else model.predict(group)[0]
        forecasts.extend((case, {**existing, 'selector': selected}) for (case, existing), selected in zip(group, reference))
    return forecasts


def quarterly_predictions(panel, snapshots, batches, forecast_keys):
    dated = {}
    for symbol, day in sorted(forecast_keys, key=lambda key: (key[1], key[0])):
        quarter = date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
        dated.setdefault(quarter, []).append((symbol, day))
    predictions, folds = {}, {}
    symbol_columns = {symbol: column for column, symbol in enumerate(panel.symbols)}
    for quarter, keys in sorted(dated.items()):
        models, evidence = fit_quarter(batches, quarter)
        folds[quarter.isoformat()] = evidence
        if models is None:
            continue
        found, features = [], []
        for key in keys:
            sample = snapshots.get(key[1])
            if sample is None:
                continue
            column = symbol_columns.get(key[0])
            if column is None:
                continue
            index = np.searchsorted(sample.columns, column)
            if index < len(sample.columns) and sample.columns[index] == column:
                found.append(key)
                features.append(sample.features[index])
        evidence['predicted_calls'] = len(found)
        if found:
            matrix = np.stack(features)
            price_model, liquidity_model = models
            daily_priors = {}
            for day in sorted({key[1] for key in found}):
                snapshot = snapshots[day]
                ranked = np.argsort(-snapshot.turnover, kind='stable')[:MAX_TRAIN_NAMES]
                daily_priors[day] = price_model.predict_proba(snapshot.features[ranked, :len(PRICE_FEATURES)]).mean(axis=0)
            price = price_model.predict_proba(matrix[:, :len(PRICE_FEATURES)])
            liquidity = liquidity_model.predict_proba(matrix)
            predictions.update(zip(found, zip(price, liquidity, (daily_priors[day] for _, day in found))))
    return predictions, folds


def components(probabilities):
    move = probabilities[..., :2].sum(axis=-1)
    return probabilities[..., 2], np.divide(probabilities[..., 1], move, out=np.full_like(move, .5), where=move > 0)


def component_weights(reference, challenger, outcome, dates):
    """Learn a separate convex pool for Hold and for Sell given a move."""
    from collections import Counter

    ref_hold, ref_sell = components(reference)
    new_hold, new_sell = components(challenger)
    hold = outcome == ACTIONS.index('hold')
    sell = outcome == ACTIONS.index('sell')

    def mix_weight(before, after, actual, days):
        counts = Counter(days)
        if len(counts) < 6:
            return 0.
        influence = np.array([1 / counts[day] for day in days])
        delta = after - before
        return float(np.clip(np.average(delta * (actual - before), weights=influence)
                             / (.02 + np.average(delta ** 2, weights=influence)), 0, 1))

    return (mix_weight(ref_hold, new_hold, hold, dates), mix_weight(ref_sell[~hold], new_sell[~hold], sell[~hold],
                                                                 np.asarray(dates)[~hold]))


def cohort_weights(reference, predictions, month, band):
    settled = [(case, values['selector'], predictions[(case.symbol, case.issued_on)][0])
               for case, values in reference if month - HISTORY <= case.issued_on and case.settled_on < month
               and (case.symbol, case.issued_on) in predictions]
    if len({case.issued_on for case, _, _ in settled}) < 6:
        return 0., 0.
    return component_weights(np.stack([base for _, base, _ in settled]), np.stack([pooled for _, _, pooled in settled]),
                             np.array([ACTIONS.index(outcome_label(case.stock_return, band)) for case, _, _ in settled]),
                             [case.issued_on for case, _, _ in settled])


def component_blends(anchor, challenger, hold_weight, direction_weight):
    hold, sell = components(anchor)
    other_hold, other_sell = components(challenger)
    mixed_hold = hold + hold_weight * (other_hold - hold)
    mixed_sell = sell + direction_weight * (other_sell - sell)
    return (np.array([(1 - mixed_hold) * (1 - mixed_sell), (1 - mixed_hold) * mixed_sell, mixed_hold]),
            np.array([(1 - hold) * (1 - mixed_sell), (1 - hold) * mixed_sell, hold]))


def relative_evidence(anchor, challenger, market_prior):
    """Apply a stock's relative odds without importing the pooled model's market call."""
    likelihood = np.sqrt(np.clip(challenger, .01, 1) / np.clip(market_prior, .01, 1))
    pooled = anchor * likelihood
    directional = pooled[:2].sum()
    direction = np.r_[pooled[:2] * (1 - anchor[2]) / directional, anchor[2]] if directional > 0 else anchor
    return pooled / pooled.sum(), direction


def evaluate(reference, predictions, band_pct, final_from, locked):
    development, final = [], []
    supported = 0
    weights = {}
    for case, stored in reference:
        key = case.symbol, case.issued_on
        month = case.issued_on.replace(day=1)
        if month not in weights:
            weights[month] = cohort_weights(reference, predictions, month, band_pct / 100)
        anchor = stored['selector']
        price, liquidity, market_prior = predictions.get(key, (anchor, anchor, anchor))
        blend, direction = component_blends(anchor, price, *weights[month])
        relative, relative_direction = relative_evidence(anchor, price, market_prior)
        votes = {**stored, 'pooled_price': price, 'pooled_liquidity': liquidity, 'liquidity_blend': (anchor + liquidity) / 2,
                 'cohort_blend': blend, 'cohort_direction': direction, 'relative_pool': relative,
                 'relative_direction': relative_direction}
        if case.settled_on < final_from:
            development.append((case, votes))
        if case.issued_on >= final_from:
            final.append((case, votes))
            supported += key in predictions
    names = (*CONTROLS, *RESEARCH_MODELS)
    dev = {name: score(development, name, band_pct, len(development)) for name in names}
    if locked is None:
        if not development:
            raise ValueError('Cannot select a candidate without primary development forecasts')
        locked = max(('selector', *RESEARCH_MODELS), key=lambda name: (
            dev[name]['date_weighted_accuracy_pct'], -dev[name]['date_weighted_brier'],
        ))
    counts = {name: score(final, name, band_pct, len(final)) for name in names}
    for results in counts.values():
        confusion = results['accuracy']['confusion_matrix_predicted_by_observed']
        observed = {action: sum(row[action] for row in confusion.values()) for action in ACTIONS}
        recall = {action: 100 * confusion[action][action] / observed[action]
                  if observed[action] else None for action in ACTIONS}
        results['recall_pct'] = recall
        results['balanced_accuracy_pct'] = float(np.mean(list(recall.values()))) if all(
            value is not None for value in recall.values()
        ) else None
    return {'locked': locked, 'development': dev, 'final': counts, 'supported_final_calls': supported,
            'cohort_weights_by_fit_month': {day.isoformat(): v for day, v in weights.items()},
            'final_calls': len(final), 'paired_lift': {name: paired_lift(final, name, band_pct) for name in RESEARCH_MODELS}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--nse-partitions', required=True, type=Path)
    parser.add_argument('--primary', required=True, nargs=2, type=Path, metavar=('PRICES', 'REPLAY'))
    parser.add_argument('--secondary', required=True, nargs=2, type=Path, metavar=('PRICES', 'REPLAY'))
    parser.add_argument('--earlier', required=True, nargs=2, type=Path, metavar=('PRICES', 'REPLAY'))
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    files = sorted(args.nse_partitions.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    if not files:
        parser.error('No NSE Parquet partitions found')
    archives = {label: archived_panel(*getattr(args, label)) for label in ('primary', 'secondary', 'earlier')}
    dates = {day for _, data in archives.values() for available, _, _ in data.values() for _, day in available}
    keys = {key for _, data in archives.values() for available, _, _ in data.values() for key in available}
    panel = load_panel(files)
    snapshots = {day: snapshot(panel, i) for i, day in enumerate(panel.sessions)
                 if i >= 63 and (i % TRAIN_EVERY == 0 or day in dates)}
    results = {'features': {'price': PRICE_FEATURES, 'liquidity': LIQUIDITY_FEATURES},
               'nse_inputs': {file.name: file_digest(file) for file in files}, 'horizons': {}}
    for horizon, window in HORIZONS.items():
        band = HOLD_BAND_PCT[horizon]
        batches = learning_batches(panel, snapshots, window, band / 100)
        prediction, folds = quarterly_predictions(panel, snapshots, batches, keys)
        print(horizon, len(keys), 'evaluation keys', len(prediction), 'with forecasts', flush=True)
        models = {}
        locked = None
        for label, (metadata, data) in archives.items():
            available, stored, digest = data[horizon]
            reference = selector_forecasts(available, stored, horizon)
            cutoff = date(2016, 1, 1) if label == 'earlier' else FINAL_FROM
            result = evaluate(reference, prediction, band, cutoff, locked)
            locked = result['locked']
            models[label] = {**result, 'source': metadata['source'], 'forecast_sha256': digest,
                             'prices_sha256': metadata['prices_sha256']}
        results['horizons'][horizon] = {'panels': models, 'quarterly_fits': folds}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
