"""Direct Buy suggestion ranking with causal date allocation and an ex-post feasibility audit."""
import csv
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from scripts import build_option_wings as wings
from scripts import replay_regime_specialists as previous
from scripts.replay_regime_specialists import base, spec

RANKERS = ('prior_buy', 'price_pairs', 'option_pairs')
BUDGETS = ('inherited', 'daily_fifth', 'adaptive')
PRICE_COUNT = 8


@dataclass(frozen=True)
class PairBatch:
    issue: date
    exit: date
    gram: np.ndarray
    mean: np.ndarray
    count: int


def pair_moments(x, hit):
    # Exact squared-loss moments of all same-date winner-minus-other pairs.
    a, b = x[hit], x[~hit]
    if not len(a) or not len(b):
        raise ValueError('Need examples of both outcomes')
    u, v = a.mean(axis=0), b.mean(axis=0)
    gram = a.T @ a / len(a) + b.T @ b / len(b) - np.outer(u, v) - np.outer(v, u)
    return gram, u - v


def fit(batches, month):
    rows = [b for b in batches if month - timedelta(days=1826) <= b.issue and b.exit < month]
    audit = dict(dates=len(rows), pairs=sum(b.count for b in rows),
                 latest_exit=max((b.exit.isoformat() for b in rows), default=None))
    if len(rows) < 24:
        return None, audit
    gram = np.mean([b.gram for b in rows], axis=0)
    target = np.mean([b.mean for b in rows], axis=0)
    coeff = [np.linalg.solve(gram[:n, :n] + np.eye(n), target[:n]) for n in (PRICE_COUNT, len(target))]
    return coeff, audit


def design(panel, i, columns, report):
    if i < 127:
        return None
    candidates = sorted(s for s in report if s in columns)
    indices = np.array([columns[s] for s in candidates], dtype=int)
    prices = panel.log_prices[i-127:i, indices]
    turnover = panel.turnover[i-20:i, indices]
    ok = np.isfinite(prices).all(axis=0) & np.isfinite(turnover).all(axis=0) & (turnover > 0).all(axis=0)
    if ok.sum() < 40:
        return None
    names = [s for s, valid in zip(candidates, ok) if valid]
    prices, turnover = prices[:, ok], turnover[:, ok]
    returns = np.diff(prices, axis=0)
    factors = [prices[-1] - prices[-1-k] for k in (5, 20, 63, 126)]
    factors.extend([returns[-20:].std(axis=0), returns.std(axis=0), prices[-1] - prices.max(axis=0),
                    np.log(np.median(turnover, axis=0))])
    x = np.column_stack([*factors, np.array([report[s] for s in names])])
    if x.shape[1] != PRICE_COUNT + len(wings.FIELDS) or not np.isfinite(x).all():
        raise ValueError('Unexpected option features')
    z = (x - x.mean(axis=0)) / np.maximum(x.std(axis=0), 1e-6)
    return names, indices[ok], np.clip(z, -3., 3.)


def pair_forecasts(panel, reports, extra, hz, wanted):
    horizon = base.HORIZONS[hz]
    columns = {s: j for j, s in enumerate(panel.symbols)}
    history, fits, outputs, models = [], {}, {}, {}
    for i, day in enumerate(panel.sessions):
        if i == 0:
            continue
        stamp = panel.sessions[i-1].isoformat()
        if stamp not in reports and stamp not in extra:
            continue
        original = stamp in reports
        raw = reports[stamp] if original else extra[stamp]
        section = design(panel, i, columns, raw['symbols'])
        if section is None:
            continue
        names, ids, x = section
        if day in wanted:
            month = day.replace(day=1)
            if month not in models:
                models[month], fits[month.isoformat()] = fit(history, month)
            if models[month] is not None:
                signals = []
                for w in models[month]:
                    raw_score = x[:, :len(w)] @ w
                    signals.append(np.clip(raw_score / max(.1, raw_score.std()), -2, 2))
                outputs[day] = dict(zip(names, np.column_stack(signals)))
        if original and i + horizon + 1 < len(panel.sessions):
            known, y = spec.label_matrix(panel, i, ids, horizon, base.HOLD_BAND_PCT[hz]/100)
            hit = y[:, base.BUY].astype(bool)
            if min(hit.sum(), (~hit).sum()) >= 5:
                gram, mean = pair_moments(x[known], hit)
                history.append(PairBatch(day, panel.sessions[i+horizon+1], gram, mean,
                                         int(hit.sum() * (~hit).sum())))
    return outputs, fits


@dataclass(frozen=True)
class Candidate:
    symbol: str
    actual: int
    old_action: int
    old_rank: float
    scores: dict
    covered: bool


def prepare(rows, hz, relative, models, pairs):
    groups = defaultdict(list)
    for r in rows:
        prior = r.prior.copy()
        adj = relative.get((r.day, r.symbol))
        if adj is not None:
            prior *= adj
            prior /= prior.sum()
        action = int(prior.argmax()) if adj is not None else r.action
        rank = r.score
        if hz == 'long_term':
            rank = base.classify(r, 'redecide', models[r.day.replace(day=1)]['redecide'])[1]
        scores = dict.fromkeys(RANKERS, float(prior[base.BUY]))
        signal = pairs.get(r.day, {}).get(r.symbol)
        if signal is not None:
            for key, value in zip(RANKERS[1:], signal, strict=True):
                scores[key] += .05 * float(value)
        groups[r.day].append(Candidate(r.symbol, r.actual, action, rank, scores, signal is not None))
    return groups


def adaptive_count(history, current, seen, issued):
    # No outcome is an input. The threshold is based on earlier, not current, score distributions.
    due = max(0, (seen + len(current) + 4)//5 - issued)
    if len(history) < 4:
        return due
    threshold = np.quantile(np.concatenate(history[-12:]), .8)
    confident = sum(value > threshold for value in current)
    return max(due, min((len(current)+1)//2, confident))


def summary(dates):
    counts = Counter()
    for item in dates.values():
        counts.update(item)
    n, good, total = counts['calls'], counts['correct'], counts['eligible']
    return dict(counts, dates=sum(v['calls'] > 0 for v in dates.values()),
                accuracy_pct=round(100*good/n, 2) if n else None, coverage_pct=round(100*n/total, 2) if total else None,
                needed=9*n//10+1, above_90_at_20=bool(n*5 >= total and 10*good > 9*n), by_date=dates)


def measure(groups, limits, ranker, budget, warm=()):
    history = list(warm)
    dates, seen, issued = {}, 0, 0
    for d, block in sorted(groups.items()):
        old = sorted(block, key=lambda r: (-r.old_rank, r.symbol))[:limits.get(d, 0)]
        if ranker == 'past_buys':
            picked = [r for r in old if r.old_action == base.BUY]
        else:
            values = [r.scores[ranker] for r in block]
            k = limits.get(d, 0)
            if budget == 'daily_fifth':
                k = (len(block)+4)//5
            elif budget == 'adaptive':
                k = adaptive_count(history, values, seen, issued)
            picked = sorted(block, key=lambda r: (-r.scores[ranker], r.symbol))[:k]
            history.append(values)
        available = sum(r.actual == base.BUY for r in block)
        seen += len(block)
        issued += len(picked)
        dates[d.isoformat()] = dict(eligible=len(block), calls=len(picked), available=available,
                                    correct=sum(r.actual == base.BUY for r in picked),
                                    downside=sum(r.actual == base.SELL for r in picked),
                                    covered=sum(r.covered for r in picked), ceiling=min(available, len(picked)))
    return summary(dates)


def audit(rows, ranking, hz, relative, models, pairs, warm_rows):
    days = prepare(rows, hz, relative, models, pairs)
    eligible = {d: ranking[d] for d in days}
    limits = Counter(r.case.issued_on for r, _ in base.retain_with_floor(eligible, 'raw'))
    earlier = prepare(warm_rows, hz, relative, models, pairs)
    if earlier and days and max(earlier) >= min(days):
        raise ValueError('Invalid timing history')
    results = {'past_buys': measure(days, limits, 'past_buys', 'inherited')}
    for ranker in RANKERS:
        history = [[r.scores[ranker] for r in block] for _, block in sorted(earlier.items())]
        for budget in BUDGETS:
            results[ranker + '/' + budget] = measure(days, limits, ranker, budget, history)
    return results


def evaluate(hz, panel, panels, rankings, models, relative, reports, extra):
    wanted = {r.day for rows in panels.values() for r in rows}
    pairs, fits = pair_forecasts(panel, reports, extra, hz, wanted)
    dev = audit([r for r in panels['primary'] if r.exit < base.FINAL_FROM], rankings['primary'],
                hz, relative, models, pairs, [])
    candidates = [k for k, v in dev.items() if k != 'past_buys' and v['calls'] and 5*v['calls'] >= v['eligible']]
    pick = max(candidates, key=lambda k: Fraction(dev[k]['correct'], dev[k]['calls']))
    results = {}
    for key, rows in panels.items():
        results[key] = audit([r for r in rows if r.day >= base.CUTOFF[key]], rankings[key], hz, relative,
                             models, pairs, [r for r in rows if r.day < base.CUTOFF[key]])
    return dict(choice=pick, development=dev, panels=results, fits=fits)


def confirm(panel, tape, hz, archives, peers, held):
    """Fresh dates for prior Buy ranking. No derivatives, outcome or stock selection tuning here."""
    panels = {}
    for key, (_, archive) in archives.items():
        cases, stored, _ = archive[hz]
        source = base.selector_forecasts(cases, stored, hz)
        panels[key] = [(case, votes, peers[hz].get((case.symbol, case.issued_on))) for case, votes in source]
    # The original tilt needs only the class scores. The old ranking terms do not enter this test.
    examples = {key: [base.make_example(case, votes, hz, peer, None, None, None) for case, votes, peer in rows]
                for key, rows in panels.items()}
    predictions, _, _ = previous.forecast(panel, tape, hz, examples, held)
    relative = {k: v[2] for k, v in predictions.items()}
    checks = {}
    for key, rows in examples.items():
        groups = defaultdict(list)
        for r in rows:
            scores = r.prior.copy()
            if (r.day, r.symbol) in relative:
                scores *= relative[r.day, r.symbol]
                scores /= scores.sum()
            groups[r.day].append(Candidate(r.symbol, r.actual, r.action, r.score,
                                           {'prior_buy': float(scores[base.BUY])}, False))
        warm = [[r.scores['prior_buy'] for r in groups[d]] for d in sorted(groups) if d < base.FINAL_FROM]
        test = {d: rows for d, rows in groups.items() if d >= base.FINAL_FROM}
        checks[key] = {'prior_buy/' + mode: measure(test, {}, 'prior_buy', mode, warm)
                       for mode in ('daily_fifth', 'adaptive')}
    return checks


def extra_calendars(panel, tape, paths):
    archives = {key: base.archived_panel(*pair) for key, pair in paths.items()}
    wanted = defaultdict(set)
    for _, archive in archives.values():
        for cases, _, _ in archive.values():
            for symbol, day in cases:
                wanted[day].add(symbol)
    peers, _ = base.build_forecasts(panel, wanted)
    held = np.array([spec.reserved(s) for s in panel.symbols])
    return {hz: confirm(panel, tape, hz, archives, peers, held) for hz in base.HORIZONS}


def block_lift(candidate, control):
    """Descriptive paired difference in hit rate, resampling adjacent pairs of issue dates."""
    dates = sorted(candidate['by_date'])
    if dates != sorted(control['by_date']):
        raise ValueError('Calendars differ')
    if len(dates) < 6 or not candidate['calls'] or not control['calls']:
        return None
    rng = np.random.default_rng(41)
    starts = rng.integers(len(dates), size=(5000, (len(dates)+1)//2))
    idx = ((starts[:, :, None] + np.arange(2)) % len(dates)).reshape(len(starts), -1)[:, :len(dates)]
    rates = []
    for s in (candidate, control):
        values = np.array([[s['by_date'][d][k] for k in ('correct', 'calls')] for d in dates])
        num, den = values[idx].sum(axis=1).T
        rates.append(np.divide(num, den, out=np.full(len(idx), np.nan), where=den > 0))
    delta = 100*(rates[0] - rates[1])
    return np.nanquantile(delta, [.025, .975]).round(2).tolist()


def validate(report, archive):
    with archive.open(newline='') as f:
        expected = {(r['horizon'], r['panel']): r for r in csv.DictReader(f)
                    if r['model'] == 'tilt' and r['mode'] == 'prior_floor'}
    for hz, block in report.items():
        used = set()
        for key, results in block['panels'].items():
            prior = results['past_buys']
            ref = expected[hz, key]
            if prior['calls'] != int(ref['buy']) or prior['correct'] != prior['calls'] - int(ref['false_buys']):
                raise ValueError(f'Previous Buy results differ for {hz} {key}')
            if key in ('primary', 'shifted'):
                used.update(prior['by_date'])
        for sample in block['confirmation'].values():
            dates = set(sample['prior_buy/adaptive']['by_date'])
            if not dates or dates & used:
                raise ValueError('Expected distinct comparison dates')
            used.update(dates)
        sets = {**block['panels'], **block['confirmation'], 'development': block['development']}
        for results in sets.values():
            anchor = results.get('past_buys', results['prior_buy/daily_fifth'])
            for name, entry in results.items():
                if entry['correct'] > entry['ceiling'] or entry['ceiling'] > entry['calls']:
                    raise ValueError('Inconsistent selection counts')
                if name.endswith('/adaptive') and entry['calls'] * 5 < entry['eligible']:
                    raise ValueError('Adaptive coverage fell below 20%')
                if entry is not anchor:
                    entry['lift_interval_pp'] = block_lift(entry, anchor)


def check_inputs(path, old):
    payload = json.loads(path.read_text())
    base_inputs = json.loads(old.read_text())['files']
    if payload['fields'] != list(wings.FIELDS) or (
            {k: v['sha256'] for k, v in payload['files'].items()} != {k: v['sha256'] for k, v in base_inputs.items()}):
        raise ValueError('Option sources do not match the prior archive')
    return payload['files']


def run(args):
    files = sorted(args.nse.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    regular = check_inputs(args.wings, args.stock)
    offset = check_inputs(args.offset_wings, args.extra)
    report = {}
    tape = None

    def collect(hz, panels, rankings, models, panel):
        nonlocal tape
        if tape is None:
            tape = spec.tape_inputs(panel, files)
        held = np.array([spec.reserved(s) for s in panel.symbols])
        raw, _, _ = previous.forecast(panel, tape, hz, panels, held)
        relative = {key: v[2] for key, v in raw.items()}
        report[hz] = evaluate(hz, panel, panels, rankings, models, relative, regular, offset)
        if len(report) == len(base.HORIZONS):
            paths = {key: (args.primary[0], getattr(args, key)) for key in ('extra07', 'extra24')}
            for horizon, data in extra_calendars(panel, tape, paths).items():
                report[horizon]['confirmation'] = data

    base.run(args, observer=collect)
    validate(report, ROOT/'docs/regime-specialists-results.csv')
    return report


def export(report, path):
    fields = ('eligible', 'calls', 'correct', 'accuracy_pct', 'coverage_pct', 'downside', 'dates', 'available',
              'ceiling', 'needed', 'above_90_at_20')
    with path.open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['horizon', 'panel', 'method', 'development_pick', *fields, 'option_matches',
                         'lift_lower_pp', 'lift_upper_pp'])
        for hz, b in report.items():
            for key, data in {'development': b['development'], **b['panels'], **b['confirmation']}.items():
                for name, r in data.items():
                    interval = r.get('lift_interval_pp') or [None, None]
                    writer.writerow([hz, key, name, name == b['choice'], *(r[k] for k in fields),
                                     r['covered'] if name.startswith('option_pairs/') else None, *interval])


if __name__ == '__main__':
    parser = base.replay_parser(__doc__)
    for option in ('wings', 'offset-wings', 'extra07', 'extra24'):
        parser.add_argument('--' + option, type=Path, required=True)
    args = parser.parse_args()
    output = run(args)
    args.output.write_text(json.dumps(output, allow_nan=False, indent=2) + '\n')
    export(output, args.output.with_suffix('.csv'))
