"""Replay the selective three-way predictor without dropping missing future endpoints."""
import argparse
import csv
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha import signal_selective_actions as model
from alpha.signal_outcomes import outcome_label, percentage
from alpha.signal_suggestions import EXPERTS, BLEND_MODEL, suggest
from scripts.prospective_probability import FIRST_HISTORY, load_prices, market_calendar
from scripts.replay_liquidity_pool import load_panel

DEV = {'primary': 'primary', 'shifted': 'shifted', 'extra07': 'buys/extra07', 'extra24': 'buys/extra24'}
NEW = {'check05': 'target/check05', 'check13': 'target/check13', 'check25': 'target/check25'}
VERIFY = {f'verify{d}': f'target/verify{d}' for d in ('04', '10', '18', '26')}
PANELS = {**DEV, 'validation27': 'joint/validation27', **NEW, **VERIFY}
MODES = ('fifth', 'adaptive', 'diverse')
VARIANTS = (*model.CANDIDATES, 'reversal', *(f'{k}_{n}' for k in ('stock', 'hybrid') for n in (50, 75, 100)),
            'scaled_0', 'scaled_25', 'scaled_50')
START = date(2023, 1, 1)


def schedule(root, hz):
    days = defaultdict(lambda: defaultdict(dict))
    for key, folder in PANELS.items():
        with (root/folder/(hz+'-calls.csv')).open() as f:
            for row in csv.DictReader(f):
                d = date.fromisoformat(row['issued_on'])
                if d < START:
                    continue
                if row['symbol'] in days[key][d]:
                    raise ValueError('Duplicate forecast')
                days[key][d][row['symbol']] = row
    return days


def eligible(prices, days, i):
    if i < 252:
        return []
    return sorted(s for s, history in prices.items() if all(d in history for d in days[i-252:i+1]))


def prepare(prices, dates, hz, source, outputs, markets):
    result = {}
    for d in sorted(source):
        idx = dates.index(d)
        end = idx+1+model.HORIZONS[hz]
        if end >= len(dates):
            raise ValueError('Unsettled schedule')
        names = eligible(prices, dates, idx)
        data = outputs[d.isoformat()]
        covered = [s for s in names if s in data]
        scores = {k: np.array([data[s][k] for s in covered]) for k in model.CANDIDATES}
        variants = model.variants(scores, markets[d]) if markets is not None else {'stock': scores['stock']}
        blocks = {k: model.decisions(covered, v) for k, v in variants.items()}
        actual, legacy = {}, {}
        for s in names:
            bars = prices[s]
            r = source[d].get(s)
            if dates[end] not in bars or dates[idx+1] not in bars:
                actual[s] = None
                continue
            ret = bars[dates[end]]['close']/bars[dates[idx+1]]['close'] - 1
            actual[s] = outcome_label(ret, model.HOLD_BAND_PCT[hz]/100)
            if r and r['actual']:
                if actual[s] != r['actual'] or r['settled_on'] != dates[end].isoformat():
                    raise ValueError('Archive mismatch')
                p = {k: {a: float(r[k+'_'+a]) for a in model.ACTIONS}
                     for k in (*EXPERTS, BLEND_MODEL, 'settled_frequency')}
                legacy[s] = suggest(hz, p)
        result[d] = (dates[end], blocks, actual, legacy)
    return result


def evaluate(rows, method, mode, development, *, details=None):
    history, seen, issued, records = [], 0, 0, {}
    for d, (end, blocks, actual, legacy) in sorted(rows.items()):
        if development and end >= model.FIRST_TEST:
            continue
        block = blocks.get(method)
        if method == 'shortlist':
            calls = model.shortlist(legacy, blocks['stock'], len(actual), use_pool=mode == 'combined')
        elif block is not None:
            calls = model.issue(block, mode, history, seen, issued)
            history.append([x['rank'] for x in block.values()])
        else:
            if method != 'previous':
                raise ValueError('Missing model output')
            calls = {s: r[mode] for s, r in legacy.items() if r[mode]}
        if not development and d < model.FIRST_TEST:
            continue
        seen += len(actual)
        issued += len(calls)
        counts = dict(eligible=len(actual), calls=len(calls),
                      missing=sum(a is None for a in actual.values()),
                      unresolved=sum(actual[s] is None for s in calls),
                      correct=sum(actual[s] == v for s, v in calls.items()),
                      previous_same=sum(legacy.get(s, {}).get('prediction') == actual[s]
                                        for s in calls if actual[s] is not None),
                      always_buy=sum(actual[s] == 'buy' for s in calls))
        for a in model.ACTIONS:
            counts[a] = sum(v == a for v in calls.values())
            counts[a+'_hits'] = sum(actual[s] == v == a for s, v in calls.items())
        records[d] = counts
    if details is not None:
        if details.keys() & records.keys():
            raise ValueError('Duplicate issue dates in paired evaluation')
        details.update(records)
    if not records:
        raise ValueError('Empty evaluation')
    out = {k: sum(r[k] for r in records.values()) for k in next(iter(records.values()))}
    out.update(dates=sum(r['calls'] > 0 for r in records.values()),
               accuracy=percentage(out['correct'], issued), coverage=percentage(issued, seen),
               above70=10*out['correct'] > 7*issued and 5*issued >= seen)
    return out


def select(panels):
    options = {}
    for method in VARIANTS:
        for mode in MODES:
            results = [evaluate(panels[k], method, mode, True) for k in DEV]
            count = sum(s['calls'] for s in results)
            represented = all(sum(s[a] for s in results)*20 >= count for a in model.ACTIONS)
            if represented and all(s['calls']*5 >= s['eligible'] for s in results):
                rates = [r['correct']/r['calls'] for r in results]
                options[method, mode] = np.mean(rates) - .5*np.std(rates)
    if not options:
        raise ValueError('Insufficient development coverage')
    return max(options, key=options.get)


def compare(panels, hz):
    selected = select(panels)
    if selected != model.FROZEN[hz]:
        raise ValueError('Development rule selection changed')
    out = []
    for name, rows in panels.items():
        if name in DEV:
            for method in VARIANTS:
                for mode in MODES:
                    out.append(dict(horizon=hz, panel=name, period='development', method=method, mode=mode,
                                    **evaluate(rows, method, mode, True)))
        for method, mode in [('previous', 'prediction'), ('previous', 'suggestion'), selected,
                             ('shortlist', 'raw'), ('shortlist', 'combined'),
                             (selected[0], 'all'), (selected[0], 'strict'), model.UNCONSTRAINED[hz]]:
            out.append(dict(horizon=hz, panel=name, period='test', method=method, mode=mode,
                            **evaluate(rows, method, mode, False)))
    return out


def paired_check(panels, hz):
    # Four interlaced schedules. Keep all stocks for a date together and
    # resample eight consecutive dates (approximately two return windows).
    metrics = {}
    for method, mode in (('previous', 'suggestion'), ('shortlist', 'raw'), ('shortlist', 'combined')):
        days = {}
        for k in VERIFY:
            evaluate(panels[k], method, mode, False, details=days)
        metrics[mode] = days
    dates = sorted(metrics['combined'])
    if not dates or any(sorted(days) != dates for days in metrics.values()):
        raise ValueError('Need identical nonempty calendars')
    n = len(dates)
    rng = np.random.default_rng(27)
    starts = rng.integers(n, size=(5000, (n+7)//8))
    idx = ((starts[:, :, None] + np.arange(8)) % n).reshape(len(starts), -1)[:, :n]
    observed, boot = {}, {}
    for key, days in metrics.items():
        counts = np.array([[days[d]['correct'], days[d]['calls']] for d in dates])
        observed[key] = counts[:, 0].sum()/counts[:, 1].sum()
        good, total = counts[idx].sum(axis=1).T
        boot[key] = np.divide(good, total, out=np.full(len(total), np.nan), where=total>0)
    out = []
    for key in ('suggestion', 'raw'):
        lo, hi = np.nanquantile(100*(boot['combined']-boot[key]), [.025, .975])
        out.append(dict(horizon=hz, issue_dates=n, control=key,
                        lift_pp=round(100*(observed['combined']-observed[key]), 2),
                        lower_pp=round(lo, 2), upper_pp=round(hi, 2)))
    return out


def write_results(path, rows):
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def fit_inputs(panel, symbols, wanted):
    ids = [j for j, s in enumerate(panel.symbols) if s in symbols]
    hist = {k: [] for k in model.HORIZONS}
    sections = {}
    for i, day in enumerate(panel.sessions):
        training = i % 5 == 0 and day < model.FIRST_TEST
        if day not in wanted and not training:
            continue
        snap = model.snapshot(panel, i, ids)
        if snap is None:
            continue
        if day in wanted:
            sections[day] = snap
        if training:
            for hz, window in model.HORIZONS.items():
                end = i + 1 + window
                if end < len(panel.sessions) and panel.sessions[end] < model.FIRST_TEST:
                    b = model.targets(panel, i, snap, hz)
                    if b is not None:
                        hist[hz].append(b)
    if set(sections) != set(wanted):
        raise ValueError('Missing NSE feature date')
    return hist, sections


def forecast(hz, names, hist, sections, symbols, dates):
    outputs = {}
    for year in sorted({min(d.year, model.FIRST_TEST.year) for d in dates}):
        fn = model.fit(hist[hz], date(year, 1, 1))
        for day in sorted(dates):
            if min(day.year, model.FIRST_TEST.year) != year:
                continue
            snap = sections[day]
            scores = fn(snap)
            outputs[day.isoformat()] = {
                names[j]: {k: p[i].tolist() for k, p in scores.items()}
                for i, j in enumerate(snap.columns) if names[j] in symbols}
    return outputs


def replay(root):
    prices = load_prices(root/'top.csv', FIRST_HISTORY, date(2026, 12, 3))
    dates = market_calendar(prices)
    panel = load_panel(sorted((root/'nse').glob('nse_????.parquet')))
    calendars = {k: schedule(root, k) for k in model.HORIZONS}
    wanted = {d for folders in calendars.values() for days in folders.values() for d in days}
    hist, sections = fit_inputs(panel, set(prices), wanted)
    markets = {d: v.market for d, v in sections.items()}
    out, checks = [], []
    for hz, folders in calendars.items():
        issue_dates = {d for days in folders.values() for d in days}
        if len(issue_dates) != sum(len(days) for days in folders.values()):
            raise ValueError('Overlapping issue dates')
        print(hz, len(hist[hz]), 'training dates', flush=True)
        outputs = forecast(hz, panel.symbols, hist, sections, set(prices), issue_dates)
        panels = {k: prepare(prices, dates, hz, rows, outputs, markets) for k, rows in folders.items()}
        out.extend(compare(panels, hz))
        checks.extend(paired_check(panels, hz))
    return out, checks


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    results, paired = replay(args.root)
    write_results(args.output, results)
    write_results(args.output.with_name(args.output.stem+'-paired.csv'), paired)
