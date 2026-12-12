"""Test lagged NSE delivery activity on the selector's archived Buy/Sell/Hold calls."""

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

from alpha.signal_factor_model import logit
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_two_stage import fit_binary, sigmoid
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_liquidity_pool import archived_panel, selector_forecasts
from scripts.replay_market_accuracy import HORIZONS
from scripts.replay_regime_analogues import paired_lift
from scripts.replay_stock_selector import score
from scripts.train_stock_factors import FINAL_FROM, months_of


POLICY = 'lagged-nse-delivery-calibration-v1'
LOOKBACK = timedelta(days=1461)
PRICE_FIELDS = ('volatility_to_hold_band', 'volatility_change', 'relative_return_rank_20',
                'relative_return_rank_63', 'market_trend_20', 'market_trend_63')
DELIVERY_FIELDS = ('level', 'recent_change', 'month_change', 'surprise_during_up_sessions', 'signed_surprise')
CORE_MODELS = ('selector', 'price_calibrated', 'delivery_calibrated', 'delivery_hold', 'delivery_direction')
MODELS = (*CORE_MODELS, 'delivery_only_adjustment', 'delivery_only_direction')
CONTROLS = ('always_buy', 'momentum')
BUY, SELL, HOLD = (ACTIONS.index(action) for action in ('buy', 'sell', 'hold'))


@dataclass(frozen=True)
class DeliveryCalibrator:
    hold: np.ndarray
    direction: np.ndarray

    def predict(self, selector, matrix):
        hold, direction = components(selector)
        # Keep the adjustment local to the incumbent forecast.
        return (sigmoid(logit(hold) + np.clip(matrix @ self.hold, -.7, .7)),
                sigmoid(logit(direction) + np.clip(matrix @ self.direction, -.7, .7)))


def read_delivery(files, symbols, through):
    import duckdb

    with duckdb.connect(config={'threads': 4}) as con:
        con.read_parquet([str(path) for path in files], union_by_name=True).create_view('delivery')
        rows = con.execute('''
            SELECT date, symbol, min(delivery_qty) AS delivered, min(volume) AS traded
            FROM delivery
            WHERE series = 'EQ' AND date <= ? AND symbol = ANY(?)
              AND volume > 0 AND delivery_qty >= 0 AND delivery_qty <= volume
            GROUP BY date, symbol
            HAVING min(volume) = max(volume) AND min(delivery_qty) = max(delivery_qty)
        ''', [through, sorted(symbols)]).fetchall()
    result = defaultdict(dict)
    for day, symbol, delivered, traded in rows:
        result[symbol][day] = delivered / traded
    return dict(result)


def delivery_snapshot(delivery, prices, sessions, index):
    """Only exchange delivery reports from earlier sessions can affect this forecast."""
    if index < 63:
        return None
    days = sessions[index - 63:index]
    fraction = np.asarray([delivery.get(day, np.nan) for day in days])
    valid = np.isfinite(fraction)
    if valid.sum() < 45 or valid[-5:].sum() < 4 or valid[-20:].sum() < 15:
        return None
    history = np.asarray([prices.get(day, {}).get('close', np.nan) for day in sessions[index - 21:index]])
    if not np.isfinite(history).all():
        return None
    returns = np.diff(np.log(history))
    reference = np.nanmedian(fraction[:-5])
    scale = max(.05, float(np.nanstd(fraction[:-5])))
    deviation = np.clip((fraction[-20:] - reference) / scale, -3, 3)
    observed = valid[-20:]
    signed = deviation[observed] * np.sign(returns[observed])
    up = observed & (returns > 0)
    up_surprise = np.mean(deviation[up]) if up.sum() >= 4 else 0.
    return np.array([2 * reference - 1, float(np.nanmean(deviation[-5:])),
                     float(np.nanmean(deviation)), up_surprise, signed.mean()])


def components(probabilities):
    move = probabilities[..., BUY] + probabilities[..., SELL]
    direction = np.divide(probabilities[..., SELL], move, out=np.full_like(move, .5), where=move > 0)
    return probabilities[..., HOLD], direction


def assemble(hold, sell):
    return np.stack(((1 - hold) * (1 - sell), (1 - hold) * sell, hold), axis=-1)


def add_delivery_only(selector, trained, val):
    """Omit the fitted price and intercept terms when applying the delivery coefficients."""
    def adjust(probability, fitted):
        weighted = probability * np.exp(np.clip(val @ fitted[-len(val):], -.35, .35))
        return weighted / (1 - probability + weighted)

    hold, sell = components(selector)
    proposed_hold = adjust(hold, trained.hold)
    proposed_sell = adjust(sell, trained.direction)
    return assemble(proposed_hold, proposed_sell), assemble(hold, proposed_sell)


def fit(training, cutoff, band):
    eligible = [(case, values, vector) for case, values, vector in training
                if cutoff - LOOKBACK <= case.issued_on and case.settled_on < cutoff]
    counts = Counter(case.issued_on for case, _, _ in eligible)
    if len(counts) < 8 or len(eligible) < 150:
        return None, eligible
    baseline = np.stack([values['selector'] for _, values, _ in eligible])
    target = np.array([ACTIONS.index(outcome_label(case.stock_return, band)) for case, _, _ in eligible])
    if np.bincount(target, minlength=3).min() < 12:
        return None, eligible
    design = np.stack([vector for _, _, vector in eligible])
    weights = np.asarray([2 ** (-(cutoff - case.issued_on).days / 730) / counts[case.issued_on]
                          for case, _, _ in eligible])
    no_move = target == HOLD
    hold, sell = components(baseline)
    models = []
    for width in (len(PRICE_FIELDS) + 1, design.shape[1]):
        X = design[:, :width]
        hold_fit = fit_binary(X, no_move, .45, sample_weights=weights, offsets=logit(hold))
        direction_fit = fit_binary(X[~no_move], target[~no_move] == SELL, .45,
                                   sample_weights=weights[~no_move], offsets=logit(sell[~no_move]))
        models.append(DeliveryCalibrator(hold_fit, direction_fit))
    return models, eligible


def replay(reference, supplemental, band, final_from, locked, *, settled_after=None):
    training, inputs = [], {}
    reference_by_key = {}
    for case, values in reference:
        key = case.symbol, case.issued_on
        reference_by_key[key] = values
        if (dq := supplemental.get(key)) is None:
            continue
        base = [np.clip(case.factors[name], -2, 2) for name in PRICE_FIELDS]
        vector = np.r_[1, base, dq]
        inputs[key] = vector
        training.append((case, values, vector))
    development, final, matched = [], [], []
    fits = {}
    for month, cases in months_of(case for case, _ in reference):
        models, eligible = fit(training, month, band / 100)
        fits[month.isoformat()] = {'training_calls': len(eligible),
                                  'training_dates': len({case.issued_on for case, _, _ in eligible}),
                                  'last_training_exit': max((case.settled_on.isoformat() for case, _, _ in eligible), default=None)}
        for case in cases:
            key = case.symbol, case.issued_on
            original = reference_by_key[key]
            evidence = key in inputs and models is not None
            if evidence:
                design = inputs[key]
                hold, sell = models[0].predict(original['selector'], design[:len(PRICE_FIELDS) + 1])
                delivery_hold, delivery_sell = models[1].predict(original['selector'], design)
                only, only_direction = add_delivery_only(original['selector'], models[1], design[len(PRICE_FIELDS) + 1:])
                variants = {'price_calibrated': assemble(hold, sell), 'delivery_calibrated': assemble(delivery_hold, delivery_sell),
                            'delivery_hold': assemble(delivery_hold, sell), 'delivery_direction': assemble(hold, delivery_sell),
                            'delivery_only_adjustment': only, 'delivery_only_direction': only_direction}
            else:
                variants = dict.fromkeys(MODELS[1:], original['selector'])
            row = case, {**original, **variants}
            if case.settled_on < final_from:
                development.append(row)
            if case.issued_on >= final_from:
                final.append(row)
                if evidence:
                    matched.append(row)
    names = (*MODELS, *CONTROLS)
    dev = {name: score(development, name, band, len(development)) for name in names}
    if locked is None:
        if not development:
            raise ValueError('No primary development forecasts')
        locked = max(CORE_MODELS, key=lambda n: (dev[n]['date_weighted_accuracy_pct'], -dev[n]['date_weighted_brier']))
    result = {'selected_on_primary': locked, 'final_calls': len(final), 'matched_delivery_calls': len(matched), 'folds': fits,
              'development': dev, 'final': {name: diagnostics(final, name, band) for name in names},
              'matched_delivery': {name: diagnostics(matched, name, band) for name in names},
              'paired_lift_over_selector': {name: paired_lift(final, name, band) for name in MODELS[1:]}}
    if settled_after is not None:
        recent = [(case, values) for case, values in final if case.settled_on > settled_after]
        result['recently_settled'] = {'after': settled_after.isoformat(),
                                     'dates': sorted({case.issued_on.isoformat() for case, _ in recent}),
                                     'scores': {name: diagnostics(recent, name, band) for name in names}}
    return result


def diagnostics(rows, name, band):
    result = score(rows, name, band, len(rows))
    confusion = result['accuracy']['confusion_matrix_predicted_by_observed']
    recall = {action: percentage(confusion[action][action], sum(row[action] for row in confusion.values()))
              for action in ACTIONS}
    return {**result, 'recall_pct': recall,
            'balanced_accuracy_pct': float(np.mean(list(recall.values()))) if all(v is not None for v in recall.values()) else None}


def snapshots(cases, histories, delivery):
    sessions = sorted({day for history in histories.values() for day in history})
    index = {day: idx for idx, day in enumerate(sessions)}
    return {(symbol, day): delivery_snapshot(delivery.get(symbol, {}), histories[symbol], sessions, index[day])
            for symbol, day in cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--delivery', required=True, type=Path)
    for panel in ('primary', 'secondary', 'earlier'):
        parser.add_argument('--' + panel, required=True, nargs=2, type=Path, metavar=('PRICES', 'REPLAY'))
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--settled-after', type=date.fromisoformat, help='Report a separate evaluation slice after this exit cutoff')
    args = parser.parse_args()
    files = sorted(args.delivery.glob('nse_[0-9][0-9][0-9][0-9].parquet'))
    if not files:
        parser.error('No NSE delivery parquet partitions found')
    from scripts.train_stock_factors import read_panel

    panels = {}
    for label in ('primary', 'secondary', 'earlier'):
        prices, baseline = getattr(args, label)
        metadata, histories = read_panel(prices, baseline)
        panels[label] = metadata, histories, archived_panel(prices, baseline)[1]
    symbols = {symbol for _, histories, _ in panels.values() for symbol in histories}
    through = max(date.fromisoformat(metadata['data_through']) for metadata, _, _ in panels.values())
    delivery = read_delivery(files, symbols, through)
    if not delivery:
        parser.error('No confirmed delivery observations for the test cohorts')
    report = {'policy': POLICY, 'delivery_rows': sum(map(len, delivery.values())),
              'delivery_hashes': {path.name: file_digest(path) for path in files},
              'feature_names': {'price': PRICE_FIELDS, 'delivery': DELIVERY_FIELDS}, 'horizons': {}}
    for horizon in HORIZONS:
        lock = None
        comparisons = {}
        for label, (meta, histories, archives) in panels.items():
            cases, stored, digest = archives[horizon]
            cutoff = date(2016, 1, 1) if label == 'earlier' else FINAL_FROM
            compared = replay(selector_forecasts(cases, stored, horizon), snapshots(cases, histories, delivery),
                              HOLD_BAND_PCT[horizon], cutoff, lock, settled_after=args.settled_after)
            lock = compared['selected_on_primary']
            comparisons[label] = {**compared, 'source': meta['source'], 'end_date': meta['data_through'],
                                  'prices_sha256': meta['prices_sha256'], 'baseline_sha256': digest}
        report['horizons'][horizon] = comparisons
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
