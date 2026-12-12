"""Freeze and score prospective earnings ablations beside the registered price trial."""

import argparse
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import fmean
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_earnings import read_earnings
from alpha.signal_earnings_surprise import PROFIT_METRIC, read_surprises
from alpha.signal_model_selector import StockSelector
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from scripts.paper_forecast_ledger import ISSUE_PROBABILITY, file_digest, verify_registration
from scripts.paper_signal_trial import PROTOCOL, TRIAL, checked_pair, checked_record, save_record
from scripts.replay_earnings_surprises import event_key
from scripts.replay_liquidity_pool import archived_panel
from scripts.replay_market_accuracy import HORIZONS, benchmark_from_history, load_prices
from scripts.replay_selector_earnings import POLICY, event_evidence, make_arms, read_guidance
from scripts.replay_stock_selector import INCUMBENTS, fit_for_month
from scripts.train_stock_factors import stock_factors
from scripts.verify_probability_target import EXCHANGE_TIME, anytime_lower_bound, batch_date


ARMS = ('revenue', 'profit', 'reaction', 'guidance', 'revenue_profit')
BASELINES = ('selector', 'always_buy', 'momentum')
MIN_LIFT = .03
MIN_COVERAGE = .20
SELECTOR_FILE = 'earnings-protocol.json'


def lock_selector(directory, parent, prices, replay, *, now=lambda: datetime.now(EXCHANGE_TIME)):
    path = directory / SELECTOR_FILE
    if path.exists():
        protocol = checked_record(path)
        if protocol['parent_sha256'] != parent['sha256'] or protocol['policy'] != POLICY:
            raise ValueError('The earnings protocol belongs to a different parent trial or policy')
        return protocol
    _, archives = archived_panel(prices, replay)
    locked = now().astimezone(EXCHANGE_TIME)
    month = locked.date().replace(day=1)
    if locked < datetime.fromisoformat(parent['locked_at']):
        raise ValueError('Lock the base trial before locking the earnings overlay')
    checkpoints = {}
    for horizon, (cases, forecasts, digest) in archives.items():
        incumbent = INCUMBENTS[horizon]
        model, sample = fit_for_month([(case, forecasts[key]) for key, case in cases.items()],
                                      month, incumbent, HOLD_BAND_PCT[horizon] / 100)
        checkpoints[horizon] = {'incumbent': incumbent, 'archived_forecasts_sha256': digest,
                                'training_calls': len(sample),
                                'latest_training_exit': max((c.settled_on.isoformat() for c, _ in sample), default=None),
                                'selector': None if model is None else {
                                    'decisions': model.decisions.tolist(), 'mix': model.mix.tolist(),
                                    'supported_pairs': sorted(model.supported_pairs),
                                }}
    return save_record(path, {'trial': TRIAL, 'policy': POLICY, 'parent_sha256': parent['sha256'],
                              'locked_at': locked.isoformat(), 'fit_month': month.isoformat(),
                              'checkpoints': checkpoints, 'horizons': HORIZONS, 'hold_band_pct': HOLD_BAND_PCT,
                              'arms': ARMS, 'baselines': BASELINES, 'minimum_lift': MIN_LIFT,
                              'minimum_coverage': MIN_COVERAGE, 'high_confidence_probability': ISSUE_PROBABILITY})


def forecast_selector(checkpoint, forecasts, factors):
    source = {name: np.array([values[action] for action in ACTIONS]) for name, values in forecasts.items()}
    incumbent = checkpoint['incumbent']
    if (ready := checkpoint['selector']) is None or factors is None:
        return source[incumbent]
    model = StockSelector(incumbent, np.asarray(ready['decisions']), np.asarray(ready['mix']),
                          frozenset(tuple(pair) for pair in ready['supported_pairs']))
    return model.predict([(SimpleNamespace(factors=factors), source)])[0][0]


def capture_earnings(directory, base_trial, batch_file, ledger, price_file, evidence_files,
                     *, now=lambda: datetime.now(EXCHANGE_TIME)):
    parent = checked_record(base_trial / PROTOCOL)
    policy = checked_record(directory / SELECTOR_FILE)
    if policy['parent_sha256'] != parent['sha256'] or policy['policy'] != POLICY:
        raise ValueError('Earnings policy mismatch')
    original = json.loads(batch_file.read_text(encoding='utf-8'))
    issued = batch_date(original)
    pair = checked_pair(base_trial / f'{issued}.json', parent)
    path = directory / f'{issued}.json'
    if path.exists():
        return checked_earnings_batch(path, policy)
    finished = now().astimezone(EXCHANGE_TIME)
    if (finished.date() != issued or finished < datetime.fromisoformat(policy['locked_at'])
            or not verify_registration(batch_file, ledger)
            or file_digest(batch_file) != pair['original_sha256']
            or file_digest(price_file) != original['prices_sha256']):
        raise ValueError('Earnings forecasts require same-day registered forecasts and exact source prices')
    cutoff = date.fromisoformat(original['price_data_through'])
    histories = load_prices(price_file, date(2019, 1, 1), cutoff)
    closes = {s: {d: row['close'] for d, row in series.items()} for s, series in histories.items()}
    sessions = sorted({d for series in closes.values() for d in series})
    if len(sessions) < 253 or sessions[-1] != cutoff:
        raise ValueError('Insufficient issue-date market history')
    benchmark = benchmark_from_history(closes, sessions)
    filings = read_earnings(evidence_files['filings'])
    revenue = {event_key(event): event for event in read_surprises(evidence_files['revenue_previews'], filings)}
    profit = {event_key(event): event for event in read_surprises(evidence_files['profit_previews'], filings, metric=PROFIT_METRIC)}
    guidance = read_guidance(evidence_files['guidance'])
    trailing = sessions[-253:]
    ready = [s for s in sorted(closes) if all(d in closes[s] for d in trailing)]
    prices = np.asarray([[closes[s][d] for s in ready] for d in trailing])
    horizons = {}
    for h, window in HORIZONS.items():
        factors = dict(zip(ready, stock_factors(prices, window, HOLD_BAND_PCT[h] / 100))) if ready else {}
        items = {}
        for symbol, baselines in pair['horizons'][h].items():
            forecasts = original['horizons'][h]['items'][symbol]['probabilities']
            anchor = forecast_selector(policy['checkpoints'][h], forecasts, factors.get(symbol))
            weights, trace = event_evidence(symbol, cutoff, sessions, len(sessions) - 1, closes, benchmark,
                                            filings, revenue, profit, guidance)
            arms = make_arms(anchor, weights)
            items[symbol] = {'selector': ACTIONS[anchor.argmax()], 'always_buy': baselines['always_buy'],
                             'momentum': baselines['momentum'], 'selector_probabilities': anchor.tolist(),
                             'arms': {name: {'action': ACTIONS[p.argmax()], 'probabilities': p.tolist()}
                                      for name, p in arms.items()}, 'evidence': trace}
        horizons[h] = items
    timestamp = now().astimezone(EXCHANGE_TIME)
    if timestamp.date() != issued:
        raise ValueError('The exchange issue date changed during earnings capture')
    return save_record(path, {'trial': TRIAL, 'policy': POLICY, 'protocol_sha256': policy['sha256'],
                              'paired_sha256': pair['sha256'], 'issued_on': issued.isoformat(),
                              'generated_at': timestamp.isoformat(), 'price_data_through': cutoff.isoformat(),
                              'evidence_sha256': {name: file_digest(file) for name, file in evidence_files.items()},
                              'horizons': horizons})


def checked_earnings_batch(path, policy):
    record = checked_record(path)
    timestamp = datetime.fromisoformat(record['generated_at'])
    if (record['policy'] != POLICY or record['protocol_sha256'] != policy['sha256']
            or record['issued_on'] != path.stem or timestamp.tzinfo is None
            or timestamp.astimezone(EXCHANGE_TIME).date().isoformat() != path.stem
            or timestamp < datetime.fromisoformat(policy['locked_at'])):
        raise ValueError('Earnings forecast does not belong to this locked policy and issue date')
    return record


def score_earnings(policy, batches, closes, sessions):
    results = {}
    for horizon, days in policy['horizons'].items():
        scored = defaultdict(list)
        exits = dict.fromkeys(ARMS, -1)
        pending = defaultdict(int)
        missing = defaultdict(int)
        for batch in sorted(batches, key=lambda item: item['issued_on']):
            entry = bisect_right(sessions, date.fromisoformat(batch['issued_on']))
            end = entry + days
            for name in ARMS:
                eligible = [(symbol, row) for symbol, row in batch['horizons'][horizon].items() if name in row['arms']]
                if entry <= exits[name] or not eligible:
                    continue
                if end >= len(sessions):
                    pending[name] += len(eligible)
                    continue
                exits[name] = end
                rows = []
                for symbol, forecast in eligible:
                    stock = closes.get(symbol, {})
                    if sessions[entry] not in stock or sessions[end] not in stock:
                        missing[name] += 1
                        continue
                    actual = outcome_label(stock[sessions[end]] / stock[sessions[entry]] - 1,
                                           policy['hold_band_pct'][horizon] / 100)
                    rows.append((forecast['arms'][name]['action'], {b: forecast[b] for b in BASELINES}, actual))
                if rows:
                    scored[name].append(rows)
        result = {}
        for name in ARMS:
            blocks = scored[name]
            matched = [row for block in blocks for row in block]
            candidate_rate = percentage(sum(action == actual for action, _, actual in matched), len(matched))
            base_rates = {b: percentage(sum(base[b] == actual for _, base, actual in matched), len(matched)) for b in BASELINES}
            predicted = Counter(candidate for candidate, _, _ in matched)
            observed = Counter(actual for _, _, actual in matched)
            correct = Counter(candidate for candidate, _, actual in matched if candidate == actual)
            bounds = {}
            for benchmark in BASELINES:
                deltas = [fmean(int(candidate == actual) - int(base[benchmark] == actual)
                                for candidate, base, actual in block) for block in blocks]
                lower = anytime_lower_bound([(delta + 1) / 2 for delta in deltas],
                                            comparisons=len(ARMS) * len(BASELINES) * len(HORIZONS))
                bounds[benchmark] = None if lower is None else 2 * lower - 1
            result[name] = {'matched_calls': len(matched), 'settled_windows': len(blocks), 'pending_calls': pending[name],
                            'missing_endpoints': missing[name], 'accuracy_pct': candidate_rate, 'baseline_pct': base_rates,
                            'precision_pct': {a: percentage(correct[a], predicted[a]) for a in ACTIONS},
                            'recall_pct': {a: percentage(correct[a], observed[a]) for a in ACTIONS},
                            'lower_lift_bound_pp': {b: v * 100 if v is not None else None for b, v in bounds.items()},
                            'first_milestone_met': bool(matched and not missing[name] and all(v > 0 for v in bounds.values())
                                and candidate_rate - max(base_rates.values()) >= 100 * policy['minimum_lift'])}
        results[horizon] = result
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-trial', required=True, type=Path)
    parser.add_argument('--earnings-trial', required=True, type=Path)
    sub = parser.add_subparsers(dest='mode', required=True)
    lock = sub.add_parser('lock')
    lock.add_argument('prices', type=Path)
    lock.add_argument('replay', type=Path)
    capture = sub.add_parser('capture')
    for arg in ('batch', 'ledger', 'prices'):
        capture.add_argument(arg, type=Path)
    for arg in ('filings', 'revenue-previews', 'profit-previews', 'guidance'):
        capture.add_argument('--' + arg, required=True, type=Path)
    score = sub.add_parser('score')
    score.add_argument('prices', type=Path)
    score.add_argument('--calendar', required=True, type=Path, help='CSV of independently confirmed exchange sessions')
    args = parser.parse_args()
    if args.mode == 'lock':
        result = lock_selector(args.earnings_trial, checked_record(args.base_trial / PROTOCOL), args.prices, args.replay)
        print(json.dumps({k: result[k] for k in ('policy', 'locked_at', 'fit_month', 'sha256')}, indent=2))
    elif args.mode == 'capture':
        evidence = {name: getattr(args, name) for name in ('filings', 'revenue_previews', 'profit_previews', 'guidance')}
        result = capture_earnings(args.earnings_trial, args.base_trial, args.batch, args.ledger, args.prices, evidence)
        print(json.dumps({'issued_on': result['issued_on'], 'coverage': {
            h: {'selector_calls': len(rows), 'with_earnings_arm': sum(bool(v['arms']) for v in rows.values())}
            for h, rows in result['horizons'].items()}}, indent=2))
    else:
        from scripts.validate_signal_accuracy import read_prices

        policy = checked_record(args.earnings_trial / SELECTOR_FILE)
        calendar = read_prices(args.calendar)
        if len(calendar) != 1:
            parser.error('Supply one independently confirmed benchmark series as the exchange calendar')
        histories = read_prices(args.prices)
        # A calendar can contain sessions beyond the current archive. Only closed sessions
        # with real prices in the independent stock archive can settle outcomes.
        through = max((day for rows in histories.values() for day in rows), default=date.min)
        sessions = sorted(day for day in next(iter(calendar.values())) if day <= through)
        records = [checked_earnings_batch(p, policy) for p in sorted(args.earnings_trial.glob('20??-??-??.json'))]
        print(json.dumps(score_earnings(policy, records, histories, sessions), indent=2))


if __name__ == '__main__':
    main()
