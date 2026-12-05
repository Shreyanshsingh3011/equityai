"""Compare broad daily metrics and Price Zones on the existing Buy/Sell/Hold targets."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from math import isclose, isfinite
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.chart_patterns import pattern_inputs
from alpha.signal_boosted_training import fit_boosted
from alpha.signal_chart_structure import chart_structure_inputs
from alpha.signal_earnings import earnings_event_inputs, earnings_snapshot, read_earnings
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_parameters import market_inputs, stock_inputs
from alpha.signal_price_zones import PREFIX, peer_breadth, zone_inputs
from alpha.signal_sector_direction import LOOKBACK, factor_inputs
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_boosted_signals import read_vix, vix_inputs, with_vix
from scripts.replay_dense_training import STEP, batches_for, fit_rows
from scripts.replay_hold_accuracy import action, decision_metrics, hold_probability_replay, pick_hold_threshold, write_calls
from scripts.replay_market_accuracy import HORIZONS, benchmark_from_history, load_prices, price_snapshot, resolve_period
from scripts.replay_sector_direction import BASE, evaluate


POLICY = "daily-price-zone-metrics-v1"
BOOST = "staggered_boost"
METRICS = "broad_metrics"
ZONES = "broad_metrics_with_zones"
BLEND = "reference_zone_blend"


class DailyFeatures:
    def __init__(self, histories, sessions, indices, filings, source):
        self.histories = histories
        self.sessions = sessions
        self.positions = {day: idx for idx, day in enumerate(sessions)}
        self.closes = {symbol: {day: row["close"] for day, row in rows.items()}
                       for symbol, rows in histories.items()}
        self.benchmark = benchmark_from_history(self.closes, sessions)
        self.index_closes = {
            symbol: np.array([rows.get(day, {}).get("close", np.nan) for day in sessions])
            for symbol, rows in indices.items()
        }
        self.filings = filings
        self.source = source
        self.days = {}

    def snapshot(self, day, symbols):
        index = self.positions[day]
        if day not in self.days:
            zones = {symbol: zone for symbol, history in self.histories.items()
                     if day in history and (zone := zone_inputs(history, self.sessions, index))}
            counts = Counter(zone[PREFIX + "primary_direction"] for zone in zones.values())
            self.days[day] = (zones, counts, {})
        zones, counts, cache = self.days[day]
        common = market_inputs(self.benchmark, self.sessions, day)
        past = self.sessions[max(0, index - 299):index + 1]
        span = slice(index - LOOKBACK, index + 1)
        nifty = self.index_closes.get("NIFTY_50")
        sectors = {name: series[span] for name, series in self.index_closes.items() if name != "NIFTY_50"}
        for symbol in symbols:
            if symbol in cache:
                continue
            history, closes = self.histories[symbol], self.closes[symbol]
            broad = price_snapshot(history, self.source, symbol, day, past, self.benchmark)
            broad.update(common)
            broad.update(stock_inputs(closes, self.benchmark, self.sessions, day))
            broad.update(pattern_inputs(closes, self.sessions, day))
            broad.update(chart_structure_inputs(history, self.sessions, index))
            if nifty is not None and index >= LOOKBACK:
                factor = factor_inputs([closes.get(d, np.nan) for d in self.sessions[span]], nifty[span], sectors)
                if factor is not None:
                    broad.update({f"index_{key}": value for key, value in factor.values.items()})
            filing, fundamentals = earnings_snapshot(self.filings.get(symbol, ()), day)
            if filing is not None:
                broad.update(fundamentals)
                broad.update(earnings_event_inputs(
                    filing, symbol, self.closes, self.benchmark, self.sessions, day,
                ))
            cache[symbol] = (
                {key: value for key, value in broad.items() if isfinite(value)},
                zones.get(symbol, {}) | peer_breadth(symbol, zones, counts),
            )
        return [cache[symbol] for symbol in symbols]


def compared_batches(batches, features, vix, holding):
    rows = {batch.day: features.snapshot(batch.day, batch.symbols) for batch in batches}
    keys = [sorted({key for values in rows.values() for row in values for key in row[i]}) for i in range(2)]
    augmented = {}
    for batch in batches:
        updated = with_vix(batch, vix, holding) if vix is not None else batch
        broad = np.array([[row[0].get(key, np.nan) for key in keys[0]] for row in rows[batch.day]])
        core = np.column_stack((batch.stock, broad))
        variants = {BOOST: batch, METRICS: replace(updated, stock=core)}
        if keys[1]:
            zones = np.array([[row[1].get(key, np.nan) for key in keys[1]] for row in rows[batch.day]])
            variants[ZONES] = replace(updated, stock=np.column_stack((core, zones)))
        augmented[batch.day] = variants
    return augmented, keys


def walk_forward(sparse, dense, augmented, references, band):
    months = defaultdict(list)
    for batch in sparse:
        if any((symbol, batch.day) in references for symbol in batch.symbols):
            months[batch.day.replace(day=1)].append(batch)
    matched, folds = [], {}
    for month, batches in sorted(months.items()):
        training = fit_rows(dense, month)
        models = {name: fit_boosted([augmented[row.day][name] for row in training], band)
                  for name in augmented[batches[0].day]}
        if any(model is None for model in models.values()):
            continue
        folds[month] = {
            "fit_rows": sum(len(batch.symbols) for batch in training),
            "fit_dates": len(training),
            "fit_blocks": len({batch.block for batch in training}),
            "latest_settlement": max(batch.settled_on for batch in training),
        }
        for batch in batches:
            probabilities = {name: model.predict(augmented[batch.day][name])[0] for name, model in models.items()}
            for i, symbol in enumerate(batch.symbols):
                item = references.get((symbol, batch.day))
                if item is None:
                    continue
                call, reference = item
                if call.settled_on != batch.settled_on or not isclose(
                    call.stock_return, batch.returns[i], rel_tol=0, abs_tol=1e-10,
                ):
                    raise ValueError(f"Return alignment failed for {symbol} on {batch.day}")
                variants = {BASE: reference, **{name: values[i] for name, values in probabilities.items()}}
                if ZONES in variants:
                    variants[BLEND] = (reference + variants[ZONES]) / 2
                matched.append((call, variants))
    return matched, folds


def replay(histories, counts, features, args, horizon, vix):
    holding, band_pct = HORIZONS[horizon], HOLD_BAND_PCT[horizon]
    band = band_pct / 100
    train, test, details, exclusions, _ = resolve_period(
        histories, args.source, args.train_from, args.development_from, horizon, counts,
        include_chart_patterns=False,
    )
    baseline = hold_probability_replay(train, test, horizon, holding, band_pct)
    threshold = pick_hold_threshold([row for row in baseline if row[0].settled_on < args.evaluation_from], band)
    references = {(details[id(call)]["symbol"], call.issued_on): (call, variants[BASE]) for call, variants in baseline}
    sparse, dense = batches_for(histories, sorted(counts), args.train_from, holding, band, {})
    by_date = {batch.day: batch for batch in [*sparse, *dense]}
    print(f"{horizon}: preparing {len(by_date)} dated feature snapshots", flush=True)
    augmented, (broad_keys, zone_keys) = compared_batches(by_date.values(), features, vix, holding)
    print(f"{horizon}: fitting monthly models with {len(broad_keys)} broad and {len(zone_keys)} zone columns", flush=True)
    paired, folds = walk_forward(sparse, dense, augmented, references, band)
    if not paired:
        raise ValueError(f"No matched forecasts for {horizon}")
    eligible = sum(call.issued_on >= args.evaluation_from for call in test)
    summary, final = evaluate(paired, tuple(paired[0][1]), eligible, args.evaluation_from, band_pct, threshold)
    coverage = Counter()
    events = []
    momentum = []
    for call, variants in final:
        row = {**details[id(call)], "actual": outcome_label(call.stock_return, band)}
        broad, zones = features.days[call.issued_on][2][row["symbol"]]
        row["zone_ready"] = PREFIX + "primary_direction" in zones
        coverage.update(broad.keys())
        coverage.update(zones.keys())
        momentum.append((
            call, ACTIONS.index(outcome_label(row["past_same_horizon_return"], band)), None,
        ))
        for name, values in variants.items():
            row[f"{name}_action"] = ACTIONS[action(values, threshold)]
            row.update({f"{name}_{label}": float(values[i]) for i, label in enumerate(ACTIONS)})
        events.append(row)
    summary.update({
        "hold_threshold": threshold,
        "fit_months": {month.isoformat(): row for month, row in folds.items()},
        "excluded_price_windows": dict(exclusions),
        "broad_feature_order": broad_keys,
        "price_zone_feature_order": zone_keys,
        "holdout_feature_rows": dict(sorted(coverage.items())),
        "holdout_zone_ready": sum(row["zone_ready"] for row in events),
        "holdout_with_vix_close": sum(call.issued_on in vix for call, _ in final) if vix is not None else 0,
        "momentum_comparator": decision_metrics(momentum, band),
        "always_buy_comparator": decision_metrics([(call, ACTIONS.index("buy"), None) for call, _ in final], band),
    })
    return summary, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--indices", type=Path, help="Dated adjusted closes, including NIFTY_50")
    parser.add_argument("--vix", type=Path, help="Dated India VIX closes")
    parser.add_argument("--filings", type=Path, help="Dated as-reported consolidated earnings")
    parser.add_argument("--verified-filings", type=Path)
    parser.add_argument("--history-from", type=date.fromisoformat, default=date(2019, 1, 1))
    parser.add_argument("--train-from", type=date.fromisoformat, default=date(2020, 2, 1))
    parser.add_argument("--development-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--evaluation-from", type=date.fromisoformat, default=date(2025, 1, 1))
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--horizon", choices=HORIZONS, action="append")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    histories = load_prices(args.prices, args.history_from, args.through)
    counts = Counter(day for rows in histories.values() for day in rows)
    if not counts or not min(counts) < args.train_from < args.development_from < args.evaluation_from < max(counts):
        parser.error("Stock closes must span warm-up, training, development and evaluation")
    indices = load_prices(args.indices, args.history_from, args.through) if args.indices else {}
    if args.indices and "NIFTY_50" not in indices:
        parser.error("Index closes must contain NIFTY_50")
    filing_source = args.filings or args.verified_filings
    filings = read_earnings(filing_source, verified=args.verified_filings) if filing_source else {}
    sessions = sorted(counts)
    vix = vix_inputs(sessions, read_vix(args.vix)) if args.vix else None
    features = DailyFeatures(histories, sessions, indices, filings, args.source)
    report = {
        "policy": POLICY, "source": args.source, "prices_sha256": file_digest(args.prices),
        "data_from": min(counts), "data_through": max(counts), "symbols": len(histories),
        "development_from": args.development_from, "evaluation_from": args.evaluation_from,
        "training_step": STEP, "horizons": {},
        "optional_input_digests": {name: file_digest(path) for name, path in (
            ("indices", args.indices), ("vix", args.vix), ("filings", args.filings),
            ("verified_filings", args.verified_filings),
        ) if path},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon in args.horizon or ["long_term", "swing"]:
        result, rows = replay(histories, counts, features, args, horizon, vix)
        report["horizons"][horizon] = result
        write_calls(args.output / f"{horizon}-calls.csv", rows)
        print(horizon, result["matched_holdout"], result["selected_on_development"], flush=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
