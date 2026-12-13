"""Does lagged large-trade information improve archived EquityAI decisions on identical names?"""

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from scripts import disclosed_trades as trades
from scripts import replay_regime_specialists as previous
from scripts.replay_regime_specialists import base, spec

ARMS = ('tilt', 'fund_update', 'all_update', 'fund_direction', 'fund_guard')


def decide(row, relative, evidence):
    scores = row.prior * relative if relative is not None else row.prior
    prior = int(scores.argmax()) if relative is not None else row.action
    actions = dict.fromkeys(ARMS, prior)
    if evidence is None:
        return actions
    all_accounts, fund = evidence
    for name, flow in (('fund_update', fund), ('all_update', all_accounts)):
        if flow:
            adjusted = scores / scores.sum()
            adjusted[base.BUY] += .08 * flow
            adjusted[base.SELL] -= .08 * flow
            actions[name] = int(adjusted.argmax())
    if fund is not None and abs(fund) >= .5:
        direction = base.BUY if fund > 0 else base.SELL
        actions['fund_direction'] = direction
        if prior != direction and prior != base.HOLD:
            actions['fund_guard'] = base.HOLD
    return actions


def summarize(rows, eligible, name):
    counts = Counter()
    daily = defaultdict(Counter)
    matrix = np.zeros((3, 3), dtype=int)
    for row, _, actions, flow in rows:
        before, after = actions['tilt'], actions[name]
        actual = row.actual
        matrix[after, actual] += 1
        daily[row.day.isoformat()].update(calls=1, correct=int(after == actual), previous=int(before == actual))
        any_trade = flow is not None and flow[0] is not None
        fund = flow is not None and flow[1] is not None
        counts.update(covered=int(flow is not None), with_trades=int(any_trade), with_fund=int(fund),
                      errors_with_trades=int(any_trade and before != actual), errors_with_fund=int(fund and before != actual),
                      changed=int(before != after), repaired=int(before != actual and after == actual),
                      broken=int(before == actual and after != actual), always_buy=int(actual == base.BUY),
                      momentum=int(row.controls['momentum'] == actual))
    n, hits = len(rows), int(matrix.trace())
    return dict(counts, calls=n, correct=hits, eligible=eligible, dates=len(daily),
                coverage_pct=round(100*n/eligible, 2) if eligible else None,
                accuracy_pct=round(100*hits/n, 2) if n else None,
                above_90_at_20=bool(n * 5 >= eligible and hits * 10 > n * 9), matrix=matrix.tolist(),
                date_results=dict(daily))


def rerank(block, limit):
    def order(item):
        r, score, actions, flow = item
        imbalance = flow[0] if flow is not None and flow[0] is not None else 0.
        direction = int(actions['tilt'] == base.BUY) - int(actions['tilt'] == base.SELL)
        return -(score + .08 * direction * imbalance), r.symbol
    return sorted(block, key=order)[:limit]


def compare(rows, ranking, models, hz, relative, flows, sessions, index):
    days = defaultdict(list)
    for r in rows:
        score = r.score
        if hz == 'long_term':
            score = base.classify(r, 'redecide', models[r.day.replace(day=1)]['redecide'])[1]
        evidence = trades.signal(flows, sessions, index.get(r.day, 0), r.symbol, base.HORIZONS[hz])
        actions = decide(r, relative.get((r.day, r.symbol)), evidence)
        days[r.day].append((r, score, actions, evidence))
    ranked = {d: ranking[d] for d in days}
    budget = Counter(r.case.issued_on for r, _ in base.retain_with_floor(ranked, 'raw'))
    strict = {(r.case.issued_on, r.case.symbol) for r, _ in base.retain(ranked, 'reliability', None)}
    selected = {mode: [] for mode in base.MODES}
    swapped = {'prior_floor': [], 'daily_fifth': []}
    for d, block in sorted(days.items()):
        ordered = sorted(block, key=lambda v: (-v[1], v[0].symbol))
        selected['prior_floor'].extend(ordered[:budget[d]])
        selected['daily_fifth'].extend(ordered[:(len(ordered) + 4)//5])
        selected['all'].extend(ordered)
        selected['original_strict'].extend(v for v in ordered if (d, v[0].symbol) in strict)
        swapped['prior_floor'].extend(rerank(block, budget[d]))
        swapped['daily_fifth'].extend(rerank(block, (len(block) + 4)//5))
    report = {mode: {arm: summarize(sample, len(rows), arm) for arm in ARMS} for mode, sample in selected.items()}
    for mode, sample in swapped.items():
        def hits(items):
            return {(r.day, r.symbol): int(r.actual == actions['tilt']) for r, _, actions, _ in items}
        old, new = hits(selected[mode]), hits(sample)
        if len(old) != len(new) or len(new) != len(sample):
            raise ValueError('Duplicate or unmatched forecasts')
        s = summarize(sample, len(rows), 'tilt')
        s.update(replaced=len(new.keys() - old.keys()), added_hits=sum(new[k] for k in new.keys() - old.keys()),
                 removed_hits=sum(old[k] for k in old.keys() - new.keys()))
        for field in ('changed', 'repaired', 'broken'):
            del s[field]
        report[mode]['rerank'] = s
    return report


def evaluate(hz, panels, rankings, models, panel, relative, flows):
    index = {d: i for i, d in enumerate(panel.sessions)}
    result = {}
    for key, rows in panels.items():
        test = [r for r in rows if r.day >= base.CUTOFF[key]]
        result[key] = compare(test, rankings[key], models, hz, relative, flows, panel.sessions, index)
    return result


def verify(report, reference):
    count = 0
    with reference.open(newline='') as f:
        for r in csv.DictReader(f):
            if r['model'] != 'tilt' or r['panel'] not in base.CUTOFF:
                continue
            block = report['horizons'][r['horizon']][r['panel']][r['mode']]
            old = block['tilt']
            for key in ('eligible', 'calls', 'correct', 'dates', 'always_buy', 'momentum'):
                if old[key] != int(r[key]):
                    raise ValueError(f"Prior mismatch {r['horizon']} {r['panel']} {r['mode']} {key}")
            for s in block.values():
                if {d: v['calls'] for d, v in s['date_results'].items()} != {
                        d: v['calls'] for d, v in old['date_results'].items()}:
                    raise ValueError('Changed daily call budget')
                improvement = s.get('repaired', 0) - s.get('broken', 0) + s.get('added_hits', 0) - s.get('removed_hits', 0)
                if s['correct'] != old['correct'] + improvement:
                    raise ValueError('Inconsistent paired changes')
            count += 1
    if count != len(base.CUTOFF) * len(base.MODES) * len(base.HORIZONS):
        raise ValueError('Incomplete comparison')
    return count


def event_study(panel, flows, hz):
    """Check fund direction two sessions after disclosure, separately from the scheduled forecasts."""
    window = base.HORIZONS[hz]
    indices = {d: i for i, d in enumerate(panel.sessions)}
    columns = {s: j for j, s in enumerate(panel.symbols)}
    next_issue = {}
    result = {side: Counter() for side in ('buy', 'sell')}
    for (day, symbol), (_, _, net, gross) in sorted(flows.items()):
        if not gross or abs(net) * 2 < gross or symbol not in columns or day not in indices:
            continue
        i = indices[day] + 2
        if i + window + 1 >= len(panel.sessions) or i < next_issue.get(symbol, 0):
            continue
        if panel.sessions[i] < base.FINAL_FROM:
            continue
        j = columns[symbol]
        prices = panel.log_prices[:, j]
        if not np.isfinite(prices[i-window-1:i]).all():
            continue
        # The next signal for this stock must start after the current exit, even if it is missing.
        next_issue[symbol] = i + window + 2
        side = 'buy' if net > 0 else 'sell'
        tally = result[side]
        tally['calls'] += 1
        change = prices[i+window+1] - prices[i+1]
        if not np.isfinite(change):
            tally['missing'] += 1
            continue
        band = base.HOLD_BAND_PCT[hz] / 100
        actual = base.outcome_label(np.expm1(change), band)
        momentum = base.outcome_label(np.expm1(prices[i-1] - prices[i-window-1]), band)
        tally.update(correct=int(side == actual), always_buy=int(actual == 'buy'),
                     always_hold=int(actual == 'hold'), momentum=int(momentum == actual))
    return result


def run(args):
    files = sorted(args.nse.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    report = dict(policy='disclosed-trades-v1', horizons={}, archive=trades.ARCHIVE, bulk_reference=trades.REFERENCE)
    flows = tape = None

    def observe(hz, panels, rankings, models, panel):
        nonlocal flows, tape
        if flows is None:
            flows, report['validation'] = trades.build(args.deals, args.crosscheck, files, panel.sessions)
            tape = spec.tape_inputs(panel, files)
        held = np.array([spec.reserved(s) for s in panel.symbols])
        predictions, _, _ = previous.forecast(panel, tape, hz, panels, held)
        relative = {key: value[2] for key, value in predictions.items()}
        report.setdefault('events', {})[hz] = event_study(panel, flows, hz)
        report['horizons'][hz] = evaluate(hz, panels, rankings, models, panel, relative, flows)

    prior = base.run(args, observer=observe)
    report['inputs'] = prior['inputs']
    report['verified'] = verify(report, ROOT / 'docs/regime-specialists-results.csv')
    return report


def export(report, path):
    fields = ('eligible', 'calls', 'dates', 'correct', 'accuracy_pct', 'coverage_pct', 'covered',
              'with_trades', 'with_fund', 'errors_with_trades', 'errors_with_fund', 'changed', 'repaired',
              'broken', 'replaced', 'added_hits', 'removed_hits', 'always_buy', 'momentum', 'above_90_at_20')
    with path.open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['horizon', 'panel', 'mode', 'model', *fields])
        for hz, panels in report['horizons'].items():
            for key, modes in panels.items():
                for mode, arms in modes.items():
                    for name, s in arms.items():
                        writer.writerow([hz, key, mode, name, *(s.get(field) for field in fields)])


if __name__ == '__main__':
    parser = base.replay_parser(__doc__)
    parser.add_argument('--deals', required=True, type=Path)
    parser.add_argument('--crosscheck', required=True, type=Path)
    args = parser.parse_args()
    report = run(args)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    export(report, args.output.with_suffix('.csv'))
