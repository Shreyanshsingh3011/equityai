"""Compare rolling error filters on earlier stock decisions, with an offset-calendar replication."""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label
from alpha.signal_parameter_model import ACTIONS
from scripts.build_minute_sessions import FIELDS, REVISION
from scripts.build_positioning_inputs import STOCK, read_market
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_liquidity_pool import archived_panel, load_panel, selector_forecasts
from scripts.replay_market_accuracy import HORIZONS
from scripts.replay_peer_ranking import BASELINES, CUTOFFS, build_forecasts, normalize, paired_budget, summarize
from scripts.replay_positioning import build_data, fit, peer_scores, stock_design
from scripts.replay_selective_reliability import forecast_rows, make_cases, retain, retain_with_floor
from scripts.train_stock_factors import FINAL_FROM

CUTOFF = {**CUTOFFS, 'shifted': FINAL_FROM}
TRAIN_PANELS = ('earlier', 'bridge', 'primary', 'next100')
VARIANTS = ('previous', 'disagreement', 'minutes', 'joint', 'redecide')
FOLLOW_UP = 'select_only'
MODES = ('prior_floor', 'daily_fifth', 'all', 'original_strict')
FEATURES = ('relative_return_rank_5', 'relative_return_rank_20', 'relative_return_rank_63',
            'risk_rank', 'volatility_change', 'drawdown_63', 'range_position_20')
BUY, SELL, HOLD = (ACTIONS.index(a) for a in ('buy', 'sell', 'hold'))


@dataclass(frozen=True)
class Example:
    day: date
    exit: date
    symbol: str
    actual: int
    controls: dict
    action: int
    score: float
    prior: np.ndarray
    core: np.ndarray
    intraday: np.ndarray | None


def minute_inputs(history, sessions, index):
    # The latest permissible bar is yesterday's last trade. Never carry stale data forward.
    if index < 20 or sessions[index - 1] not in history:
        return None
    days = sessions[index - 20:index]
    if sum(d in history for d in days) < 16 or sum(d in history for d in days[-5:]) < 4:
        return None
    block = np.asarray([history[d] for d in days if d in history])
    if block.shape[1] != len(FIELDS) or not np.isfinite(block).all():
        raise ValueError('Invalid session features')
    risk = np.maximum(block[:, 4], .003)
    ratios = np.column_stack([block[:, :3] / risk[:, None], (block[:, 3] - .2) * 4,
                              np.log(risk / .015), block[:, 5] / risk * 4])
    ratios = np.clip(ratios, -3, 3)
    recent = np.asarray([d in days[-5:] for d in days if d in history])
    return np.r_[ratios[recent].mean(axis=0), ratios.mean(axis=0),
                 np.mean(ratios[:, 0] * ratios[:, 2]), np.mean(ratios[:, 2] * ratios[:, 3])]


def make_example(case, source, hz, peer, specific, model, bars):
    action, score = peer_scores(source, peer, hz, specific, model)['peer_plus_stock']
    anchor = source['selector']
    if peer is not None and hz == 'long_term':
        anchor = (anchor + normalize(peer[0] + peer[1])) / 2
    vote = np.stack([source[k] for k in ('two_stage', 'return_distribution', 'settled_frequency', 'momentum')])
    core = np.r_[action == SELL, action == HOLD, 3 * (score - .45), 3 * (score - anchor[action]),
                 2 * (vote[:, action] - anchor[action]), vote.argmax(axis=1) == action,
                 [case.factors[k] for k in FEATURES]]
    actual = ACTIONS.index(outcome_label(case.stock_return, HOLD_BAND_PCT[hz] / 100))
    return Example(case.issued_on, case.settled_on, case.symbol, actual,
                   {k: int(source[k].argmax()) for k in BASELINES}, action, score, anchor, core, bars)


def training_pool(panels):
    # Use a single observation per issue and symbol. No offset-calendar or secondary labels.
    unique = {}
    for key in TRAIN_PANELS:
        for r in panels[key]:
            if r.day < CUTOFF[key] and key in ('earlier', 'bridge'):
                continue
            unique.setdefault((r.day, r.symbol), r)
    return list(unique.values())


def design(row, kind):
    if kind == 'redecide':
        return np.r_[row.core, row.intraday]
    sign = int(row.action == BUY) - int(row.action == SELL)
    if kind == 'disagreement':
        return row.core
    signals = np.r_[row.intraday, sign * row.intraday]
    return signals if kind == 'minutes' else np.r_[row.core, signals]


def fit_error(pool, month, kind):
    eligible = [r for r in pool if month - timedelta(days=1826) <= r.day and r.exit < month
                and (kind == 'disagreement' or r.intraday is not None)]
    counts = Counter(r.day for r in eligible)
    audit = {'examples': len(eligible), 'dates': len(counts),
             'latest_exit': max((r.exit.isoformat() for r in eligible), default=None)}
    if len(counts) < 8 or len(eligible) < 150:
        return None, audit
    x = np.stack([design(r, kind) for r in eligible])
    if kind == 'redecide':
        y = np.eye(3)[[r.actual for r in eligible]] - np.stack([r.prior for r in eligible])
    else:
        y = np.array([int(r.actual == r.action) - r.score for r in eligible])[:, None]
    # Remove common date shocks from the response. Only settled history enters this step.
    days = defaultdict(list)
    for i, r in enumerate(eligible):
        days[r.day].append(i)
    for ids in days.values():
        y[ids] -= y[ids].mean(axis=0)
    weights = np.array([1 / counts[r.day] for r in eligible])
    center = np.average(x, axis=0, weights=weights)
    scale = np.maximum(.1, np.sqrt(np.average((x - center)**2, axis=0, weights=weights)))
    x = np.clip((x - center) / scale, -3, 3)
    xt = x.T * (weights / weights.sum())
    coeff = np.linalg.solve(xt @ x + 2 * np.eye(x.shape[1]), xt @ y)
    return (center, scale, coeff), audit


def classify(r, kind, model):
    if model is None or (r.intraday is None and kind != 'disagreement'):
        return r.action, r.score
    center, scale, coeff = model
    delta = np.clip(np.clip((design(r, kind) - center) / scale, -3, 3) @ coeff, -.12, .12)
    if kind != 'redecide':
        return r.action, r.score + float(delta[0])
    adjusted = r.prior + delta
    best = int(adjusted.argmax())
    if adjusted[best] - adjusted[r.action] < .05:
        best = r.action
    return best, r.score + float(adjusted[best] - r.prior[r.action])


def audit(rows, ranking, models):
    days = defaultdict(list)
    for r in rows:
        current = models[r.day.replace(day=1)]
        variants = {'previous': (r.action, r.score)}
        for key, model in current.items():
            variants[key] = classify(r, key, model)
        # Use the identical ranking while suppressing action changes, to isolate selection.
        variants[FOLLOW_UP] = (r.action, variants['redecide'][1])
        days[r.day].append((r.symbol, variants, r.controls, r.actual))
    ranked = {d: ranking[d] for d in days}
    budget = Counter(r.case.issued_on for r, _ in retain_with_floor(ranked, 'raw'))
    frozen = {(r.case.issued_on, r.case.symbol) for r, _ in retain(ranked, 'reliability', None)}
    strict = {d: [v for v in items if (d, v[0]) in frozen] for d, items in days.items()}
    report = {'with_minute_history': sum(r.intraday is not None for r in rows)}
    for mode in MODES:
        scores = {}
        for key in (*VARIANTS, FOLLOW_UP):
            s = summarize(strict if mode == 'original_strict' else days, key, eligible=len(rows),
                          full=mode in ('original_strict', 'all'), budget=budget if mode == 'prior_floor' else None)
            scores[key] = s
            s['paired'] = paired_budget(s, scores['previous'])
            s['above_90_at_20'] = bool(rows and 5 * s['calls'] >= len(rows) and 10 * s['correct'] > 9 * s['calls'])
        report[mode] = scores
    return report


def run(args, observer=None):
    files = sorted(args.nse.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    minute = json.loads(args.sessions.read_text())
    if minute['revision'] != REVISION or minute['fields'] != list(FIELDS):
        raise ValueError('Unexpected bar dataset')
    if minute['partitions'] != {p.name: file_digest(p) for p in files}:
        raise ValueError('Price inputs differ from minute validation')
    sessions = {s: {date.fromisoformat(row[0]): row[1:] for row in data['sessions']}
                for s, data in minute['symbols'].items()}
    original, extra = (json.loads(p.read_text()) for p in (args.stock, args.extra))
    if any(v['fields'] != list(STOCK) for v in [original, extra]):
        raise ValueError('Unexpected stock fields')
    sources = [args.sessions, args.stock, args.extra, *(args.inputs / k for k in ('oi.json', 'fiidii.json', 'daily.json'))]
    report = {'policy': 'forecast-error-filter-v1', 'inputs': {p.name: file_digest(p) for p in sources},
              'horizons': {}, 'source_sessions': sum(map(len, sessions.values()))}
    archives = {key: archived_panel(*getattr(args, key)) for key in CUTOFF}
    requested = defaultdict(set)
    for _, archive in archives.values():
        for cases, _, _ in archive.values():
            for symbol, day in cases:
                requested[day].add(symbol)
    panel = load_panel(files)
    indices = {d: i for i, d in enumerate(panel.sessions)}
    columns = {s: i for i, s in enumerate(panel.symbols)}
    peers, _ = build_forecasts(panel, requested)
    features, markets, stocks = build_data(panel, read_market(args.inputs), original['files'], requested)
    # Offset reports supply features only. They must not change the historical F&O training set.
    shifted = {}
    for day in requested:
        i = indices.get(day)
        if i is None:
            continue
        previous = panel.sessions[i - 1].isoformat()
        if previous in extra['files']:
            section = stock_design(panel, i, extra['files'][previous]['symbols'], columns)
            if section is not None:
                shifted[day] = dict(zip(section[0], section[2]))
    for hz in HORIZONS:
        panels, rankings, base_models = {}, {}, {}
        for key, (_, archive) in archives.items():
            cases, stored, _ = archive[hz]
            reference = selector_forecasts(cases, stored, hz)
            ranked, _ = forecast_rows(make_cases(reference, {}, HOLD_BAND_PCT[hz] / 100))
            rankings[key] = ranked
            panels[key] = []
            for case, source in reference:
                if key == 'bridge' and case.settled_on >= date(2023, 1, 1):
                    continue
                day, symbol = case.issued_on, case.symbol
                month = day.replace(day=1)
                if month not in base_models:
                    base_models[month] = fit(markets[hz], stocks[hz], month)[1]
                info = shifted.get(day, {}) if key == 'shifted' else features.get(day, (None, {}))[1]
                bars = minute_inputs(sessions.get(symbol, {}), panel.sessions, indices.get(day, 0))
                row = make_example(case, source, hz, peers[hz].get((symbol, day)), info.get(symbol),
                                   base_models[month], bars)
                panels[key].append(row)
        pool = training_pool(panels)
        months = sorted({r.day.replace(day=1) for rows in panels.values() for r in rows})
        models, fits = {}, {}
        for month in months:
            models[month] = {}
            fits[month.isoformat()] = {}
            for kind in VARIANTS[1:]:
                model, evidence = fit_error(pool, month, kind)
                models[month][kind] = model
                fits[month.isoformat()][kind] = evidence
        dev = audit([r for r in panels['primary'] if r.exit < FINAL_FROM], rankings['primary'], models)
        chosen = max(VARIANTS, key=lambda k: dev['prior_floor'][k]['correct'])
        results = {}
        for key, rows in panels.items():
            evaluation = [r for r in rows if r.day >= CUTOFF[key]]
            result = audit(evaluation, rankings[key], models)
            result['prices_sha256'] = archives[key][0]['prices_sha256']
            result['archive_sha256'] = archives[key][1][hz][2]
            results[key] = result
        report['horizons'][hz] = {'development_choice': chosen, 'development': dev, 'panels': results, 'fits': fits}
        if observer is not None:
            observer(hz, panels, rankings, models, panel)
        print(hz, chosen, flush=True)
    return report


def export(report, path):
    with path.open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['horizon', 'panel', 'mode', 'model', 'development_pick', 'eligible', 'issued',
                         'dates', 'correct', 'accuracy_pct', 'coverage_pct', 'selector', 'always_buy', 'momentum',
                         'settled_frequency', 'observed_above_90_at_20'])
        for hz, block in report['horizons'].items():
            for key, data in block['panels'].items():
                for mode in MODES:
                    for name, s in data[mode].items():
                        writer.writerow([hz, key, mode, name, name == block['development_choice'], s['eligible'],
                                         s['calls'], len(s['date_results']), s['correct'], s['accuracy_pct'],
                                         s['coverage_pct'], *(s['same_call_correct'][k] for k in BASELINES),
                                         s['above_90_at_20']])


def replay_parser(description=__doc__):
    parser = argparse.ArgumentParser(description=description)
    for key in CUTOFF:
        parser.add_argument('--' + key, type=Path, nargs=2, required=True)
    for key in ('nse', 'inputs', 'stock', 'extra', 'sessions', 'output'):
        parser.add_argument('--' + key, type=Path, required=True)
    return parser


if __name__ == '__main__':
    args = replay_parser().parse_args()
    report = run(args)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    export(report, args.output.with_suffix('.csv'))
