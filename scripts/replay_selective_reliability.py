"""Evaluate a causal no-call policy and benchmark-aware ranking on frozen stock windows."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil
from pathlib import Path
from statistics import fmean

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_earnings import earnings_snapshot, read_earnings
from alpha.signal_factor_model import FactorCase, logit
from alpha.signal_outcomes import HOLD_BAND_PCT, action_accuracy, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS, VIEW_BY_ACTION
from alpha.signal_two_stage import fit_binary, sigmoid
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_liquidity_pool import archived_panel, selector_forecasts
from scripts.replay_market_accuracy import HORIZONS
from scripts.replay_regime_analogues import paired_lift
from scripts.train_stock_factors import FINAL_FROM, months_of


POLICY = 'selector-relative-call-reliability-v1'
CONTROLS = ('always_buy', 'momentum')
RANKERS = ('raw', 'reliability', 'relative_edge', 'with_fundamentals')
COVERAGE = (.20, .35, .50)
LOOKBACK_DAYS = 1096
HISTORICAL_THRESHOLDS = 12
MIN_THRESHOLD_DATES = 5
BUY, SELL, HOLD = (ACTIONS.index(action) for action in ('buy', 'sell', 'hold'))
MARKET_FACTORS = ('market_trend_20', 'market_trend_63', 'market_risk_change', 'market_participation',
                  'risk_rank', 'volatility_to_hold_band', 'relative_return_rank_20')
EARNINGS_FACTORS = ('filing_income_growth_yoy', 'filing_profit_change_to_prior_income', 'filing_profit_margin',
                    'filing_margin_change_yoy')


@dataclass(frozen=True)
class RankingCase:
    case: FactorCase
    forecasts: dict
    selector_action: int
    actual: int
    design: np.ndarray
    fundamental: np.ndarray | None


def make_cases(reference, filings, band):
    rows = []
    for case, forecasts in reference:
        selector = forecasts['selector']
        action = int(selector.argmax())
        compared = np.stack([forecasts['two_stage'], forecasts['return_distribution']])
        top_two = np.sort(selector)[-2:]
        disagreement = abs(compared[0, action] - compared[1, action])
        agrees = compared[0].argmax() == compared[1].argmax()
        current = forecasts['settled_frequency'][action]
        features = np.r_[1., action == SELL, action == HOLD, 2 * (top_two[1] - top_two[0]), 2 * disagreement,
                         agrees, 2 * (current - .33), [np.clip(case.factors[k], -2, 2) for k in MARKET_FACTORS]]
        _, filing = earnings_snapshot(filings.get(case.symbol, ()), case.issued_on)
        values = np.clip([4 * filing[k] for k in EARNINGS_FACTORS], -2, 2) if filing else None
        actual = ACTIONS.index(outcome_label(case.stock_return, band))
        rows.append(RankingCase(case, forecasts, action, actual, features, values))
    return rows


def date_weights(rows, month):
    counts = Counter(row.case.issued_on for row in rows)
    return np.array([2 ** (-(month - row.case.issued_on).days / 730) / counts[row.case.issued_on] for row in rows])


def train_correctness(rows, month, *, fundamentals=False):
    if fundamentals:
        rows = [r for r in rows if r.fundamental is not None]
    if len(rows) < (70 if fundamentals else 150) or len({r.case.issued_on for r in rows}) < 8:
        return None
    target = np.array([r.actual == r.selector_action for r in rows])
    if min(target.sum(), len(target) - target.sum()) < 12:
        return None
    design = np.stack([np.r_[r.design, r.fundamental] if fundamentals else r.design for r in rows])
    raw = np.asarray([r.forecasts['selector'][r.selector_action] for r in rows])
    return fit_binary(design, target, .40, sample_weights=date_weights(rows, month), offsets=logit(raw))


def train_relative_gain(rows, month, against):
    different = [(r, int(r.forecasts[against].argmax())) for r in rows if r.selector_action != r.forecasts[against].argmax()]
    if len(different) < 40 or len({r.case.issued_on for r, _ in different}) < 6:
        return None
    sample = [r for r, _ in different]
    target = np.array([int(r.selector_action == r.actual) - int(compare == r.actual) for r, compare in different])
    X = np.stack([r.design for r in sample])
    weights = date_weights(sample, month)
    base_delta = np.array([r.forecasts['selector'][r.selector_action] - r.forecasts['selector'][compare]
                           for r, compare in different])
    Xt = X.T * weights
    ridge = np.eye(X.shape[1]) * .50 * weights.sum()
    return np.linalg.solve(Xt @ X + ridge, Xt @ (target - base_delta))


def estimated_gain(row, against, model):
    selected = row.selector_action
    compare = row.forecasts[against].argmax()
    if compare == selected:
        return 0.
    raw = row.forecasts['selector'][selected] - row.forecasts['selector'][compare]
    return float(np.clip(raw + (row.design @ model if model is not None else 0), -1, 1))


def settled_training(observations, month):
    start = month - timedelta(days=LOOKBACK_DAYS)
    return [row for row in observations if start <= row.case.issued_on and row.case.settled_on < month]


def forecast_rows(observations):
    by_issue = defaultdict(list)
    for row in observations:
        by_issue[row.case.issued_on].append(row)
    results = {}
    folds = {}
    history = []
    for month, dated in months_of(obs.case for obs in observations):
        training = settled_training(observations, month)
        main = train_correctness(training, month)
        fundamental = train_correctness(training, month, fundamentals=True)
        gains = {b: train_relative_gain(training, month, b) for b in CONTROLS}
        folds[month.isoformat()] = {'training_calls': len(training),
                                  'latest_training_settlement': max((r.case.settled_on.isoformat() for r in training), default=None),
                                  'fundamentals_fit': fundamental is not None,
                                  'fundamentals_rows': sum(r.fundamental is not None for r in training),
                                  'relative_gain_models': {b: coef is not None for b, coef in gains.items()}}
        for day in sorted({case.issued_on for case in dated}):
            estimates = []
            for row in by_issue[day]:
                raw = float(row.forecasts['selector'][row.selector_action])
                confidence = float(sigmoid(logit(raw) + row.design @ main)) if main is not None else raw
                with_fundamentals = confidence
                if fundamental is not None and row.fundamental is not None:
                    adjusted = float(sigmoid(logit(raw) + np.r_[row.design, row.fundamental] @ fundamental))
                    # Shrink the smaller issuer-only fit toward the broader estimate.
                    with_fundamentals = (confidence + adjusted) / 2
                advantage = min(estimated_gain(row, b, gains[b]) for b in CONTROLS)
                score = {'raw': raw, 'reliability': confidence, 'relative_edge': confidence + .75 * advantage,
                         'with_fundamentals': with_fundamentals}
                estimates.append((row, score))
            thresholds = learned_threshold(history)
            results[day] = {'rows': estimates, 'thresholds': thresholds}
            history.append(estimates)
    return results, folds


def learned_threshold(history):
    if len(history) < MIN_THRESHOLD_DATES:
        return {}
    # Earlier forecast-score distribution alone sets the issuance threshold. Outcomes are not used.
    days = history[-HISTORICAL_THRESHOLDS:]
    result = {}
    for method in RANKERS:
        points = sorted((score[method], 1 / len(rows)) for rows in days for _, score in rows)
        total = 0.
        for value, weight in points:
            total += weight
            if total >= len(days) * (1 - COVERAGE[0]):
                result[method] = value
                break
    return result


def retain(records, method, coverage):
    results = []
    for _, block in sorted(records.items()):
        rows = sorted(block['rows'], key=lambda item: (-item[1][method], item[0].case.symbol))
        if coverage is not None:
            results.extend(rows[:ceil(len(rows) * coverage)])
        elif method in block['thresholds']:
            cap = ceil(len(rows) * COVERAGE[-1])
            results.extend([(row, scores) for row, scores in rows if scores[method] >= block['thresholds'][method]][:cap])
    return results


def retain_with_floor(records, method):
    """Spend the minimum call budget in issue order, with room to issue more above the causal threshold."""
    eligible = 0
    retained = []
    for _, block in sorted(records.items()):
        ranked = sorted(block['rows'], key=lambda item: (-item[1][method], item[0].case.symbol))
        eligible += len(ranked)
        due = ceil(eligible * COVERAGE[0]) - len(retained)
        threshold = block['thresholds'].get(method, float('inf'))
        above = sum(scores[method] >= threshold for _, scores in ranked)
        cap = ceil(len(ranked) * COVERAGE[-1])
        retained.extend(ranked[:min(cap, max(due, above))])
    return retained


def compare(retained, total, band):
    def evaluate(method):
        return action_accuracy([(VIEW_BY_ACTION[ACTIONS[row.forecasts[method].argmax()]], row.case.stock_return)
                                for row, _ in retained], band)

    result = {name: evaluate(name) for name in ('selector', *CONTROLS)}
    rates = {name: item['overall']['accuracy_pct'] for name, item in result.items()}
    gain = round(rates['selector'] - max(rates[name] for name in CONTROLS), 2) if retained else None
    return {'calls': len(retained), 'eligible': total, 'coverage_pct': percentage(len(retained), total),
            'dates': len({row.case.issued_on for row, _ in retained}), 'on_same_calls': result,
            'net_accuracy_lift_pp_over_strongest_control': gain,
            'paired_lift': {name: paired_lift([(r.case, {**r.forecasts, 'selector': r.forecasts[name],
                                                       'candidate': r.forecasts['selector']}) for r, _ in retained],
                                               'candidate', band) for name in CONTROLS}}


def among_newly_settled(rows, settled_after):
    return [pair for pair in rows if settled_after is None or pair[0].case.settled_on > settled_after]


def assay(known, band, *, settled_after=None):
    all_calls = among_newly_settled([pair for day in known.values() for pair in day['rows']], settled_after)
    total = len(all_calls)
    policies = {str(round(100 * coverage)): {
        name: compare(among_newly_settled(retain(known, name, coverage), settled_after), total, band)
        for name in RANKERS} for coverage in COVERAGE}
    policies['walk_forward_20_target'] = {
        name: compare(among_newly_settled(retain(known, name, None), settled_after), total, band) for name in RANKERS}
    policies['walk_forward_20_floor'] = {
        name: compare(among_newly_settled(retain_with_floor(known, name), settled_after), total, band) for name in RANKERS}
    return {'all_calls': compare(all_calls, total, band), 'policies': policies}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for panel in ('primary', 'secondary', 'earlier'):
        parser.add_argument('--' + panel, required=True, nargs=2, type=Path, metavar=('PRICES', 'REPLAY'))
    parser.add_argument('--filings', required=True, type=Path)
    parser.add_argument('--verified-filings', type=Path)
    parser.add_argument('--settled-after', type=date.fromisoformat)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    filings = read_earnings(args.filings, verified=args.verified_filings)
    report = {'policy': POLICY, 'source_filing_rows': sum(map(len, filings.values())),
              'filings_sha256': file_digest(args.filings), 'horizons': {}}
    if args.verified_filings:
        report['verified_filings_sha256'] = file_digest(args.verified_filings)
    for label in ('primary', 'secondary', 'earlier'):
        source, archives = archived_panel(*getattr(args, label))
        for horizon in HORIZONS:
            cases, stored, digest = archives[horizon]
            band = HOLD_BAND_PCT[horizon]
            reference = selector_forecasts(cases, stored, horizon)
            prepared = make_cases(reference, filings, band / 100)
            ranked, folds = forecast_rows(prepared)
            cutoff = date(2016, 1, 1) if label == 'earlier' else FINAL_FROM
            # Leave decision dates whose holding windows cross the cutoff out of development.
            development = {day: info for day, info in ranked.items()
                           if day < cutoff and all(row.case.settled_on < cutoff for row, _ in info['rows'])}
            final = {day: info for day, info in ranked.items() if day >= cutoff}
            result = {
                'source': source['source'], 'baseline_sha256': digest, 'prices_sha256': source['prices_sha256'],
                'development': assay(development, band), 'final': assay(final, band), 'monthly_fits': folds,
                'final_matched_fundamentals': sum(row.fundamental is not None for day in final.values() for row, _ in day['rows']),
            }
            if args.settled_after is not None:
                result['recently_settled'] = assay(final, band, settled_after=args.settled_after)
            report['horizons'].setdefault(horizon, {})[label] = result
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
