"""Create a private Buy/Sell/Hold research snapshot from a dated adjusted-price panel."""
import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_outcomes import HOLD_BAND_PCT
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_parameters import market_inputs, stock_inputs
from alpha.signal_probabilities import ProbabilityInput, walk_forward_probabilities
from alpha.signal_suggestions import POLICY, suggest
from scripts.paper_forecast_ledger import file_digest
from scripts.private_audit_io import write_once
from scripts.prospective_probability import EXCHANGE_TIME, FIRST_HISTORY, FIRST_TRAINING, market_calendar
from scripts.replay_market_accuracy import HORIZONS, benchmark_from_history, load_prices, price_snapshot, resolve_period


def predict(prices, source, through):
    started = datetime.now(EXCHANGE_TIME)
    if through > started.date() or not source.strip():
        raise ValueError('Specify a nonfuture session and a data source')
    digest = file_digest(prices)
    histories = load_prices(prices, FIRST_HISTORY, through)
    sessions = market_calendar(histories)
    if len(sessions) < 300 or sessions[-1] != through:
        raise ValueError('Need at least 300 market sessions ending on the requested date')
    closes = {s: {day: bar['close'] for day, bar in series.items()} for s, series in histories.items()}
    benchmark = benchmark_from_history(closes, sessions)
    market = market_inputs(benchmark, sessions, through)
    samples, unavailable = {}, {}
    for symbol, series in sorted(closes.items()):
        stock = stock_inputs(series, benchmark, sessions, through)
        if 'stock_return_252' not in stock:
            unavailable[symbol] = 'missing_close_or_incomplete_history'
            continue
        indicators = price_snapshot(histories[symbol], source, symbol, through, sessions[-300:], benchmark)
        samples[symbol] = ProbabilityInput(through, indicators | market | stock, stock)
    if not samples:
        raise ValueError('No eligible price histories')
    names = {id(v): k for k, v in samples.items()}
    horizons = {}
    for hz, holding in HORIZONS.items():
        archived, _, _, _, _ = resolve_period(histories, source, FIRST_TRAINING, through, hz, sessions)
        items = {}

        def observe(sample, models):
            forecasts = {k: dict(zip(ACTIONS, p.tolist(), strict=True)) for k, p in models.items()}
            items[names[id(sample)]] = suggest(hz, forecasts)

        walk_forward_probabilities((), archived, HOLD_BAND_PCT[hz], holding,
                                   future=list(samples.values()), observe_future=observe)
        missing = unavailable | {s: 'insufficient_model_history' for s in samples if s not in items}
        horizons[hz] = dict(holding_sessions=holding, items=items, unavailable=missing)
    if digest != file_digest(prices):
        raise ValueError('Prices changed while fitting')
    return dict(policy=POLICY, source=source, prices_sha256=digest, as_of=through.isoformat(),
                generated_at=datetime.now(EXCHANGE_TIME).isoformat(), horizons=horizons,
                scope='Private historical research only. No orders or live recommendations.',
                entry='Next session adjusted close. Measure the return from entry over the stated sessions.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prices', type=Path)
    parser.add_argument('--source', required=True)
    parser.add_argument('--through', required=True, type=date.fromisoformat)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output file')
    result = predict(args.prices, args.source, args.through)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_once(args.output, lambda f: json.dump(result, f, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
