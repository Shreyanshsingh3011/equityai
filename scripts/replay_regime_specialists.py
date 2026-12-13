"""Compare market and stock specialists under the prior call budgets and on reserved symbols."""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from scripts import replay_error_filter as base
from scripts import regime_specialists as spec

ARMS = ('previous', 'stock_only', 'specialists', 'blend', 'rank_only', 'combined', 'standalone')


FOLLOWUPS = ('relative', 'tilt', 'relative_rank')
RESERVED = ('stock_only', 'specialists', 'relative')


def challenge_dates(sessions, length):
    start = next((i for i, d in enumerate(sessions) if d >= base.FINAL_FROM), len(sessions))
    return set(range(start, len(sessions) - length - 1, length + 1))


def reserved_result(panel, snap, predictions, i, hz):
    # Choose calls before inspecting their endpoints. Missing exits count against the hit rate.
    length = base.HORIZONS[hz]
    names = snap.columns[snap.check]
    values = {}
    for key, scores in zip(RESERVED, predictions, strict=True):
        s = scores[snap.check]
        keep = np.argsort(-s.max(axis=1), kind='stable')[:(len(names)+4)//5]
        chosen = names[keep]
        calls = s[keep].argmax(axis=1)
        known, y = spec.label_matrix(panel, i, chosen, length, base.HOLD_BAND_PCT[hz] / 100)
        actual = y.argmax(axis=1)
        trail = np.expm1(panel.log_prices[i-1, chosen] - panel.log_prices[i-1-length, chosen])
        momentum = [base.ACTIONS.index(base.outcome_label(r, base.HOLD_BAND_PCT[hz]/100)) for r in trail]
        values[key] = dict(eligible=len(names), calls=len(keep), missing=int((~known).sum()),
                           correct=int((calls[known] == actual).sum()), always_buy=int((actual == base.BUY).sum()),
                           momentum=int((np.asarray(momentum)[known] == actual).sum()))
    return values


def forecast(panel, tape, hz, panels, held):
    columns = {s: j for j, s in enumerate(panel.symbols)}
    requested = defaultdict(set)
    for rows in panels.values():
        for r in rows:
            if r.symbol in columns:
                requested[r.day].add(columns[r.symbol])
    challenge = challenge_dates(panel.sessions, base.HORIZONS[hz])
    history, predictions, evidence, held_scores = [], {}, {}, {}
    last_cutoff = model = None
    for i, day in enumerate(panel.sessions):
        if i % spec.STRIDE and day not in requested and i not in challenge:
            continue
        snap = spec.section(panel, tape, held, i, requested.get(day, ()))
        if snap is None:
            continue
        if day in requested or i in challenge:
            cutoff = spec.quarter(day)
            if cutoff != last_cutoff:
                model, evidence[cutoff.isoformat()] = spec.fit(history, cutoff)
                last_cutoff = cutoff
            if model is not None:
                outputs = spec.predict(snap, model)
                for j, c in enumerate(snap.columns):
                    if c in requested.get(day, ()):
                        predictions[day, panel.symbols[c]] = tuple(s[j] for s in outputs)
                if i in challenge:
                    held_scores[day.isoformat()] = reserved_result(panel, snap, outputs, i, hz)
        if i % spec.STRIDE == 0:
            batch = spec.training_batch(panel, i, snap, hz)
            if batch is not None:
                history.append(batch)
    if len(held_scores) != len(challenge):
        raise ValueError('Incomplete reserved-symbol schedule')
    return predictions, evidence, held_scores


def variants(r, score, prediction):
    result = dict.fromkeys(ARMS + FOLLOWUPS, (r.action, score))
    if prediction is None:
        return result
    stock, specialist, relative = prediction
    blend = .5 * (specialist + r.prior)
    rank = .5 * (score + float(specialist[r.action]))
    result['stock_only'] = int(stock.argmax()), score
    result['specialists'] = int(specialist.argmax()), score
    result['blend'] = int(blend.argmax()), score
    result['rank_only'] = r.action, rank
    result['combined'] = int(blend.argmax()), .5 * (score + float(specialist.max()))
    result['standalone'] = int(specialist.argmax()), float(specialist.max())
    result['relative'] = int(relative.argmax()), score
    result['tilt'] = int((r.prior * relative).argmax()), score
    result['relative_rank'] = int(relative.argmax()), float(relative.max())
    return result


def evaluate(days, name, eligible, limits):
    matrix = np.zeros((3, 3), dtype=int)
    same_hits, matches, changed = 0, 0, 0
    selected = {}
    for day, block in days.items():
        order = sorted(block, key=lambda v: (-v[1][name][1], v[0]))[:limits[day]]
        selected[day] = [v[:4] for v in order]
        for _, options, _, actual, supported in order:
            action = options[name][0]
            matrix[action, actual] += 1
            same_hits += int(options['previous'][0] == actual)
            changed += int(options['previous'][0] != action)
            matches += int(supported)
    s = base.summarize(selected, name, full=True, eligible=eligible)
    assert s['correct'] == matrix.trace()
    return dict(s, matrix=matrix.tolist(), matched=matches, same_stock_prior=same_hits, changed=changed,
                false_buys=int(matrix[base.BUY].sum() - matrix[base.BUY, base.BUY]),
                above_90_at_20=bool(5*s['calls'] >= eligible and 10*s['correct'] > 9*s['calls']))


def audit(rows, ranking, models, hz, predictions):
    days = defaultdict(list)
    for r in rows:
        score = r.score
        if hz == 'long_term':
            score = base.classify(r, 'redecide', models[r.day.replace(day=1)]['redecide'])[1]
        output = predictions.get((r.day, r.symbol))
        days[r.day].append((r.symbol, variants(r, score, output), r.controls, r.actual, output is not None))
    ranked = {d: ranking[d] for d in days}
    budget = Counter(r.case.issued_on for r, _ in base.retain_with_floor(ranked, 'raw'))
    strict = {(r.case.issued_on, r.case.symbol) for r, _ in base.retain(ranked, 'reliability', None)}
    report = {}
    for mode in base.MODES:
        subset = days
        if mode == 'original_strict':
            subset = {d: [v for v in rows_ if (d, v[0]) in strict] for d, rows_ in days.items()}
        limits = {d: len(v) for d, v in subset.items()}
        if mode == 'prior_floor':
            limits = budget
        elif mode == 'daily_fifth':
            limits = {d: (n+4)//5 for d, n in limits.items()}
        report[mode] = {name: evaluate(subset, name, len(rows), limits) for name in ARMS + FOLLOWUPS}
    return report


def replay(panel, tape, hz, panels, rankings, models):
    held = np.array([spec.reserved(s) for s in panel.symbols])
    predictions, fits, check = forecast(panel, tape, hz, panels, held)
    dev = audit([r for r in panels['primary'] if r.exit < base.FINAL_FROM], rankings['primary'], models, hz, predictions)
    choice = max(ARMS, key=lambda k: dev['prior_floor'][k]['correct'])
    tests = {key: audit([r for r in rows if r.day >= base.CUTOFF[key]], rankings[key], models, hz, predictions)
             for key, rows in panels.items()}
    return dict(development=dev, development_choice=choice, panels=tests, reserved=check, fits=fits)


def run(args):
    report = {'policy': 'regime-specialists-v1', 'horizons': {}}
    files = sorted(args.nse.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    tape = None

    def observe(hz, panels, rankings, models, panel):
        nonlocal tape
        if tape is None:
            tape = spec.tape_inputs(panel, files)
        report['horizons'][hz] = replay(panel, tape, hz, panels, rankings, models)
        print(hz, 'development pick', report['horizons'][hz]['development_choice'], flush=True)

    reference = base.run(args, observer=observe)
    report['inputs'] = reference['inputs']
    for hz, block in report['horizons'].items():
        comparator = 'previous' if hz == 'swing' else 'select_only'
        for key, data in block['panels'].items():
            before = reference['horizons'][hz]['panels'][key]
            report.setdefault('archives', {}).setdefault(hz, {})[key] = {
                field: before[field] for field in ('prices_sha256', 'archive_sha256')}
            for mode, scores in data.items():
                if scores['previous']['date_results'] != before[mode][comparator]['date_results']:
                    raise ValueError('Prior results changed')
    return report


def export(report, path):
    fields = ('eligible', 'calls', 'correct', 'accuracy_pct', 'coverage_pct', 'matched', 'changed',
              'same_stock_prior', 'false_buys', 'above_90_at_20')
    with path.open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['horizon', 'panel', 'mode', 'model', 'development_pick', 'dates', *fields,
                         *base.BASELINES, 'buy', 'sell', 'hold', 'missing'])
        for hz, block in report['horizons'].items():
            for key, data in {'development': block['development'], **block['panels']}.items():
                for mode, scores in data.items():
                    for name, s in scores.items():
                        writer.writerow([hz, key, mode, name, name == block['development_choice'],
                                         len(s['date_results']), *(s[k] for k in fields),
                                         *(s['same_call_correct'][k] for k in base.BASELINES),
                                         *(s['issued_by_action'].get(k, 0) for k in ('buy', 'sell', 'hold')), None])
            for name in RESERVED:
                counts = Counter()
                for scores in block['reserved'].values():
                    counts.update(scores[name])
                n, right, total = (counts[k] for k in ('calls', 'correct', 'eligible'))
                if n and total:
                    writer.writerow([hz, 'reserved', 'daily_fifth', name, None, len(block['reserved']),
                                     total, n, right, round(100*right/n, 2), round(100*n/total, 2), n,
                                     None, None, None, 5*n >= total and 10*right > 9*n, None,
                                     counts['always_buy'], counts['momentum'], None, None, None, None, counts['missing']])


if __name__ == '__main__':
    args = base.replay_parser(__doc__).parse_args()
    report = run(args)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    export(report, args.output.with_suffix('.csv'))
