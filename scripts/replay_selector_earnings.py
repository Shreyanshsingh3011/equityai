"""Test dated earnings inputs on the stock selector's original forecast windows."""

import argparse
import csv
import json
import sys
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from math import isfinite, tanh
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_earnings import earnings_event_inputs, read_earnings
from alpha.signal_earnings_surprise import MAX_LOG_WEIGHT, PROFIT_METRIC, read_surprises
from alpha.signal_outcomes import HOLD_BAND_PCT, action_accuracy, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS, VIEW_BY_ACTION
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_earnings_surprises import adjusted_probabilities, event_key
from scripts.replay_liquidity_pool import archived_panel, selector_forecasts
from scripts.replay_market_accuracy import HORIZONS, benchmark_from_history
from scripts.replay_regime_analogues import paired_lift
from scripts.replay_stock_selector import score
from scripts.train_stock_factors import FINAL_FROM, read_panel


POLICY = 'selector-point-in-time-event-ablation-v1'
MAX_EVENT_SESSIONS = 20
REACTION_SCALE = .03
GUIDANCE_SCALE_PP = 1.
READOUT = ('selector', 'always_buy', 'momentum')
SECTORS = {
    **dict.fromkeys(('TCS', 'INFY', 'HCLTECH', 'TECHM', 'WIPRO'), 'information_technology'),
    **dict.fromkeys(('AXISBANK', 'HDFCBANK', 'ICICIBANK', 'SBIN', 'BANKBARODA', 'CANBK', 'INDUSINDBK',
                     'KOTAKBANK', 'RBLBANK', 'YESBANK', 'PNB'), 'banks'),
}


@dataclass(frozen=True)
class Guidance:
    symbol: str
    announced: date
    midpoint_change_pp: float
    source: str


def read_guidance(path):
    records = defaultdict(list)
    seen = set()
    with path.open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            key = row['symbol'].strip().upper(), date.fromisoformat(row['announce_date'])
            before_low, before_high, after_low, after_high = (
                float(row[key]) for key in ('previous_low_pct', 'previous_high_pct', 'new_low_pct', 'new_high_pct')
            )
            urls = [urlsplit(row[key]) for key in ('source_url', 'previous_source_url')]
            if (not key[0] or key in seen or row['metric'] != 'constant_currency_revenue_growth'
                    or not row['fiscal_year'] or not row['source_locator']
                    or any(url.scheme != 'https' or not url.hostname for url in urls)
                    or any(not isfinite(n) for n in (before_low, before_high, after_low, after_high))
                    or before_low > before_high or after_low > after_high):
                raise ValueError(f'Invalid or duplicate issuer guidance for {key}')
            seen.add(key)
            records[key[0]].append(Guidance(*key, (after_low + after_high - before_low - before_high) / 2,
                                            row['source_url']))
    return {symbol: sorted(rows, key=lambda row: row.announced) for symbol, rows in records.items()}


def fresh_record(records, sessions, issue_index):
    cutoff = sessions[issue_index]
    latest = next((record for record in reversed(records) if record.announced < cutoff), None)
    if latest is None:
        return None
    reaction_index = bisect_right(sessions, latest.announced)
    return latest if 0 <= issue_index - reaction_index < MAX_EVENT_SESSIONS else None


def evidence_weights(value, scale):
    change = MAX_LOG_WEIGHT * tanh(value / scale)
    return np.exp(np.array([change, -change, 0.]))


def event_evidence(symbol, day, sessions, index, closes, benchmark, filings, revenue, profits, guidance):
    weights, trace = {}, {}
    filing = fresh_record(filings.get(symbol, ()), sessions, index)
    if filing is not None:
        key = (symbol, filing.period_end)
        for name, source in (('revenue', revenue), ('profit', profits)):
            event = source.get(key)
            if event is not None and event.filing == filing:
                weights[name] = event.effects(day)
                trace[name] = {'release': filing.announced.isoformat(), 'period_end': filing.period_end.isoformat(),
                               'expected': event.expected, 'reported': event.reported,
                               'preview_published': event.published.isoformat(), 'preview_source': event.source,
                               'result_source': filing.source_url}
        reaction = earnings_event_inputs(filing, symbol, closes, benchmark, sessions, day).get(
            'event_market_relative_reaction')
        if reaction is not None:
            weights['reaction'] = evidence_weights(reaction, REACTION_SCALE)
            trace['reaction'] = {'release': filing.announced.isoformat(), 'market_relative_return': reaction,
                                 'result_source': filing.source_url}
    revision = fresh_record(guidance.get(symbol, ()), sessions, index)
    if revision is not None:
        weights['guidance'] = evidence_weights(revision.midpoint_change_pp, GUIDANCE_SCALE_PP)
        trace['guidance'] = {'release': revision.announced.isoformat(), 'midpoint_change_pp': revision.midpoint_change_pp,
                             'result_source': revision.source}
    return weights, trace


def make_arms(anchor, weights):
    arms = {name: adjusted_probabilities(anchor, effect) for name, effect in weights.items()}
    if {'revenue', 'profit'}.issubset(weights):
        arms['revenue_profit'] = adjusted_probabilities(anchor, np.sqrt(weights['revenue'] * weights['profit']))
    return arms


def liquidity_at(histories, sessions, index):
    date_window = sessions[max(0, index - 19):index + 1]
    traded = {}
    for symbol, data in histories.items():
        values = [bar['volume'] * bar['raw_close'] for day in date_window if (bar := data.get(day))
                  and 'raw_close' in bar and 'volume' in bar and bar['volume'] > 0]
        if len(values) >= 15:
            traded[symbol] = median(values)
    ranked = sorted(traded, key=lambda name: (traded[name], name))
    return {name: ('lower', 'middle', 'upper')[3 * i // len(ranked)] for i, name in enumerate(ranked)}


def slices(groups, band):
    summary = defaultdict(dict)
    for (category, value), rows in groups.items():
        metrics = action_accuracy([(VIEW_BY_ACTION[ACTIONS[choices['selector'].argmax()]], case.stock_return)
                                   for case, choices in rows], band)
        confusion = metrics['confusion_matrix_predicted_by_observed']
        metrics['recall_pct'] = {name: percentage(confusion[name][name], sum(r[name] for r in confusion.values()))
                                 for name in ACTIONS}
        summary[category][value] = {
            'issue_dates': len({case.issued_on for case, _ in rows}),
            'selector': metrics,
        }
    return dict(summary)


def score_ablation(rows, name, band):
    comparator = ('selector', name, 'always_buy', 'momentum')
    scores = {method: score(rows, method, band, len(rows)) for method in comparator}
    return {'matched_calls': len(rows), 'issue_dates': len({case.issued_on for case, _ in rows}), 'scores': scores,
            'change_in_calls': sum(int(choices[name].argmax() != choices['selector'].argmax()) for _, choices in rows),
            'paired_lift': paired_lift(rows, name, band)}


def replay(reference, histories, filings, revenue, profits, guidance, band):
    closes = {symbol: {day: record['close'] for day, record in series.items()} for symbol, series in histories.items()}
    sessions = sorted({day for series in closes.values() for day in series})
    positions = {day: i for i, day in enumerate(sessions)}
    benchmark = benchmark_from_history(closes, sessions)
    groups, paired = defaultdict(list), defaultdict(list)
    liquidity = {}
    details = []
    final = [(case, choices) for case, choices in reference if case.issued_on >= FINAL_FROM]
    for case, choices in reference:
        if case.issued_on < FINAL_FROM and case.settled_on >= FINAL_FROM:
            continue
        day = case.issued_on
        index = positions[day]
        archive = 'evaluation' if day >= FINAL_FROM else 'development'
        weights, trace = event_evidence(case.symbol, day, sessions, index, closes, benchmark,
                                        filings, revenue, profits, guidance)
        for name, candidate in make_arms(choices['selector'], weights).items():
            paired[archive, name].append((case, {**choices, name: candidate}))
            details.append({'split': archive, 'symbol': case.symbol, 'issued_on': day.isoformat(),
                            'settled_on': case.settled_on.isoformat(), 'arm': name,
                            'base': ACTIONS[choices['selector'].argmax()], 'candidate': ACTIONS[candidate.argmax()],
                            'actual': outcome_label(case.stock_return, band / 100), 'evidence': trace})
        if archive == 'evaluation':
            if day not in liquidity:
                liquidity[day] = liquidity_at(histories, sessions, index)
            past_return = benchmark[day] / benchmark[sessions[max(0, index - 20)]] - 1
            regime = {'buy': 'rising', 'sell': 'falling', 'hold': 'mixed'}[outcome_label(past_return, .02)]
            categories = {'market': regime, 'liquidity': liquidity[day].get(case.symbol, 'unavailable'),
                          'sector': SECTORS.get(case.symbol, 'unclassified'),
                          'earnings_proximity': 'recent_reviewed_filing' if 'reaction' in weights else 'no_recent_reviewed_filing'}
            for family, value in categories.items():
                groups[family, value].append((case, choices))
    report = {
        'eligible_evaluation_calls': len(final),
        'base_evaluation': {name: score(final, name, band, len(final)) for name in READOUT},
        'selector_errors_by_group': slices(groups, band),
        'event_ablations': {split: {name: score_ablation(paired[split, name], name, band)
                                  for name in ('revenue', 'profit', 'reaction', 'guidance', 'revenue_profit')}
                            for split in ('development', 'evaluation')},
    }
    return report, details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prices', type=Path)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--filings', required=True, type=Path)
    parser.add_argument('--revenue-previews', required=True, type=Path)
    parser.add_argument('--profit-previews', required=True, type=Path)
    parser.add_argument('--guidance', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    metadata, histories = read_panel(args.prices, args.baseline)
    _, archives = archived_panel(args.prices, args.baseline)
    filings = read_earnings(args.filings)
    revenue = {event_key(event): event for event in read_surprises(args.revenue_previews, filings)}
    profits = {event_key(event): event for event in read_surprises(args.profit_previews, filings, metric=PROFIT_METRIC)}
    guidance = read_guidance(args.guidance)
    report = {'policy': POLICY, 'source': metadata['source'], 'data_through': metadata['data_through'],
              'prices_sha256': metadata['prices_sha256'], 'evaluation_from': FINAL_FROM.isoformat(),
              'evidence': {'filings': sum(map(len, filings.values())), 'revenue_previews': len(revenue),
                           'profit_previews': len(profits), 'guidance_revisions': sum(map(len, guidance.values())),
                           'sha256': {name: file_digest(getattr(args, name)) for name in
                                      ('filings', 'revenue_previews', 'profit_previews', 'guidance')}}, 'horizons': {}}
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon in HORIZONS:
        cases, stored, digest = archives[horizon]
        result, details = replay(selector_forecasts(cases, stored, horizon), histories, filings, revenue, profits,
                                 guidance, HOLD_BAND_PCT[horizon])
        result['archived_calls_sha256'] = digest
        report['horizons'][horizon] = result
        (args.output / f'{horizon}-event-calls.json').write_text(json.dumps(details, indent=2) + '\n', encoding='utf-8')
    (args.output / 'backtest.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
