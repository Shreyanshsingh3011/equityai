"""Audit lagged institutional flow and stock derivatives signals against EquityAI's selector."""

import argparse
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
from scripts.build_positioning_inputs import CASH, MARKET, STOCK, market_vector, read_market
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_liquidity_pool import archived_panel, load_panel, selector_forecasts
from scripts.replay_market_accuracy import HORIZONS
from scripts.replay_peer_ranking import (
    BASELINES, CUTOFFS, alternatives, build_forecasts, normalize, paired_budget, summarize,
)
from scripts.replay_selective_reliability import forecast_rows, make_cases, retain, retain_with_floor

POLICY = 'institutional-and-stock-positioning-v1'
ARMS = ('selector', 'cash', 'participant', 'stock', 'combined', 'rank_only')
FOLLOWUP = ('previous_peer', 'peer_plus_stock')
HISTORY = timedelta(days=1826)


@dataclass(frozen=True)
class Observation:
    day: date
    exit: date
    x: np.ndarray
    y: np.ndarray


def stock_design(panel, i, report, columns):
    # Use the preceding session's non-expired contracts and that session's underlying history.
    if i < 64 or not report:
        return None
    window = panel.log_prices[i - 64:i]
    names = sorted(s for s in report if s in columns and np.isfinite(window[:, columns[s]]).all())
    if len(names) < 30:
        return None
    indices = np.array([columns[s] for s in names])
    prices = window[:, indices]
    vol = np.diff(prices, axis=0).std(axis=0)
    derivatives = np.array([report[s] for s in names], dtype=float)
    if derivatives.shape != (len(names), len(STOCK)) or not np.isfinite(derivatives).all():
        raise ValueError('Invalid stock positioning fields')
    valid = derivatives[:, -1] == 1
    derivatives[~valid, -2] = np.median(derivatives[valid, -2]) if valid.any() else 0.
    factors = np.column_stack([vol, prices[-1] - prices[-21], prices[-1] - prices[0], derivatives])
    standardized = (factors - factors.mean(axis=0)) / np.maximum(factors.std(axis=0), 1e-6)
    x = np.clip(standardized, -3, 3)
    return names, indices, x - x.mean(axis=0)


def label_matrix(panel, i, indices, window, band):
    changes = panel.log_prices[i + window + 1, indices] - panel.log_prices[i + 1, indices]
    known = np.isfinite(changes)
    labels = [ACTIONS.index(outcome_label(r, band)) for r in np.expm1(changes[known])]
    return known, np.eye(len(ACTIONS))[labels]


def build_data(panel, inputs, reports, requested):
    stocks = {hz: [] for hz in HORIZONS}
    markets = {hz: [] for hz in HORIZONS}
    features = {}
    columns = {symbol: j for j, symbol in enumerate(panel.symbols)}
    for i in range(130, len(panel.sessions)):
        day = panel.sessions[i]
        previous = panel.sessions[i - 1].isoformat()
        if i % 5 and day not in requested and previous not in reports:
            continue
        macro = market_vector(inputs, panel.sessions, i)
        stock = stock_design(panel, i, reports.get(previous, {}).get('symbols'), columns)
        if day in requested:
            by_name = dict(zip(stock[0], stock[2])) if stock is not None else {}
            features[day] = (macro, by_name, previous)
        liquid = None
        if i % 5 == 0 and macro is not None:
            valid = np.flatnonzero(np.isfinite(panel.turnover[i - 20:i]).all(axis=0))
            value = np.median(panel.turnover[i - 20:i, valid], axis=0)
            liquid = valid[np.argsort(-value, kind='stable')[:350]]
        for hz, window in HORIZONS.items():
            if i + window + 1 >= len(panel.sessions):
                continue
            end = panel.sessions[i + window + 1]
            band = HOLD_BAND_PCT[hz] / 100
            if liquid is not None:
                _, y = label_matrix(panel, i, liquid, window, band)
                if len(y) >= 100:
                    markets[hz].append(Observation(day, end, macro, y.mean(axis=0)))
            if stock is not None:
                _, indices, x = stock
                observed, y = label_matrix(panel, i, indices, window, band)
                if len(y) >= 30:
                    stocks[hz].append(Observation(day, end, x[observed], y))
    return features, markets, stocks


def settled(data, month):
    return [r for r in data if month - HISTORY <= r.day and r.exit < month]


def ridge(x, y, penalty):
    return np.linalg.solve(x.T @ x / len(x) + penalty * np.eye(x.shape[1]), x.T @ y / len(x))


def fit(data, stock_data, month):
    history, cross = settled(data, month), settled(stock_data, month)
    audit = {'market_dates': len(history), 'stock_dates': len(cross),
             'stock_labels': sum(len(r.y) for r in cross),
             'latest_exit': max((r.exit.isoformat() for r in history + cross), default=None)}
    market_fit = stock_fit = None
    if len(history) >= 60:
        x = np.stack([r.x for r in history])
        y = np.stack([r.y for r in history])
        center = x.mean(axis=0)
        market_fit = center, ridge(x - center, y - y.mean(axis=0), 2.)
    if len(cross) >= 12:
        # Cross-sectional stock deviations remove the realized common market component.
        # Control for risk and price trends in the fit but apply only F&O terms.
        x = np.vstack([(r.x - r.x.mean(axis=0)) / np.sqrt(len(r.x)) for r in cross])
        y = np.vstack([(r.y - r.y.mean(axis=0)) / np.sqrt(len(r.y)) for r in cross])
        stock_fit = ridge(x, y, .5 * len(cross) / len(x))[-len(STOCK):]
    return market_fit, stock_fit, audit


def predictions(anchor, macro, stock, market_fit, stock_fit):
    cash = participant = specific = np.zeros_like(anchor)
    if macro is not None and market_fit is not None:
        center, coeff = market_fit
        effect = (macro - center)[:, None] * coeff
        cash = effect[:len(CASH)].sum(axis=0)
        participant = effect[len(CASH):].sum(axis=0)
    if stock is not None and stock_fit is not None:
        specific = stock[-len(STOCK):] @ stock_fit
    def adjusted(change):
        return normalize(anchor + np.clip(change, -.15, .15)) if np.any(change) else anchor

    combined = adjusted(cash + participant + specific)
    votes = {'selector': anchor, 'cash': adjusted(cash), 'participant': adjusted(participant),
             'stock': adjusted(specific), 'combined': combined}
    picks = {name: (int(p.argmax()), float(p.max())) for name, p in votes.items()}
    picks['rank_only'] = int(anchor.argmax()), float(combined[anchor.argmax()])
    return picks


def peer_scores(source, peer, hz, stock, stock_fit):
    """Follow-up comparison with prior actions fixed and one additional stock adjustment."""
    original = alternatives(source, peer)['rerank' if hz == 'swing' else 'blend']
    action, score = original
    if stock is not None and stock_fit is not None:
        correction = float(stock[-len(STOCK):] @ stock_fit[:, action])
        score += float(np.clip(correction, -.15, .15))
    return {'previous_peer': original, 'peer_plus_stock': (action, score)}


def measure(days, ranking):
    ranked = {day: ranking[day] for day in days}
    total = sum(map(len, days.values()))
    budgets = Counter(row.case.issued_on for row, _ in retain_with_floor(ranked, 'raw'))
    strict_keys = {(row.case.issued_on, row.case.symbol) for row, _ in retain(ranked, 'reliability', None)}
    strict = {day: [r for r in rows if (day, r[0]) in strict_keys] for day, rows in days.items()}
    result = {}
    for mode in ('all', 'daily_fifth', 'prior_floor', 'original_strict'):
        scores = {name: summarize(strict if mode == 'original_strict' else days, name,
                                  full=mode in ('all', 'original_strict'),
                                  budget=budgets if mode == 'prior_floor' else None, eligible=total)
                  for name in (*ARMS, *FOLLOWUP)}
        for name, score in scores.items():
            score['vs_selector'] = paired_budget(score, scores['selector'])
            if name == 'peer_plus_stock':
                score['vs_previous_peer'] = paired_budget(score, scores['previous_peer'])
            score['observed_above_90_with_coverage'] = bool(total and score['calls'] * 5 >= total
                                                          and score['correct'] * 10 > 9 * score['calls'])
        result[mode] = scores
    return result


def evaluate(reference, hz, panel_name, features, market, stock, peers):
    start = CUTOFFS[panel_name]
    band = HOLD_BAND_PCT[hz] / 100
    models, matches = {}, Counter()
    dev, final = defaultdict(list), defaultdict(list)
    for case, source in reference:
        day = case.issued_on
        if panel_name == 'bridge' and case.settled_on >= date(2023, 1, 1):
            continue
        if day < start <= case.settled_on:
            continue
        month = day.replace(day=1)
        if month not in models:
            models[month] = fit(market, stock, month)
        market_fit, stock_fit, _ = models[month]
        macro, by_name, previous = features.get(day, (None, {}, None))
        if previous and previous >= day.isoformat():
            raise ValueError('Same-day positioning is ineligible')
        specific = by_name.get(case.symbol)
        chosen = predictions(source['selector'], macro, specific, market_fit, stock_fit)
        chosen.update(peer_scores(source, peers.get((case.symbol, day)), hz, specific, stock_fit))
        controls = {name: int(source[name].argmax()) for name in BASELINES}
        actual = ACTIONS.index(outcome_label(case.stock_return, band))
        if day >= start:
            matches['market'] += int(macro is not None and market_fit is not None)
            matches['stock'] += int(specific is not None and stock_fit is not None)
        rows = final if day >= start else dev
        rows[day].append((case.symbol, chosen, controls, actual))
    ranking, _ = forecast_rows(make_cases(reference, {}, band))
    report = {'matched': matches, 'fits': {m.isoformat(): f[2] for m, f in models.items()},
              'final': measure(final, ranking)}
    if panel_name == 'primary':
        report['development'] = measure(dev, ranking)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in CUTOFFS:
        parser.add_argument('--' + key, type=Path, nargs=2, required=True)
    for key in ('nse', 'inputs', 'stock', 'output'):
        parser.add_argument('--' + key, type=Path, required=True)
    args = parser.parse_args()
    files = sorted(args.nse.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    sources = [*files, args.stock, *(args.inputs / k for k in ['daily.json', 'fiidii.json', 'oi.json'])]
    report = {'policy': POLICY, 'inputs_sha256': {p.name: file_digest(p) for p in sources},
              'market_fields': MARKET, 'stock_fields': STOCK, 'horizons': {}}
    reports = json.loads(args.stock.read_text())
    if reports['fields'] != list(STOCK):
        raise ValueError('Stock feature schema mismatch')
    archives = {label: archived_panel(*getattr(args, label)) for label in CUTOFFS}
    requested = {day for _, archive in archives.values() for cases, _, _ in archive.values() for _, day in cases}
    panel = load_panel(files)
    names = defaultdict(set)
    for _, archive in archives.values():
        for cases, _, _ in archive.values():
            for symbol, day in cases:
                names[day].add(symbol)
    peers, _ = build_forecasts(panel, names)
    features, markets, stocks = build_data(panel, read_market(args.inputs), reports['files'], requested)
    for hz in HORIZONS:
        results = {}
        for name, (metadata, archive) in archives.items():
            cases, stored, digest = archive[hz]
            reference = selector_forecasts(cases, stored, hz)
            value = evaluate(reference, hz, name, features, markets[hz], stocks[hz], peers[hz])
            results[name] = {**value, 'archive_sha256': digest, 'prices_sha256': metadata['prices_sha256']}
        dev = results['primary']['development']['prior_floor']
        if not dev['selector']['calls']:
            raise ValueError('Missing development history')
        choice = max(ARMS, key=lambda name: dev[name]['correct'])
        report['horizons'][hz] = {'panels': results, 'development_choice': choice}
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    main()
