"""Matched-budget audit for the market, sector rotation and error models."""
import argparse
import csv
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'apps/api')]

from alpha import signal_rotation as model
from alpha.signal_suggestions import BLEND_MODEL, EXPERTS, suggest
from scripts import replay_selective_actions as old

FRESH = {'test'+s: 'v2/test'+s for s in ('06', '11', '19', '28')}
COHORTS = {'next100': ('next.csv', 'next100'), 'broad': ('joint/new.csv', 'joint/broad')}
ARMS = ('previous', 'raw', 'market', 'sector', 'errors', 'combined')


def read_indices(path, dates):
    values = {}
    with path.open() as f:
        for r in csv.DictReader(f):
            d = date.fromisoformat(r['date'])
            if d in values:
                raise ValueError('Duplicate index date')
            values[d] = [float(r[k]) for k in model.INDEX_NAMES]
    if any(d not in values for d in dates):
        raise ValueError('Missing index session')
    levels = np.asarray([values[d] for d in dates])
    if not np.isfinite(levels).all() or (levels <= 0).any():
        raise ValueError('Invalid index close')
    return levels


def sources(root, hz, *, training=False, folders=None):
    result = {}
    if folders is None:
        folders = old.PANELS if training else old.PANELS | FRESH
    for key, folder in folders.items():
        sample = defaultdict(dict)
        with (root/folder/(hz+'-calls.csv')).open() as f:
            for row in csv.DictReader(f):
                d = date.fromisoformat(row['issued_on'])
                if d < old.START or (d < model.FREEZE) != training:
                    continue
                if training and date.fromisoformat(row['settled_on']) >= model.FREEZE:
                    continue
                if row['symbol'] in sample[d]:
                    raise ValueError('Duplicate price archive row')
                sample[d][row['symbol']] = row
        result[key] = sample
    return result


def build_evidence(legacy, prices, dates, i, forecast):
    return [model.evidence(s, r, np.array([prices[s][t]['close'] for t in dates[i-126:i+1]]), forecast)
            for s, r in legacy.items() if r['suggestion']]


def train(root, hz, prices, dates, levels):
    predictors = {}
    blocks = []
    for source in sources(root, hz, training=True).values():
        for d, rows in sorted(source.items()):
            i = dates.index(d)
            if d.year not in predictors:
                predictors[d.year] = model.fit_context(dates, levels, hz, date(d.year, 1, 1))
            forecast = predictors[d.year](i)
            end = dates[i+1+model.HORIZONS[hz]]
            legacy = {}
            for s, r in rows.items():
                if not r['actual']:
                    continue
                if r['settled_on'] != end.isoformat():
                    raise ValueError('Wrong holding window')
                p = {k: {a: float(r[k+'_'+a]) for a in model.ACTIONS}
                     for k in (*EXPERTS, BLEND_MODEL, 'settled_frequency')}
                legacy[s] = suggest(hz, p)
            evidence = build_evidence(legacy, prices, dates, i, forecast)
            blocks.append((d, end, [(info, rows[info.symbol]['actual']) for info in evidence]))
    return model.fit_errors(blocks)


def observe(hz, panels, dates, prices, levels, error_model):
    context = model.fit_context(dates, levels, hz, model.FREEZE)
    results, diagnostics = {}, {}
    for key, days in panels.items():
        for d, (_, blocks, actual, legacy) in sorted(days.items()):
            if d in results:
                raise ValueError('Repeated issue date')
            i = dates.index(d)
            state = context(i)
            evidence = build_evidence(legacy, prices, dates, i, state)
            stock = blocks['stock']
            scores = model.rank(evidence, stock, error_model)
            prior = old.model.shortlist(legacy, stock, len(actual))
            picked = {k: model.choose(scores, len(prior), k) for k in ARMS}
            if picked['previous'] != list(prior):
                raise ValueError('Previous shortlist changed')
            results[d] = {}
            for k, calls in picked.items():
                hits = {s for s in calls if legacy[s]['suggestion'] == actual[s]}
                info = Counter(eligible=len(actual), calls=len(calls), correct=len(hits),
                               added=len(set(calls)-prior.keys()), active=int(len(calls)>0))
                for s in calls:
                    a = legacy[s]['suggestion']
                    info[a] += 1
                    info[a+'_hits'] += int(s in hits)
                results[d][k] = key, info
            market, sector = model.outcome(levels, i, hz)
            p, anchor, r = state[:3]
            top = np.argsort(-r, kind='stable')[:3]
            diagnostics[d] = dict(market_hit=int(p.argmax() == market.argmax()),
                                  market_base=int(anchor.argmax() == market.argmax()),
                                  sector_hits=int(sector[top].sum()), all_sector_hits=int(sector.sum()),
                                  matched=sum(info.sector is not None for info in evidence),
                                  suggestions=len(evidence))
    return results, diagnostics


def paired(records, variant):
    dates = sorted(records)
    n = len(dates)
    calls = np.array([records[d]['previous'][1]['calls'] for d in dates])
    delta = np.array([records[d][variant][1]['correct']-records[d]['previous'][1]['correct'] for d in dates])
    rng = np.random.default_rng(87)
    starts = rng.integers(n, size=(5000, (n+7)//8))
    idx = ((starts[:, :, None]+np.arange(8))%n).reshape(len(starts), -1)[:, :n]
    lower, upper = np.quantile(100*delta[idx].sum(axis=1)/calls[idx].sum(axis=1), [.025, .975])
    return [round(float(v), 2) for v in (100*delta.sum()/calls.sum(), lower, upper)]


def report(hz, results, diagnostics, *, only=None):
    output = []
    for panel in ([only] if only else [*old.PANELS, *FRESH, 'fresh_pooled']):
        keys = set(FRESH) if panel == 'fresh_pooled' else {panel}
        rows = {d: v for d, v in results.items() if v['previous'][0] in keys}
        standard = Counter()
        for d in rows:
            standard.update(diagnostics[d])
        for k in ARMS:
            total = Counter()
            for v in rows.values():
                total.update(v[k][1])
            n, hit = total['calls'], total['correct']
            lower = upper = delta = ''
            if panel == 'fresh_pooled':
                delta, lower, upper = paired(rows, k)
            output.append(dict(horizon=hz, panel=panel, rule=k, dates=len(rows),
                               **{a: total[a] for a in ('eligible', 'active', 'calls', 'correct', 'added',
                                                       'buy', 'buy_hits', 'sell', 'sell_hits', 'hold', 'hold_hits')},
                               accuracy=round(100*hit/n, 2), coverage=round(100*n/total['eligible'], 2),
                               above70=10*hit>7*n and 5*n>=total['eligible'], lift_pp=delta, lower_pp=lower,
                               upper_pp=upper, **standard))
    return output


def run(root, index_path):
    end = date(2026, 12, 3)
    prices = old.load_prices(root/'top.csv', old.FIRST_HISTORY, end)
    dates = old.market_calendar(prices)
    levels = read_indices(index_path, dates)
    samples = {'primary_universe': prices}
    for key, (path, _) in COHORTS.items():
        samples[key] = old.load_prices(root/path, old.FIRST_HISTORY, end)
        if old.market_calendar(samples[key]) != dates:
            raise ValueError('Cohort calendar mismatch')
    symbols = set().union(*(set(p) for p in samples.values()))
    calendars = {hz: sources(root, hz) | sources(root, hz, folders={k: v[1] for k,v in COHORTS.items()})
                 for hz in model.HORIZONS}
    panel = old.load_panel(sorted((root/'nse').glob('nse_????.parquet')))
    wanted = {d for folders in calendars.values() for days in folders.values() for d in days}
    hist, sections = old.fit_inputs(panel, symbols, wanted)
    out = []
    for hz, folders in calendars.items():
        error_model, audit = train(root, hz, prices, dates, levels)
        print(hz, audit, flush=True)
        need = {d for days in folders.values() for d in days}
        stock = old.forecast(hz, panel.symbols, hist, sections, symbols, need)
        panels = {}
        for k, rows in folders.items():
            universe = samples.get(k, prices)
            sample = old.prepare(universe, dates, hz, rows, stock, None)
            if k in COHORTS:
                results, checks = observe(hz, {k: sample}, dates, universe, levels, error_model)
                out.extend(report(hz, results, checks, only=k))
            else:
                panels[k] = sample
        results, checks = observe(hz, panels, dates, prices, levels, error_model)
        out.extend(report(hz, results, checks))
    validate_controls(out)
    return out


def validate_controls(rows):
    # Replay the two historical controls, including their exact class mix.
    with (ROOT/'docs/selective-actions-results.csv').open() as f:
        expected = {(r['horizon'], r['panel'], r['mode']): r for r in csv.DictReader(f)
                    if r['period'] == 'test' and r['method'] == 'shortlist'}
    for r in rows:
        if r['rule'] not in ('raw', 'previous') or r['panel'] not in old.PANELS:
            continue
        k = (r['horizon'], r['panel'], 'raw' if r['rule'] == 'raw' else 'combined')
        check = expected.pop(k)
        for metric in ('eligible', 'correct', 'calls', 'buy', 'sell', 'hold', 'buy_hits', 'sell_hits', 'hold_hits'):
            if r[metric] != int(check[metric]):
                raise ValueError(f'Control mismatch {k} {metric}')
    if expected:
        raise ValueError('Missing earlier controls')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('indices', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    old.write_results(args.output, run(args.root, args.indices))
