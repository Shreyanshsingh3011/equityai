"""Compare company news overlays on identical archived calls, without changing the trial."""
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from scripts import replay_error_filter as base
from scripts.company_news import ARTICLES, REVISION, SENTIMENT, news_block, read_days, read_headlines
from scripts.replay_positioning import label_matrix

ARMS = ('previous', 'tone', 'with_results', 'profit_direction')
TONE = [0, 1, 2, 5, 6, 7]
ALL = list(range(10))
FOLLOW_UP = 'buy_review'


def buy_features(r):
    return np.r_[r.prior, r.core, r.intraday is not None,
                 np.zeros(14) if r.intraday is None else r.intraday]


def fit_buys(pool, month):
    # Fit on past Buy decisions only, including names below the issuance threshold.
    rows = [r for r in pool if r.action == base.BUY and month - timedelta(days=1826) <= r.day
            and r.exit < month]
    counts = Counter(r.day for r in rows)
    audit = dict(dates=len(counts), calls=len(rows), latest_exit=max((r.exit.isoformat() for r in rows), default=None))
    if len(counts) < 12 or len(rows) < 200:
        return None, audit
    weights = np.array([1 / (counts[r.day] * len(counts)) for r in rows])
    x = np.stack([buy_features(r) for r in rows])
    y = np.eye(3)[[r.actual for r in rows]]
    center, prior = weights @ x, weights @ y
    scale = np.maximum(.1, np.sqrt(weights @ ((x - center)**2)))
    x = np.clip((x - center) / scale, -3, 3)
    xt = x.T * weights
    coef = np.linalg.solve(xt @ x + np.eye(x.shape[1]), xt @ (y - prior))
    return (center, scale, prior, coef), audit


def review_buy(r, model):
    if model is None or r.action != base.BUY:
        return r.action
    center, scale, prior, coef = model
    scores = prior + np.clip((buy_features(r) - center) / scale, -3, 3) @ coef
    best = int(scores.argmax())
    return best if scores[best] > scores[base.BUY] + .05 else base.BUY


def history(panel, data, hz, wanted):
    window = base.HORIZONS[hz]
    columns = {s: i for i, s in enumerate(panel.symbols)}
    features, history = {}, []
    for i, day in enumerate(panel.sessions):
        if i < 64 or (i % 5 and day not in wanted):
            continue
        block = news_block(data, day)
        if not block:
            continue
        if day in wanted:
            features[day] = block
        exit_i = i + 1 + window
        if i % 5 or exit_i >= len(panel.sessions):
            continue
        names = [s for s in block if s in columns]
        ids = [columns[s] for s in names]
        prices = panel.log_prices[i-64:i, ids]
        valid = np.isfinite(prices).all(axis=0)
        labels, y = label_matrix(panel, i, ids, window, base.HOLD_BAND_PCT[hz] / 100)
        if (valid & labels).sum() < 20:
            continue
        controls = np.column_stack([*((prices[-1] - prices[-1-n]) for n in (5, 20, 63)),
                                    np.diff(prices, axis=0).std(axis=0)])
        x = np.column_stack([controls, np.stack([block[s] for s in names])])[valid & labels]
        y = y[valid[labels]]
        history.append((day, panel.sessions[exit_i], x - x.mean(axis=0), y - y.mean(axis=0)))
    return features, history


def fit(history, month):
    rows = [r for r in history if month - timedelta(days=1826) <= r[0] and r[1] < month]
    info = {'days': len(rows), 'latest_exit': max((r[1].isoformat() for r in rows), default=None)}
    models = {}
    if len(rows) >= 52:
        weights = np.concatenate([np.full(len(x), 1 / (len(x) * len(rows))) for _, _, x, _ in rows])
        x = np.vstack([r[2] for r in rows])
        y = np.vstack([r[3] for r in rows])
        scale = np.maximum(.0001, np.sqrt(weights @ (x*x)))
        for name, cols in [('tone', TONE), ('with_results', ALL)]:
            use = [0, 1, 2, 3] + [4 + i for i in cols]
            z = np.clip(x[:, use] / scale[use], -4, 4)
            xt = z.T * weights
            coef = np.linalg.solve(xt @ z + np.eye(len(use)), xt @ y)
            models[name] = (cols, scale[use][4:], coef[4:])
    return models, info


def adjustments(vector, center, models):
    if vector is None or vector[0] + vector[5] == 0:
        return {}
    return {name: np.clip(np.clip((vector[cols] - center[cols]) / scale, -4, 4) @ coef, -.15, .15)
            for name, (cols, scale, coef) in models.items()}


def decisions(r, vector, center, models):
    calls = dict.fromkeys(ARMS, r.action)
    if vector is None:
        return calls
    for name, delta in adjustments(vector, center, models).items():
        calls[name] = int((r.prior + delta).argmax())
    if vector[3]:
        calls['profit_direction'] = base.BUY if vector[3] > 0 else base.SELL
    return calls


def diagnose(items, name, s):
    wins = losses = switches = news_errors = recent = supported = has_results = 0
    for _, variants, _, actual, news, event in items:
        before, after = variants['previous'][0], variants[name][0]
        wins += int(before != actual and after == actual)
        losses += int(before == actual and after != actual)
        switches += int(before != after)
        news_errors += int((news or event) and before != actual)
        supported += int(news)
        has_results += int(event)
        recent += int(news or event)
    n = len(items)
    assert n == s['calls']
    need = n * 9 // 10 + 1
    outcomes = Counter(base.ACTIONS[v[3]] for v in items if v[1]['previous'][0] == base.BUY)
    return dict(s, prior_buy_hits=outcomes['buy'], prior_buy_sells=outcomes['sell'],
                prior_buy_holds=outcomes['hold'], changed=switches, repaired=wins, broken=losses, with_direct=supported,
                with_result=has_results, with_either=recent, exposed_errors=news_errors,
                target_hits=need, above_90_at_20=bool(5*n >= s['eligible'] and s['correct'] >= need))


def rerank(days, selected, name, eligible):
    # Compare two sets of equal cardinality on each day. Count hits among additions and removals.
    chosen = {}
    entered = removed = replacements = 0
    for day, prior in selected.items():
        current = sorted(days[day], key=lambda v: (-v[1][name][1], v[0]))[:len(prior)]
        chosen[day] = [v[:4] for v in current]
        old = {v[0]: v[1]['previous'][0] == v[3] for v in prior}
        new = {v[0]: v[1][name][0] == v[3] for v in current}
        replacements += len(new.keys() - old.keys())
        entered += sum(new[k] for k in new.keys() - old.keys())
        removed += sum(old[k] for k in old.keys() - new.keys())
    score = base.summarize(chosen, name, full=True, eligible=eligible)
    n = score['calls']
    return dict(score, replaced=replacements, added_hits=entered, removed_hits=removed,
                above_90_at_20=bool(n * 5 >= eligible and score['correct'] * 10 > 9 * n))


def audit(rows, ranking, prior, hz, features, centers, models, buy_models):
    days = defaultdict(list)
    for r in rows:
        month = r.day.replace(day=1)
        score = r.score
        if hz == 'long_term':
            score = base.classify(r, 'redecide', prior[month]['redecide'])[1]
        vector = features.get(r.day, {}).get(r.symbol)
        actions = decisions(r, vector, centers.get(r.day), models[month])
        actions[FOLLOW_UP] = review_buy(r, buy_models[month])
        variants = {k: (a, score) for k, a in actions.items()}
        delta = adjustments(vector, centers.get(r.day), models[month])
        for key in ('tone', 'with_results'):
            change = float(delta[key][r.action]) if key in delta else 0.
            variants['rank_' + key] = (r.action, score + change)
        news = vector is not None and vector[0] + vector[5] > 0
        event = vector is not None and vector[4] + vector[9] > 0
        days[r.day].append((r.symbol, variants, r.controls, r.actual, news, event))
    ranked = {d: ranking[d] for d in days}
    budget = Counter(r.case.issued_on for r, _ in base.retain_with_floor(ranked, 'raw'))
    frozen = {(r.case.issued_on, r.case.symbol) for r, _ in base.retain(ranked, 'reliability', None)}
    report = {}
    for mode in base.MODES:
        selected = {}
        for day, values in days.items():
            ordered = sorted(values, key=lambda v: (-v[1]['previous'][1], v[0]))
            if mode == 'original_strict':
                ordered = [v for v in ordered if (day, v[0]) in frozen]
            elif mode == 'prior_floor':
                ordered = ordered[:budget[day]]
            elif mode == 'daily_fifth':
                ordered = ordered[:(len(values)+4)//5]
            selected[day] = ordered
        items = [r for group in selected.values() for r in group]
        plain = {d: [r[:4] for r in group] for d, group in selected.items()}
        report[mode] = {}
        for name in (*ARMS, FOLLOW_UP):
            score = base.summarize(plain, name, full=True, eligible=len(rows))
            summary = diagnose(items, name, score)
            assert score['correct'] == report[mode].get('previous', score)['correct'] + summary['repaired'] - summary['broken']
            report[mode][name] = summary
        if mode in ('prior_floor', 'daily_fifth'):
            for name in ('rank_tone', 'rank_with_results'):
                s = rerank(days, selected, name, len(rows))
                assert s['correct'] == report[mode]['previous']['correct'] + s['added_hits'] - s['removed_hits']
                report[mode][name] = s
    return report


def evaluate(hz, panels, rankings, prior, panel, data):
    wanted = {r.day for group in panels.values() for r in group}
    features, train = history(panel, data, hz, wanted)
    centers = {d: np.mean(list(block.values()), axis=0) for d, block in features.items()}
    months = sorted({d.replace(day=1) for d in wanted})
    pool = base.training_pool(panels)
    models, fits, buy_models = {}, {}, {}
    for month in months:
        models[month], fits[month.isoformat()] = fit(train, month)
        buy_models[month], fits[month.isoformat()][FOLLOW_UP] = fit_buys(pool, month)

    def compare(key, rows):
        return audit(rows, rankings[key], prior, hz, features, centers, models, buy_models)

    dev = compare('primary', [r for r in panels['primary'] if r.exit < base.FINAL_FROM])
    pick = max(ARMS, key=lambda k: dev['prior_floor'][k]['correct'])
    tests = {key: compare(key, [r for r in rows if r.day >= base.CUTOFF[key]]) for key, rows in panels.items()}
    return dict(development=dev, development_choice=pick, panels=tests, fits=fits)


def export(report, path):
    fields = ('eligible', 'calls', 'correct', 'accuracy_pct', 'coverage_pct', 'with_direct', 'with_result',
              'with_either', 'exposed_errors', 'changed', 'repaired', 'broken', 'target_hits', 'replaced', 'added_hits', 'removed_hits', 'prior_buy_hits', 'prior_buy_sells',
              'prior_buy_holds', 'above_90_at_20')
    with path.open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['horizon', 'panel', 'mode', 'model', 'development_pick', 'dates', *fields, *base.BASELINES])
        for hz, block in report['horizons'].items():
            for key, data in {'development': block['development'], **block['panels']}.items():
                for mode, scores in data.items():
                    for name, s in scores.items():
                        writer.writerow([hz, key, mode, name, name == block['development_choice'],
                                         len(s['date_results']), *(s.get(k) for k in fields),
                                         *(s['same_call_correct'][k] for k in base.BASELINES)])


def run(args):
    if base.file_digest(args.news) != SENTIMENT or base.file_digest(args.articles) != ARTICLES:
        raise ValueError('Unexpected news archive revision')
    events = read_headlines(args.articles)
    data = read_days(args.news, events)
    report = dict(revision=REVISION, sentiment=SENTIMENT, articles=ARTICLES, event_days=len(events), horizons={})

    def capture(hz, panels, rankings, prior, panel):
        report['horizons'][hz] = evaluate(hz, panels, rankings, prior, panel, data)

    reference = base.run(args, observer=capture)
    report['inputs'] = reference['inputs']
    for hz, block in report['horizons'].items():
        comparator = 'previous' if hz == 'swing' else 'select_only'
        for key, data in block['panels'].items():
            for mode, variants in data.items():
                before = reference['horizons'][hz]['panels'][key][mode][comparator]
                if variants['previous']['date_results'] != before['date_results']:
                    raise ValueError('Prior replay mismatch')
    return report


if __name__ == '__main__':
    parser = base.replay_parser(__doc__)
    for key in ('news', 'articles'):
        parser.add_argument('--' + key, type=Path, required=True)
    args = parser.parse_args()
    report = run(args)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    export(report, args.output.with_suffix('.csv'))
