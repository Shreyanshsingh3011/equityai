"""Test stock-specific signals at a fixed per-date call budget on archived EquityAI cases."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_liquidity_pool import archived_panel, load_panel, selector_forecasts
from scripts.replay_market_accuracy import HORIZONS
from scripts.replay_selective_reliability import forecast_rows, make_cases, retain, retain_with_floor
from scripts.train_stock_factors import FINAL_FROM

POLICY = 'peer-rank-v1'
FEATURES = ('risk_20', 'risk_126', 'residual_risk', 'beta', 'peak_gap', 'risk_adjusted_126',
            'risk_adjusted_252', 'residual_252_skip_20', 'residual_63_skip_5', 'residual_5',
            'turnover', 'turnover_change', 'max_daily_20', 'downside_63')
ARMS = ('selector', 'rerank', 'overlay', 'peers', 'blend')
BASELINES = ('selector', 'always_buy', 'momentum', 'settled_frequency')
CUTOFFS = {'primary': FINAL_FROM, 'secondary': FINAL_FROM, 'earlier': date(2016, 1, 1),
           'bridge': date(2019, 1, 1), 'next100': FINAL_FROM}
TRAIN_NAMES = 350
RIDGE = .15


@dataclass(frozen=True)
class CrossSection:
    columns: np.ndarray
    liquid: np.ndarray
    design: np.ndarray


def peer_features(panel, i):
    """Rank using today's complete-history universe against its liquid reference group."""
    if i < 252:
        raise ValueError('Need 252 prior sessions')
    window = panel.log_prices[i - 252:i + 1]
    cols = np.flatnonzero(np.isfinite(window).all(axis=0))
    if len(cols) < 50:
        return None
    levels = window[:, cols]
    traded = panel.turnover[i - 62:i + 1, cols]
    value = np.median(traded[-20:], axis=0)
    liquid = np.argsort(-value, kind='stable')[:TRAIN_NAMES]
    changes = np.clip(np.diff(levels, axis=0), -.25, .25)
    market = changes[:, liquid].mean(axis=1)
    centered = market - market.mean()
    beta = centered @ changes / max(centered @ centered, 1e-8)
    residual = changes - market[:, None] * beta
    idio = np.maximum(.001, residual.std(axis=0))
    vol = np.maximum(.001, changes.std(axis=0))
    raw = [changes[-20:].std(axis=0), changes[-126:].std(axis=0), idio, beta,
           levels[-1] - levels.max(axis=0), (levels[-1] - levels[-127]) / vol,
           (levels[-1] - levels[0]) / vol, residual[:-20].sum(axis=0) / idio,
           residual[-63:-5].sum(axis=0) / idio, residual[-5:].sum(axis=0) / idio,
           value, value / np.median(traded, axis=0), changes[-20:].max(axis=0),
           np.minimum(changes[-63:], 0).std(axis=0)]
    ranks = []
    for values in raw:
        benchmark = np.sort(values[liquid])
        ranks.append((benchmark.searchsorted(values, 'left') + benchmark.searchsorted(values, 'right'))
                     / len(benchmark) - 1.)
    return CrossSection(cols, liquid, np.column_stack(ranks))


@dataclass(frozen=True)
class Batch:
    issued: date
    settled: date
    xtx: np.ndarray
    xty: np.ndarray
    prior: np.ndarray
    count: int


def training_batch(panel, section, i, window, band):
    cols = section.columns[section.liquid]
    realized = panel.log_prices[i + window + 1, cols] - panel.log_prices[i + 1, cols]
    known = np.isfinite(realized)
    if known.sum() < 50:
        return None
    x = section.design[section.liquid[known]]
    y = np.eye(len(ACTIONS))[[ACTIONS.index(outcome_label(r, band)) for r in np.expm1(realized[known])]]
    # Fit only within-date differences. Every issue date contributes the same weight.
    centered = x - x.mean(axis=0)
    prior = y.mean(axis=0)
    return Batch(panel.sessions[i], panel.sessions[i + window + 1], centered.T @ centered / len(x),
                 centered.T @ (y - prior) / len(x), prior, len(x))


def fit(batches, month):
    eligible = [b for b in batches if month - timedelta(days=1826) <= b.issued and b.settled < month]
    evidence = {'dates': len(eligible), 'calls': sum(b.count for b in eligible),
                'latest_settlement': max((b.settled.isoformat() for b in eligible), default=None)}
    if len(eligible) < 24:
        return None, evidence
    gram = np.mean([b.xtx for b in eligible], axis=0)
    target = np.mean([b.xty for b in eligible], axis=0)
    weights = np.linalg.solve(gram + RIDGE * np.eye(len(gram)), target)
    return (weights, np.mean([b.prior for b in eligible], axis=0)), evidence


def build_forecasts(panel, requested):
    universe = {s: j for j, s in enumerate(panel.symbols)}
    batches = {h: [] for h in HORIZONS}
    sections = {}
    for i in range(252, len(panel.sessions)):
        day = panel.sessions[i]
        if i % 10 and day not in requested:
            continue
        section = peer_features(panel, i)
        if section is None:
            continue
        if day in requested:
            sections[day] = section
        if i % 10 == 0:
            for h, window in HORIZONS.items():
                if i + window + 1 < len(panel.sessions):
                    batch = training_batch(panel, section, i, window, HOLD_BAND_PCT[h] / 100)
                    if batch is not None:
                        batches[h].append(batch)
    forecasts, folds = {}, {}
    for h in HORIZONS:
        forecasts[h], folds[h] = {}, {}
        for day in sorted(requested):
            if day not in sections:
                continue
            month = day.replace(day=1)
            model, evidence = fit(batches[h], month)
            folds[h][month.isoformat()] = evidence
            if model is None:
                continue
            weights, prior = model
            section = sections[day]
            lookups = {col: row for row, col in enumerate(section.columns)}
            for symbol in requested[day]:
                j = lookups.get(universe.get(symbol))
                if j is not None:
                    forecasts[h][symbol, day] = (section.design[j] @ weights, prior)
    return forecasts, folds


def normalize(values):
    positive = np.maximum(.005, values)
    return positive / positive.sum()


def alternatives(source, peer):
    anchor = source['selector']
    if peer is None:
        return {name: (int(anchor.argmax()), float(anchor.max())) for name in ARMS}
    effect, prior = peer
    overlay = normalize(anchor + effect)
    peers = normalize(prior + effect)
    votes = {'selector': anchor, 'overlay': overlay, 'peers': peers, 'blend': (anchor + peers) / 2}
    result = {name: (int(p.argmax()), float(p.max())) for name, p in votes.items()}
    result['rerank'] = (int(anchor.argmax()), float(overlay[anchor.argmax()]))
    return result


def summarize(days, name, *, full=False, budget=None, eligible=None):
    total = sum(map(len, days.values())) if eligible is None else eligible
    counts = defaultdict(int)
    correct = defaultdict(int)
    hits = dict.fromkeys(BASELINES, 0)
    daily = {}
    for day, options in sorted(days.items()):
        limit = len(options) if full else ceil(len(options) / 5)
        if budget is not None:
            limit = budget.get(day, 0)
        if not limit:
            continue
        retained = sorted(options, key=lambda r: (-r[1][name][1], r[0]))[:limit]
        n = 0
        controls = dict.fromkeys(BASELINES, 0)
        for _, variants, bases, actual in retained:
            predicted = variants[name][0]
            counts[ACTIONS[predicted]] += 1
            correct[ACTIONS[predicted]] += int(predicted == actual)
            n += int(predicted == actual)
            for key in BASELINES:
                controls[key] += int(bases[key] == actual)
                hits[key] += int(bases[key] == actual)
        daily[day.isoformat()] = {'calls': len(retained), 'correct': n, 'controls': controls}
    issued, right = sum(counts.values()), sum(correct.values())
    return {'eligible': total, 'calls': issued, 'correct': right, 'coverage_pct': percentage(issued, total),
            'accuracy_pct': percentage(right, issued), 'issued_by_action': counts, 'correct_by_action': correct,
            'same_call_correct': hits, 'date_results': daily}


def evaluate(reference, forecasts, band, start, end=None):
    days = defaultdict(list)
    supported = 0
    for case, source in reference:
        if case.issued_on < start or (end is not None and case.settled_on >= end):
            continue
        peer = forecasts.get((case.symbol, case.issued_on))
        supported += peer is not None
        bases = {name: int(source[name].argmax()) for name in BASELINES}
        actual = ACTIONS.index(outcome_label(case.stock_return, band))
        days[case.issued_on].append((case.symbol, alternatives(source, peer), bases, actual))
    result = {'matched_features': supported}
    # Preserve the number of slots the earlier causal raw-confidence floor used each day.
    ranking, _ = forecast_rows(make_cases(reference, {}, band))
    ranked = {day: ranking[day] for day in days}
    strict = retain(ranked, 'reliability', None)
    locked = {(row.case.issued_on, row.case.symbol) for row, _ in strict}
    matched = {day: [row for row in dated if (day, row[0]) in locked] for day, dated in days.items()}
    result['strict_original_calls'] = {name: summarize(matched, name, full=True, eligible=sum(map(len, days.values())))
                                       for name in ARMS}
    original = retain_with_floor(ranked, 'raw')
    budget = Counter(row.case.issued_on for row, _ in original)
    for label in ('selective', 'all', 'raw_floor'):
        stats = {name: summarize(days, name, full=label == 'all', budget=budget if label == 'raw_floor' else None)
                 for name in ARMS}
        for values in stats.values():
            values['vs_selector_own_budget'] = paired_budget(values, stats['selector'])
        result[label] = stats
    return result


def paired_budget(candidate, anchor):
    dates = candidate['date_results']
    if not dates:
        return None
    diff = []
    for day, row in dates.items():
        control = anchor['date_results'][day]
        if row['calls'] != control['calls']:
            raise ValueError('Unequal issue budgets')
        diff.append((row['correct'] - control['correct']) / row['calls'])
    gains = np.asarray(diff)
    interval = None
    if len(gains) >= 6:
        rng = np.random.default_rng(20261213)
        starts = rng.integers(len(gains), size=(5000, ceil(len(gains) / 2)))
        groups = ((starts[..., None] + np.arange(2)) % len(gains)).reshape(len(starts), -1)
        means = gains[groups[:, :len(gains)]].mean(axis=1)
        interval = np.quantile(100 * means, [.025, .975]).tolist()
    return {'net_correct': candidate['correct'] - anchor['correct'],
            'date_mean_lift_pp': float(100 * gains.mean()), 'date_block_interval_pp': interval,
            'better_dates': int((gains > 0).sum()), 'worse_dates': int((gains < 0).sum()), 'dates': len(gains)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in CUTOFFS:
        parser.add_argument('--' + label, required=True, nargs=2, type=Path, metavar=('PRICES', 'REPLAY'))
    parser.add_argument('--nse-partitions', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    files = sorted(args.nse_partitions.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    if not files:
        parser.error('Missing NSE partitions')
    archives = {key: archived_panel(*getattr(args, key)) for key in CUTOFFS}
    requested = defaultdict(set)
    for _, archive in archives.values():
        for available, _, _ in archive.values():
            for symbol, day in available:
                requested[day].add(symbol)
    forecasts, folds = build_forecasts(load_panel(files), requested)
    report = {'policy': POLICY, 'features': FEATURES, 'monthly_fits': folds, 'horizons': {},
              'nse_sha256': {f.name: file_digest(f) for f in files}}
    for hz in HORIZONS:
        results = {}
        band = HOLD_BAND_PCT[hz] / 100
        for panel, (metadata, archive) in archives.items():
            cases, stored, digest = archive[hz]
            references = selector_forecasts(cases, stored, hz)
            end = date(2023, 1, 1) if panel == 'bridge' else None
            results[panel] = evaluate(references, forecasts[hz], band, CUTOFFS[panel], end)
            results[panel].update(prices_sha256=metadata['prices_sha256'], archive_sha256=digest)
            if panel == 'primary':
                results['development'] = evaluate(references, forecasts[hz], band, date.min, FINAL_FROM)
        # Select only from the original main development slice. Ties favor the selector.
        dev = results['development']['selective']
        if not dev['selector']['calls']:
            raise ValueError('Missing main development sample')
        chosen = max(ARMS, key=lambda name: dev[name]['correct'])
        report['horizons'][hz] = {'development_choice': chosen, 'panels': results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
