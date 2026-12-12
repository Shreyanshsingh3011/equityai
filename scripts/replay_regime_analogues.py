"""Compare volatility-scaled historical analogues on the selector's original stock calls."""

import argparse
import json
import sys
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_market_breadth import FIELDS as BREADTH_FIELDS, read_breadth
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label
from alpha.signal_parameter_model import ACTIONS
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_boosted_signals import read_vix
from scripts.replay_dense_training import price_arrays
from scripts.replay_market_accuracy import HORIZONS
from scripts.replay_stock_selector import INCUMBENTS, fit_for_month, score
from scripts.train_stock_factors import (
    FINAL_FROM, baseline_cases, build_cases, months_of, ranks, read_panel,
)


POLICY = 'volatility-scaled-regime-analogues-v1'
HISTORY = timedelta(days=1461)
HALF_LIFE_DAYS = 730
TRAINING_STRIDE = 5
MODELS = ('selector', 'pooled_distribution', 'regime_distribution', 'regime_blend')
EXCHANGE_MODELS = ('exchange_blend', 'exchange_hold', 'exchange_direction')
COMPARATORS = ('always_buy', 'momentum')
SELECTIVE_MODELS = ('selector', 'regime_blend')
SELECTIVE_COVERAGE = .20


@dataclass(frozen=True)
class Snapshot:
    symbols: tuple[str, ...]
    volatility: np.ndarray
    context: np.ndarray


@dataclass(frozen=True)
class TrainingBlock:
    issued: date
    settled: date
    block: int
    snapshot: Snapshot
    standardized_returns: np.ndarray


def snapshot(prices, market, names, horizon):
    """Only the first 253 closes ending on the issue date enter this calculation."""
    changes = np.diff(np.log(prices[-64:]), axis=0)
    variance = (.15 * np.mean(changes[-5:] ** 2, axis=0)
                + .35 * np.mean(changes[-20:] ** 2, axis=0)
                + .50 * np.mean(changes ** 2, axis=0))
    volatility = np.maximum(.005, np.sqrt(horizon * variance))
    market_changes = np.diff(market[-64:])
    market_scale = max(.002, float(np.sqrt(np.mean(market_changes ** 2))))
    market_trends = [np.tanh((market[-1] - market[-1 - span]) / (market_scale * np.sqrt(span)))
                     for span in (20, 63)]
    relative_trends = [ranks(np.log(prices[-1] / prices[-1 - span])) for span in (5, 63)]
    market_risk = np.clip(np.log(max(.002, np.sqrt(np.mean(market_changes[-20:] ** 2))) / market_scale), -1, 1)
    context = np.column_stack((np.broadcast_to([*market_trends, market_risk], (len(names), 3)),
                               *relative_trends, ranks(volatility)))
    return Snapshot(tuple(names), volatility, context)


def collect(histories, sessions, start, horizon, targets):
    names, prices, _, market = price_arrays(histories, sessions)
    origin = bisect_right(sessions, start) - 1
    snapshots, training = {}, []
    for index in range(max(252, origin), len(sessions)):
        day = sessions[index]
        anchor = day in targets
        exit_index = index + horizon + 1
        train = (index - origin) % TRAINING_STRIDE == 0 and exit_index < len(sessions)
        if not (anchor or train):
            continue
        recent = prices[index - 252:index + 1]
        columns = np.flatnonzero(np.isfinite(recent).all(axis=0))
        if not len(columns):
            continue
        ready = snapshot(recent[:, columns], market[index - 252:index + 1],
                         [names[column] for column in columns], horizon)
        if anchor:
            snapshots[day] = ready
        if train:
            forward = np.log(prices[exit_index, columns] / prices[index + 1, columns])
            valid = np.isfinite(forward)
            if valid.any():
                settled = Snapshot(tuple(name for name, keep in zip(ready.symbols, valid) if keep),
                                   ready.volatility[valid], ready.context[valid])
                training.append(TrainingBlock(day, sessions[exit_index], (index - origin) // (horizon + 1),
                                              settled, forward[valid] / settled.volatility))
    return snapshots, training


def settled_history(training, cutoff):
    return [batch for batch in training if cutoff - HISTORY <= batch.issued and batch.settled < cutoff]


def exchange_snapshot(breadth, vix):
    exchange = {}
    for day, close in vix.items():
        fields = breadth.get(day, {})
        if all(key in fields for key in BREADTH_FIELDS):
            exchange[day] = np.array([2 * fields['breadth_positive_20_share'] - 1,
                                      np.tanh((fields['breadth_dispersion_mean20'] - .025) / .015),
                                      np.clip(np.log(close / 20), -1, 1)])
    return exchange


def distributions(training, current, cutoff, band, exchange, day):
    """Estimate the same absolute return bands by rescaling settled return draws."""
    if len({batch.block for batch in training}) < 6:
        return None
    blocks, counts = np.unique([batch.block for batch in training], return_counts=True)
    dates_per_block = dict(zip(blocks, counts))
    weights = np.concatenate([
        np.full(len(batch.standardized_returns), 2 ** (-(cutoff - batch.issued).days / HALF_LIFE_DAYS)
                / (dates_per_block[batch.block] * len(batch.standardized_returns)))
        for batch in training
    ])
    draws = np.concatenate([batch.standardized_returns for batch in training])
    context = np.concatenate([batch.snapshot.context for batch in training])
    exchange_weights = np.concatenate([
        np.full(len(batch.standardized_returns),
                np.exp(-np.square(exchange[day] - exchange[batch.issued]).mean() / (2 * .45 ** 2))
                if day in exchange and batch.issued in exchange else 0)
        for batch in training
    ])
    prior, regime, exchange_estimates = [], [], []
    for volatility, state in zip(current.volatility, current.context):
        lower = np.log1p(-band - 1e-12) / volatility
        upper = np.log1p(band + 1e-12) / volatility
        classes = np.column_stack((draws > upper, draws < lower, (draws >= lower) & (draws <= upper)))
        pooled = (weights @ classes) / weights.sum()
        # Give market trend and risk half the distance and stock-relative ranks the other half.
        distance = np.square(context - state).mean(axis=1)
        local_weights = weights * np.exp(-distance / (2 * .45 ** 2))
        local = (local_weights @ classes) / local_weights.sum()
        comparable = local_weights * exchange_weights
        exchange_local = (comparable @ classes) / comparable.sum() if comparable.any() else local
        prior.append(pooled)
        regime.append(.75 * local + .25 * pooled)
        exchange_estimates.append(.75 * exchange_local + .25 * pooled)
    return np.asarray(prior), np.asarray(regime), np.asarray(exchange_estimates)


def blend_components(selector, exchange):
    selector_moves, exchange_moves = selector[:2].sum(), exchange[:2].sum()
    selector_direction = selector[:2] / selector_moves if selector_moves else np.full(2, .5)
    exchange_direction = exchange[:2] / exchange_moves if exchange_moves else np.full(2, .5)
    shared_move = .5 * (selector_moves + exchange_moves)
    shared_direction = .5 * (selector_direction + exchange_direction)
    return {'exchange_blend': .5 * (selector + exchange),
            'exchange_hold': np.r_[selector_direction * shared_move, 1 - shared_move],
            'exchange_direction': np.r_[shared_direction * selector_moves, selector[2]]}


def replay(cases, stored, snapshots, training, horizon, exchange, development_from):
    band = HOLD_BAND_PCT[horizon] / 100
    incumbent = INCUMBENTS[horizon]
    history = [(case, stored[key]) for key, case in cases.items()]
    folds, results = {}, []
    for month, sample in months_of(cases.values()):
        if month < development_from:
            continue
        selector, _ = fit_for_month(history, month, incumbent, band)
        group = [(case, stored[(case.symbol, case.issued_on)]) for case in sample]
        reference = np.stack([choices[incumbent] for _, choices in group]) if selector is None else selector.predict(group)[0]
        settled = settled_history(training, month)
        by_date = {day: distributions(settled, snapshots[day], month, band, exchange, day)
                   for day in {c.issued_on for c in sample}}
        columns = {day: {symbol: i for i, symbol in enumerate(snapshots[day].symbols)} for day in by_date}
        fallbacks = 0
        for (case, existing), selected in zip(group, reference):
            day = case.issued_on
            prediction = by_date[day]
            if prediction is None:
                fallbacks += 1
                pooled = regime = market = selected
            else:
                column = columns[day][case.symbol]
                pooled, regime, market = (choices[column] for choices in prediction)
            additional = blend_components(selected, market) if exchange else {}
            results.append((case, {**existing, 'selector': selected, 'pooled_distribution': pooled,
                                   'regime_distribution': regime, 'regime_blend': .5 * (regime + selected),
                                   **additional}))
        folds[month.isoformat()] = {
            'training_dates': len(settled), 'training_blocks': len({batch.block for batch in settled}),
            'last_training_exit': max((batch.settled.isoformat() for batch in settled), default=None),
            'fallback_calls': fallbacks, 'calls_with_exchange_context': sum(c.issued_on in exchange for c in sample),
        }
    return results, folds


def paired_lift(rows, candidate, band_pct):
    daily = {}
    for case, forecasts in rows:
        actual = ACTIONS.index(outcome_label(case.stock_return, band_pct / 100))
        gain = int(forecasts[candidate].argmax() == actual) - int(forecasts['selector'].argmax() == actual)
        daily.setdefault(case.issued_on, []).append(gain)
    if not daily:
        return None
    gains = np.array([np.mean(daily[day]) for day in sorted(daily)])
    interval = None
    if len(gains) >= 6:
        # Resample adjacent forecast dates together and keep peers on the same date together.
        rng = np.random.default_rng(20261212)
        starts = rng.integers(0, len(gains), size=(2000, (len(gains) + 1) // 2))
        blocks = (starts[..., None] + np.arange(2)) % len(gains)
        samples = gains[blocks.reshape(2000, -1)[:, :len(gains)]].mean(axis=1)
        interval = np.quantile(100 * samples, [.025, .975]).tolist()
    return {'net_correct_calls': int(sum(sum(values) for values in daily.values())),
            'issue_dates': len(gains), 'date_weighted_accuracy_lift_pp': float(100 * gains.mean()),
            'exploratory_date_block_interval_pp': interval}


def selective_comparison(rows, band_pct):
    """Score a fixed per-date call budget and compare baselines on those exact calls."""
    by_date = {}
    for case, predictions in rows:
        by_date.setdefault(case.issued_on, []).append((case, predictions))
    result = {}
    for model in SELECTIVE_MODELS:
        retained = []
        for daily in by_date.values():
            ranked = sorted(daily, key=lambda row: (-float(row[1][model].max()), row[0].symbol))
            retained.extend(ranked[:max(1, round(len(daily) * SELECTIVE_COVERAGE))])
        n = len(retained)
        result[model] = {
            'retained_calls': n,
            'eligible_calls': len(rows),
            'coverage_pct': 100 * n / len(rows) if rows else None,
            'on_same_calls': {name: score(retained, name, band_pct, len(rows))
                              for name in dict.fromkeys((model, 'selector', *COMPARATORS))},
            'paired_lift_over_selector': paired_lift(retained, model, band_pct),
        }
    return result


def compare_panel(prices, baseline, exchange, locked=None, *, final_from=FINAL_FROM):
    metadata, histories = read_panel(prices, baseline)
    sessions = sorted({day for series in histories.values() for day in series})
    start = date.fromisoformat(metadata['training_scheduled_from'])
    development_from = date.fromisoformat(metadata['holdout_from']).replace(day=1)
    if development_from >= final_from:
        raise ValueError('The archived development period must start before the final cutoff')
    report = {'source': metadata['source'], 'prices_sha256': metadata['prices_sha256'],
              'data_through': metadata['data_through'], 'final_from': final_from.isoformat(), 'horizons': {}}
    selected = {}
    models = (*MODELS, *EXCHANGE_MODELS) if exchange else MODELS
    for horizon, window in HORIZONS.items():
        band_pct = HOLD_BAND_PCT[horizon]
        band = band_pct / 100
        known = build_cases(histories, sessions, start, window, band)
        original_file = baseline / f'{horizon}-calls.csv'
        cases, stored, excluded = baseline_cases(original_file, {(row.symbol, row.issued_on): row for row in known}, band)
        snapshots, training = collect(histories, sessions, start, window,
                                      {day for _, day in cases if day >= development_from})
        results, folds = replay(cases, stored, snapshots, training, horizon, exchange, development_from)
        development = [(case, choices) for case, choices in results if case.settled_on < final_from]
        final = [(case, choices) for case, choices in results if case.issued_on >= final_from]
        if not final:
            raise ValueError(f'No matched final calls for {horizon} from {final_from}')
        dev_scores = {name: score(development, name, band_pct, len(development)) for name in models}
        if locked is None and not development:
            raise ValueError(f'No comparative development calls for {horizon}')
        selected[horizon] = locked[horizon] if locked is not None else max(models, key=lambda name: (
            dev_scores[name]['date_weighted_accuracy_pct'], -dev_scores[name]['date_weighted_brier'],
        ))
        report['horizons'][horizon] = {
            'selected_on_primary_development': selected[horizon], 'final_calls': len(final),
            'forecast_file_sha256': file_digest(original_file), 'excluded_missing_inputs': excluded,
            'development': dev_scores, 'final': {name: score(final, name, band_pct, len(final))
                                                for name in (*models, *COMPARATORS)},
            'paired_lift_over_selector': {name: paired_lift(final, name, band_pct) for name in models}, 'folds': folds,
            'fixed_coverage': {'target_pct_per_issue_date': 100 * SELECTIVE_COVERAGE,
                               'development': selective_comparison(development, band_pct),
                               'final': selective_comparison(final, band_pct)},
        }
    return report, selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prices', type=Path)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--secondary-prices', type=Path, required=True)
    parser.add_argument('--secondary-baseline', type=Path, required=True)
    parser.add_argument('--breadth', type=Path, help='Dated NSE breadth CSV')
    parser.add_argument('--vix', type=Path, help='Dated India VIX CSV')
    parser.add_argument('--earlier-prices', type=Path, help='Non-overlapping historical stress-test panel')
    parser.add_argument('--earlier-baseline', type=Path, help='Archived replay for the stress-test panel')
    parser.add_argument('--earlier-from', type=date.fromisoformat, default=date(2016, 1, 1))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if bool(args.breadth) != bool(args.vix):
        parser.error('--breadth and --vix must be supplied together')
    if bool(args.earlier_prices) != bool(args.earlier_baseline):
        parser.error('--earlier-prices and --earlier-baseline must be supplied together')
    exchange = exchange_snapshot(read_breadth(args.breadth), read_vix(args.vix)) if args.breadth else {}
    if args.breadth and not exchange:
        parser.error('NSE breadth and India VIX have no complete shared dates')
    primary, selected = compare_panel(args.prices, args.baseline, exchange)
    secondary, _ = compare_panel(args.secondary_prices, args.secondary_baseline, exchange, selected)
    report = {'policy': POLICY, 'final_from': FINAL_FROM.isoformat(), 'primary': primary, 'secondary': secondary}
    if args.earlier_prices:
        report['earlier'], _ = compare_panel(args.earlier_prices, args.earlier_baseline, exchange, selected,
                                             final_from=args.earlier_from)
    if exchange:
        report['exchange_inputs'] = {'breadth_sha256': file_digest(args.breadth), 'vix_sha256': file_digest(args.vix),
                                     'matched_dates': len(exchange)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
