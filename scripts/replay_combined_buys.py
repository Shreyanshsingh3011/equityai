"""Evaluate a frozen two-level Buy stack. All outputs are aggregate research diagnostics."""
import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from scripts import replay_buy_ranking as buy
from scripts.replay_buy_ranking import base

# Keep date-level model small. Prior distribution, base votes, disagreement,
# specialist deviations and macro signal. Individual features enter the stock model.
TIMING = 14
TEST = ('primary', 'secondary', 'next100', 'shifted', 'new12', 'new20', 'broad', 'final03', 'final16')
ARMS = ('prior_buy', 'stock_only', 'timing_only', 'joint', 'defensive')


def training(rows, cutoff):
    if cutoff > base.FINAL_FROM:
        raise ValueError('Cannot fit on the evaluation period')
    priority = base.TRAIN_PANELS
    unique = {}
    for r in rows:
        k = r['panel']
        if k not in priority or r['exit'] >= cutoff.isoformat():
            continue
        if k in ('earlier', 'bridge') and r['day'] < base.CUTOFF[k].isoformat():
            continue
        key = r['day'], r['symbol']
        if key not in unique or priority.index(k) < priority.index(unique[key]['panel']):
            unique[key] = r
    grouped = defaultdict(list)
    for key, row in sorted(unique.items()):
        grouped[key[0]].append(row)
    return grouped


def ridge(x, y, weights):
    # Date weights sum to one. Shrink low-dispersion features and regularize both fits.
    w = np.asarray(weights) / np.sum(weights)
    center = w @ x
    scale = np.maximum(.08, np.sqrt(w @ ((x - center)**2)))
    z = np.clip((x - center)/scale, -3, 3)
    gram = z.T @ (w[:, None] * z)
    beta = np.linalg.solve(gram + 2*np.eye(len(center)), z.T @ (w[:, None] * (y - w @ y)))
    return lambda a: np.clip((a - center)/scale, -3, 3) @ beta


def fit(groups):
    if len(groups) < 16:
        return None
    stocks, residuals, weights, markets, targets = [], [], [], [], []
    for block in groups.values():
        x = np.array([r['x'] for r in block])
        y = np.eye(3)[[r['actual'] for r in block], :2] - x[:, :2]
        stocks.append(x - x.mean(axis=0))
        residuals.append(y - y.mean(axis=0))
        weights.extend([1/len(x)] * len(x))
        markets.append(x[:, :TIMING].mean(axis=0))
        targets.append(y.mean(axis=0))
    return (ridge(np.vstack(stocks), np.vstack(residuals), weights),
            ridge(np.array(markets), np.array(targets), np.ones(len(markets))))


def score(x, models):
    # These are ranking utilities, never interpreted as calibrated probabilities.
    stock = market = np.zeros_like(x[:, :2])
    if models is not None:
        deviations = models[0](x - x.mean(axis=0))
        stock = .5 * np.clip(deviations - deviations.mean(axis=0), -.16, .16)
        market = .5 * np.clip(models[1](x[:, :TIMING].mean(axis=0)), -.20, .20)
    p = x[:, :2]
    joint = p + stock + market
    return dict(prior_buy=p[:, 0], stock_only=(p + stock)[:, 0], timing_only=(p + market)[:, 0],
                joint=joint[:, 0], defensive=joint[:, 0] - .25*joint[:, 1] - .25*x[:, 8])


def prepare(rows, panel, models):
    raw = defaultdict(list)
    returns = {}
    for row in rows:
        if row['panel'] != panel:
            continue
        d = date.fromisoformat(row['day'])
        key = d, row['symbol']
        if key in returns or row['exit'] <= row['day'] or not np.isfinite(row['realized']):
            raise ValueError('Duplicate stock-date or invalid outcome')
        returns[key] = row['realized']
        raw[d].append(row)
    groups = {}
    for d, block in sorted(raw.items()):
        x = np.array([r['x'] for r in block])
        if not np.isfinite(x).all():
            raise ValueError('Nonfinite feature')
        scores = score(x, models[min(d.year, base.FINAL_FROM.year)])
        groups[d] = [buy.Candidate(r['symbol'], r['actual'], 0, 0.,
                                   {k: float(v[i]) for k, v in scores.items()}, r['present'][1])
                     for i, r in enumerate(block)]
    return groups, returns


def selective_counts(test, warm, percentile):
    """No minimum number of Buys. Each threshold uses earlier scores only."""
    history = list(warm)
    limits = {}
    for d, block in sorted(test.items()):
        values = [r.scores['joint'] for r in block]
        threshold = np.percentile(np.concatenate(history[-12:]), percentile) if len(history) >= 4 else np.inf
        limits[d] = sum(v > threshold for v in values)
        history.append(values)
    return limits


def evaluate(groups, returns):
    test = {d: block for d, block in groups.items() if d >= base.FINAL_FROM}
    if not test:
        raise ValueError('Missing evaluation dates')
    result, limits = {}, {}
    for name in ARMS:
        warm = [[r.scores[name] for r in groups[d]] for d in sorted(groups) if d < base.FINAL_FROM]
        budgets = {'adaptive': {}}
        if name != 'prior_buy':
            budgets['matched'] = limits
        if name == 'joint':
            for q in (80, 90, 95, 99):
                budgets[f'above_p{q}'] = selective_counts(test, warm, q)
        for mode, counts in budgets.items():
            s = buy.measure(test, counts, name, mode, warm)
            if name == 'prior_buy':
                limits = {date.fromisoformat(k): v['calls'] for k, v in s['by_date'].items()}
            chosen = [returns[d, r.symbol] for d, block in test.items()
                      for r in sorted(block, key=lambda r: (-r.scores[name], r.symbol))[:s['by_date'][d.isoformat()]['calls']]]
            s['negative'] = sum(v < 0 for v in chosen)
            s['mean_return_pct'] = round(100*float(np.mean(chosen)), 3) if chosen else None
            s['lift'] = buy.block_lift(s, result['prior_buy/adaptive']) if result else None
            result[name+'/'+mode] = s
    return result


def replay(rows):
    years = {min(int(r['day'][:4]), base.FINAL_FROM.year) for r in rows if r['panel'] in TEST}
    models = {year: fit(training(rows, date(year, 1, 1))) for year in sorted(years)}
    if models[base.FINAL_FROM.year] is None:
        raise ValueError('Not enough training dates')
    result = {}
    for k in TEST:
        metrics = evaluate(*prepare(rows, k, models))
        cases = [r for r in rows if r['panel'] == k and r['day'] >= base.FINAL_FROM.isoformat()]
        availability = np.sum([r['present'] for r in cases], axis=0)
        for s in metrics.values():
            s.update(zip(('minutes', 'options', 'news', 'deals', 'funds'), availability, strict=True))
        result[k] = metrics
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    metrics = ('eligible', 'calls', 'correct', 'accuracy_pct', 'coverage_pct', 'negative', 'downside',
               'mean_return_pct', 'dates', 'available', 'ceiling', 'needed', 'above_90_at_20',
               'minutes', 'options', 'news', 'deals', 'funds')
    output = []
    with (ROOT/'docs/buy-ranking-results.csv').open() as f:
        checks = {(r['horizon'], r['panel']): r for r in csv.DictReader(f) if r['method'] == 'prior_buy/adaptive'}
    for hz in base.HORIZONS:
        rows = json.loads((args.folder/('rows-'+hz+'.json')).read_text())
        for panel, results in replay(rows).items():
            for name, s in results.items():
                if name == 'prior_buy/adaptive' and panel in base.CUTOFF:
                    prior = checks[hz, panel]
                    if any(s[k] != int(prior[k]) for k in ('eligible', 'calls', 'correct', 'downside', 'ceiling')):
                        raise ValueError(f'Baseline mismatch {hz} {panel}')
                output.append([hz, panel, name, *(s[k] for k in metrics), *(s['lift'] or ('', ''))])
    with args.output.open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['horizon', 'panel', 'method', *metrics, 'lift_lower_pp', 'lift_upper_pp'])
        writer.writerows(output)


if __name__ == '__main__':
    main()
