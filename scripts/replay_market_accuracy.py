"""Chronological replay of the EquityAI research model using adjusted exchange history."""

import argparse
import csv
import hashlib
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date
from math import isfinite
from pathlib import Path
from statistics import fmean

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.chart_patterns import pattern_inputs
from alpha.data import Dataset
from alpha.metrics import Context, REGISTRY, compute
from alpha.signal_decision_policy import walk_forward_decisions
from alpha.signal_earnings import earnings_event_inputs, earnings_snapshot, read_earnings, walk_forward_earnings
from alpha.signal_market_breadth import breadth_inputs, read_breadth, walk_forward_breadth
from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, action_accuracy, outcome_label, percentage
from alpha.signal_parameter_model import MIN_SCORE_MARGIN, ParameterCall, walk_forward_parameters
from alpha.signal_parameters import market_inputs, stock_inputs
from alpha.signal_probabilities import summarize as summarize_probabilities, walk_forward_probabilities
from scripts.replay_chart_structure import chart_input_observer, replay_chart_structure


HORIZONS = {"swing": 20, "long_term": 63}
VIEW_BY_ACTION = {action: view for view, action in ACTION_BY_VIEW.items()}
PRICE_FIELDS = ("close", "open", "high", "low", "volume", "date", "benchmark_close")
PRICE_METRICS = [
    metric for metric in REGISTRY.values()
    if metric.calculate is not None and set(metric.inputs).issubset(PRICE_FIELDS)
]


def load_prices(path, first, last):
    histories = defaultdict(dict)
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"symbol", "date"}.issubset(reader.fieldnames or []) or not (
            {"adjusted_close", "tr_close"} & set(reader.fieldnames)
        ):
            raise ValueError("Expected symbol, date and adjusted_close or tr_close")
        for row in reader:
            day = date.fromisoformat(row["date"])
            if not first <= day <= last:
                continue
            symbol = row["symbol"].strip()
            price = float(row.get("adjusted_close") or row["tr_close"])
            if not symbol or not isfinite(price) or price <= 0 or day in histories[symbol]:
                raise ValueError(f"Invalid or duplicate price for {symbol} on {day}")
            fields = {name: float(row[name]) for name in ("open", "high", "low", "volume", "raw_close") if row.get(name)}
            if any(not isfinite(value) or (value < 0 if name == "volume" else value <= 0)
                   for name, value in fields.items()):
                raise ValueError(f"Invalid price fields for {symbol} on {day}")
            if delivery := (row.get("deliv_pct") or "").strip():
                share = float(delivery)
                if not 0 <= share <= 100:
                    raise ValueError(f"Invalid delivery percentage for {symbol} on {day}")
                fields["delivery_pct"] = share
            histories[symbol][day] = {"date": day.isoformat(), "close": price, **fields}
    return dict(histories)


def benchmark_from_history(series, sessions):
    benchmark = {sessions[0]: 100.0}
    for before, day in zip(sessions, sessions[1:]):
        returns = [closes[day] / closes[before] for closes in series.values() if day in closes and before in closes]
        if not returns:
            raise ValueError(f"No paired benchmark prices for {day}")
        benchmark[day] = benchmark[before] * fmean(returns)
    return benchmark


def price_snapshot(history, source, symbol, signal_day, past_days, benchmark):
    latest = history[signal_day]
    # Undo the common price scale from adjustments applied after the decision date.
    scale = latest.get("raw_close", 100.0) / latest["close"]
    bars = [
        {key: value * scale if key in ("close", "open", "high", "low") else value
         for key, value in history[day].items()}
        for day in past_days if day in history
    ]
    aligned = [benchmark[day] for day in past_days if day in history]
    dataset = Dataset({"symbol": symbol, "data_status": "historical", "source_id": source}, bars, [], [])
    context = Context(dataset, np.asarray(aligned))
    available = set(bars[-1]) | {"benchmark_close"}
    registry = {}
    for metric in PRICE_METRICS:
        if set(metric.inputs).issubset(available):
            row = compute(metric, context)
            if row["value"] is not None and row["source_refs"]:
                registry[metric.id] = row["value"]
    return registry


def resolve_period(histories, source, start, holdout, horizon, session_counts, *, filings=None, breadth=None,
                   observe_inputs=None, earnings_events=False, event_schedule=None, include_chart_patterns=True):
    # The sample membership is declared by the source. Each stock participates only
    # on dates that it traded, with no fill for suspensions or missing endpoints.
    sessions = sorted(session_counts)
    stock_prices = {symbol: {day: bars[day]["close"] for day in bars} for symbol, bars in histories.items()}
    benchmark = benchmark_from_history(stock_prices, sessions)
    metrics = set()
    train, test, details = [], [], {}
    skips = Counter()
    window = HORIZONS[horizon]
    indices = range(bisect_right(sessions, start) - 1, len(sessions), window + 1)
    if event_schedule is not None:
        indices = [index for index, day in enumerate(sessions) if day in event_schedule]
    for signal_index in indices:
        if signal_index < 252:
            continue
        signal_day = sessions[signal_index]
        entry_index, exit_index = signal_index + 1, signal_index + 1 + window
        if exit_index >= len(sessions):
            skips["unsettled_scheduled_dates"] += 1
            continue
        entry, exit_day = sessions[entry_index], sessions[exit_index]
        past_days = sessions[max(0, signal_index - 299):signal_index + 1]
        market = market_inputs(benchmark, sessions, signal_day)
        symbols = stock_prices if event_schedule is None else sorted(event_schedule[signal_day])
        for symbol in symbols:
            prices = stock_prices[symbol]
            if signal_day not in prices or past_days[-253] not in prices:
                continue
            if entry not in prices or exit_day not in prices:
                skips["missing_return_endpoints"] += int(signal_day >= holdout)
                continue
            stock = stock_inputs(prices, benchmark, sessions, signal_day)
            if "stock_return_252" not in stock:
                skips["incomplete_252_session_history"] += int(signal_day >= holdout)
                continue
            registry = price_snapshot(histories[symbol], source, symbol, signal_day, past_days, benchmark)
            metrics.update(registry)
            patterns = pattern_inputs(prices, sessions, signal_day) if include_chart_patterns else {}
            actual = prices[exit_day] / prices[entry] - 1
            filing, earnings = earnings_snapshot(filings.get(symbol, ()), signal_day) if filings else (None, {})
            if filing is not None and earnings_events:
                earnings.update(earnings_event_inputs(filing, symbol, stock_prices, benchmark, sessions, signal_day))
            exchange = breadth_inputs(breadth, signal_day, stock) if breadth is not None else {}
            # The replay has no archived incumbent chat view. This placeholder is
            # used only by legacy-comparison fields that the replay does not publish.
            call = ParameterCall(
                signal_day, exit_day, "mixed", actual, registry | market | stock, stock | earnings | exchange, patterns
            )
            if observe_inputs is not None:
                observe_inputs(call, symbol)
            if signal_day < holdout:
                train.append(call)
            else:
                test.append(call)
                details[id(call)] = {
                    "symbol": symbol, "issued_on": signal_day, "entry_on": entry, "settled_on": exit_day,
                    "entry_adjusted": prices[entry], "exit_adjusted": prices[exit_day],
                    "realized_return": actual,
                    "past_same_horizon_return": prices[signal_day] / prices[sessions[signal_index - window]] - 1,
                }
                if filing is not None:
                    details[id(call)].update({
                        "filing_period_end": filing.period_end, "filing_announced": filing.announced,
                        "filing_source_url": filing.source_url, "filing_source_locator": filing.source_locator,
                    })
                    if earnings_events:
                        details[id(call)].update({key: value for key, value in earnings.items() if key.startswith("event_")})
    return train, test, details, skips, metrics


def accuracy(rows, key, band):
    return action_accuracy([(row[key], row["realized_return"]) for row in rows if row.get(key)], band)


def replay_regime_tree(train, test, details, band, sessions):
    from alpha.signal_regime_tree import fit_regime_forecasts

    months = defaultdict(list)
    for call in test:
        months[call.issued_on.replace(day=1)].append(call)
    available = sorted([*train, *test], key=lambda call: call.settled_on)
    settled = 0
    observed = []
    for month, sample in sorted(months.items()):
        while settled < len(available) and available[settled].settled_on < month:
            settled += 1
        predicted = fit_regime_forecasts(available[:settled], sample, band / 100, sessions)
        for index, probabilities in predicted.items():
            call = sample[index]
            row = details[id(call)]
            row["actual"] = outcome_label(call.stock_return, band / 100)
            row.update({f"regime_tree_{action}": float(value)
                        for action, value in zip(ACTION_BY_VIEW.values(), probabilities)})
            observed.append((call, {"regime_tree": probabilities}))
    return {
        "policy": "shallow-regime-tree-replay-v1",
        "eligible_calls": len(test),
        "tested_calls": len(observed),
        "coverage_pct": percentage(len(observed), len(test)),
        **summarize_probabilities(observed, "regime_tree", len(test), band),
    }


def replay(histories, source, start, holdout, horizon, session_counts, *, decision_policy_only=False, filings=None,
           probability_only=False, regime_tree_only=False, breadth=None, earnings_events=False,
           chart_evaluation_from=None):
    charts = {}
    observer = chart_input_observer(histories, session_counts, charts) if chart_evaluation_from else None
    train, test, details, skips, metrics = resolve_period(
        histories, source, start, holdout, horizon, session_counts, filings=filings, breadth=breadth,
        earnings_events=earnings_events, observe_inputs=observer, include_chart_patterns=observer is None,
    )
    band = HOLD_BAND_PCT[horizon]
    rows = list(details.values())
    if chart_evaluation_from:
        result = replay_chart_structure(
            train, test, details, charts, horizon, HORIZONS[horizon], band, chart_evaluation_from,
        )
        return {"horizon_sessions": HORIZONS[horizon], "chart_structure": result, "exclusions": dict(skips)}, rows

    def observe_probability(call, forecasts):
        row = details[id(call)]
        row["actual"] = outcome_label(call.stock_return, band / 100)
        for name, distribution in forecasts.items():
            for action, value in zip(ACTION_BY_VIEW.values(), distribution):
                row[f"{name}_{action}"] = float(value)

    if breadth is not None:
        result = walk_forward_breadth(test, train, band, observe=observe_probability)
        return {"horizon_sessions": HORIZONS[horizon], "breadth_comparison": result, "exclusions": dict(skips)}, rows
    if regime_tree_only:
        result = replay_regime_tree(train, test, details, band, HORIZONS[horizon])
        return {"horizon_sessions": HORIZONS[horizon], "regime_tree": result, "exclusions": dict(skips)}, rows
    if probability_only:
        result = walk_forward_probabilities(test, train, band, HORIZONS[horizon], observe=observe_probability)
        return {"horizon_sessions": HORIZONS[horizon], "probability_comparison": result, "exclusions": dict(skips)}, rows
    if filings is not None:
        candidate_key, control_key = ("with_reaction", "filing_only") if earnings_events else ("with_earnings", "price_only")

        def observe_earnings(call, candidate, control):
            details[id(call)].update({candidate_key: candidate, control_key: control})

        result = walk_forward_earnings(test, train, band, observe=observe_earnings, events=earnings_events)
        matches = [row for row in rows if candidate_key in row]
        assert accuracy(rows, candidate_key, band) == result["matched"][candidate_key]
        assert accuracy(rows, control_key, band) == result["matched"][control_key]
        matched_symbols = sorted({row["symbol"] for row in matches})
        return {
            "horizon_sessions": HORIZONS[horizon],
            "earnings_comparison": result,
            "matched_symbols": matched_symbols,
            "matched_official_filings": len({(row["symbol"], row["filing_announced"]) for row in matches
                                             if row["filing_source_url"]}),
            "matched_first_signal": min((row["issued_on"] for row in matches), default=None),
            "matched_last_outcome": max((row["settled_on"] for row in matches), default=None),
            "exclusions": dict(skips),
        }, rows
    if decision_policy_only:
        def observe_decision(call, decision):
            row = details[id(call)]
            row.update(decision)
            row["actual"] = outcome_label(call.stock_return, band / 100)

        result = walk_forward_decisions(test, train, band, HORIZONS[horizon], observe=observe_decision)
        return {
            "horizon_sessions": HORIZONS[horizon],
            "decision_policy": result,
            "last_outcome": max((row["settled_on"] for row in rows), default=None),
            "exclusions": dict(skips),
        }, rows

    def observe(call, adaptive, pair):
        row = details[id(call)]
        actual = outcome_label(call.stock_return, band / 100)
        momentum = outcome_label(row["past_same_horizon_return"], band / 100)
        row["actual"] = actual
        row["adaptive"] = adaptive[0] if adaptive[1] >= MIN_SCORE_MARGIN else None
        row["momentum"] = VIEW_BY_ACTION[momentum] if row["adaptive"] else None
        row["pattern_candidate"] = None
        row["pattern_control"] = None
        if pair is not None and min(pair[0][1], pair[1][1]) >= MIN_SCORE_MARGIN:
            row["pattern_candidate"], row["pattern_control"] = pair[0][0], pair[1][0]
            row["confirmed_patterns"] = ",".join(name.removeprefix("pattern_") for name, value in call.patterns.items() if value)

    report = walk_forward_parameters(test, train, band, observe=observe)
    annual = {}
    for year in sorted({row["issued_on"].year for row in rows}):
        cohort = [row for row in rows if row["issued_on"].year == year]
        annual[str(year)] = {
            "eligible": len(cohort),
            "adaptive": accuracy(cohort, "adaptive", band)["overall"],
            "momentum": accuracy(cohort, "momentum", band)["overall"],
        }
    primary = report["adaptive_candidate"]
    result = {
        "horizon_sessions": HORIZONS[horizon],
        "first_signal": min((row["issued_on"] for row in rows), default=None),
        "last_signal": max((row["issued_on"] for row in rows), default=None),
        "last_outcome": max((row["settled_on"] for row in rows), default=None),
        "symbols_in_holdout": len({row["symbol"] for row in rows}),
        "prior_calls": len(train),
        "eligible_test_calls": len(test),
        "reference_price_metrics": sorted(metrics),
        "exclusions": dict(skips),
        "price_model": {
            "policy": primary["policy"],
            "coverage_pct": primary["coverage_pct"],
            "accuracy": primary["on_issued_calls"],
            "momentum_on_same_calls": accuracy(rows, "momentum", band),
            "high_margin": {key: value for key, value in primary["high_margin"].items() if key != "incumbent_on_same_calls"},
        },
        "chart_patterns": report["chart_pattern_candidate"],
        "annual": annual,
    }
    assert accuracy(rows, "adaptive", band) == result["price_model"]["accuracy"]
    assert accuracy(rows, "pattern_candidate", band) == result["chart_patterns"]["candidate_on_same_calls"]
    assert accuracy(rows, "pattern_control", band) == result["chart_patterns"]["control_on_same_calls"]
    return result, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--history-from", type=date.fromisoformat, default=date(2019, 1, 1))
    parser.add_argument("--train-from", type=date.fromisoformat, default=date(2020, 2, 1))
    parser.add_argument("--holdout-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    experiment = parser.add_mutually_exclusive_group()
    experiment.add_argument("--decision-policy-only", action="store_true", help="Run the baseline-gated decision experiment")
    experiment.add_argument("--earnings-filings", type=Path, help="Test incremental value from date-stamped quarterly filings")
    experiment.add_argument("--probability-only", action="store_true", help="Compare probability forecasts and confidence coverage")
    experiment.add_argument("--regime-tree-only", action="store_true", help="Replay the shallow market-regime tree")
    experiment.add_argument("--market-breadth", type=Path, help="Test the incremental value of exchange-wide market breadth")
    experiment.add_argument(
        "--chart-structure-from", type=date.fromisoformat, metavar="FINAL_DATE",
        help="Test incremental daily chart measurements with a final evaluation starting on FINAL_DATE",
    )
    parser.add_argument("--verified-filings", type=Path, help="Overlay an issuer-source filing manifest on the archive")
    parser.add_argument("--earnings-events", action="store_true", help="Compare filing plus price reaction against filings alone")
    args = parser.parse_args()
    if (args.verified_filings or args.earnings_events) and not args.earnings_filings:
        parser.error("--verified-filings and --earnings-events require --earnings-filings")
    histories = load_prices(args.prices, args.history_from, args.through)
    counts = Counter(day for series in histories.values() for day in series)
    if not counts or not min(counts) < args.train_from < args.holdout_from < max(counts):
        parser.error("The prices must span warm-up, training and holdout dates")
    if args.chart_structure_from and not args.holdout_from < args.chart_structure_from < max(counts):
        parser.error("The chart evaluation date must follow the holdout start and precede the last price")
    with args.prices.open("rb") as source_file:
        checksum = hashlib.file_digest(source_file, "sha256").hexdigest()
    filings = read_earnings(args.earnings_filings, verified=args.verified_filings) if args.earnings_filings else None
    breadth = read_breadth(args.market_breadth) if args.market_breadth else None
    report = {
        "source": args.source,
        "prices_sha256": checksum,
        "data_from": min(counts),
        "data_through": max(counts),
        "training_scheduled_from": args.train_from,
        "holdout_from": args.holdout_from,
        "input_symbols": len(histories),
        "market_context": "equal-weight series of observed sample stock returns",
        "entry": "next trading session's adjusted close",
        "scope": "historical price-input replay; no complete filing snapshots or archived live calls",
        "horizons": {},
    }
    if filings is not None:
        with args.earnings_filings.open("rb") as source_file:
            report["earnings_sha256"] = hashlib.file_digest(source_file, "sha256").hexdigest()
        report["scope"] = "price-and-earnings replay using historical prices and date-stamped as-reported quarterly filings"
        report["filing_source_file"] = args.earnings_filings.name
        report["companies_in_filing_archive"] = len(filings)
        if args.verified_filings:
            with args.verified_filings.open("rb") as source_file:
                report["verified_filings_sha256"] = hashlib.file_digest(source_file, "sha256").hexdigest()
            report["verified_filing_source_file"] = args.verified_filings.name
            report["verified_filing_rows"] = sum(bool(filing.source_url) for rows in filings.values() for filing in rows)
    if breadth is not None:
        with args.market_breadth.open("rb") as source_file:
            report["breadth_sha256"] = hashlib.file_digest(source_file, "sha256").hexdigest()
        report["breadth_source_file"] = args.market_breadth.name
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon in HORIZONS:
        result, rows = replay(
            histories, args.source, args.train_from, args.holdout_from, horizon, counts,
            decision_policy_only=args.decision_policy_only,
            filings=filings,
            probability_only=args.probability_only,
            regime_tree_only=args.regime_tree_only,
            breadth=breadth,
            earnings_events=args.earnings_events,
            chart_evaluation_from=args.chart_structure_from,
        )
        report["horizons"][horizon] = result
        if args.chart_structure_from:
            comparison = result["chart_structure"]
            outcome = comparison["holdout"][comparison["selected_on_development"]]["accuracy"]["overall"]
        elif breadth is not None:
            outcome = result["breadth_comparison"]["models"]["with_breadth"]["accuracy"]["overall"]
        elif args.regime_tree_only:
            outcome = result["regime_tree"]["accuracy"]["overall"]
        elif args.probability_only:
            outcome = result["probability_comparison"]["models"]["return_distribution"]["accuracy"]["overall"]
        elif filings is not None:
            candidate_key = "with_reaction" if args.earnings_events else "with_earnings"
            outcome = result["earnings_comparison"]["matched"][candidate_key]["overall"]
        else:
            comparison = result["decision_policy"]["gated"] if args.decision_policy_only else result["price_model"]
            outcome = comparison["accuracy"]["overall"]
        print(horizon, outcome, flush=True)
        with (args.output / f"{horizon}-calls.csv").open("w", encoding="utf-8", newline="") as file:
            columns = sorted({column for row in rows for column in row})
            writer = csv.DictWriter(file, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
