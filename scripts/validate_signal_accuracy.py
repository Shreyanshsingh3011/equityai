"""Evaluate saved EquityAI research views on owner-supplied market history."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
import json
import math
from pathlib import Path
import sys

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/api"))

from alpha.chart_patterns import pattern_inputs
from alpha.metrics import REGISTRY
from alpha.scoring import MODEL_VERSION
from alpha.signal_calibration import SettledCall, walk_forward
from alpha.signal_confirmation import DIRECTION, MOMENTUM_SESSIONS, confirmation, confirmation_summary
from alpha.signal_decision_policy import walk_forward_decisions
from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, action_accuracy, percentage
from alpha.signal_parameter_model import ParameterCall, walk_forward_parameters
from alpha.signal_parameters import PEER_PREFIX, SNAPSHOT_VERSION, market_inputs, stock_inputs
from alpha.signal_probabilities import walk_forward_probabilities
from alpha.stock_chat import POLICY, verified_receipt


HOLDING_SESSIONS = {"swing": 20, "long_term": 63}
EXCHANGE_TIME = timezone(timedelta(hours=5, minutes=30))
DEFAULT_SETTINGS = (65, 35, 0.7)


@dataclass(frozen=True, order=True)
class Signal:
    generated_at: datetime
    symbol: str
    as_of: date
    view: str
    digest: str
    coverage: float | None = field(default=None, compare=False)
    inputs: dict[str, float] = field(default_factory=dict, compare=False)
    peer_inputs: dict[str, float] = field(default_factory=dict, compare=False)


def read_prices(path):
    prices = defaultdict(dict)
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        columns = {"symbol", "date", "adjusted_close"}
        if not columns.issubset(reader.fieldnames or []):
            raise ValueError(f"{path.name} must have symbol,date,adjusted_close headers")
        for row in reader:
            try:
                symbol = row["symbol"].strip().upper()
                session = date.fromisoformat(row["date"])
                close = float(row["adjusted_close"])
                if not symbol or not math.isfinite(close) or close <= 0:
                    raise ValueError()
                if session in prices[symbol]:
                    raise ValueError(f"duplicate price for {symbol} on {session}")
            except (ValueError, TypeError, AttributeError) as error:
                detail = str(error) or "expected a symbol, ISO date and positive close"
                raise ValueError(f"{path.name}, line {reader.line_num}: {detail}") from error
            prices[symbol][session] = close
    return prices


def receipt_values(payload):
    # Use the original API JSON to preserve numbers as hashed by the server.
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return [row["data"] for row in payload["records"] if row["kind"] == "stock_chat"]
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return payload["items"]
    if isinstance(payload, list):
        return payload
    return [payload]


def saved_parameters(receipt, timestamp, as_of):
    snapshot = receipt.get("parameter_snapshot")
    if not snapshot or snapshot["version"] != SNAPSHOT_VERSION:
        return {}
    price_day = date.fromisoformat(snapshot["price_as_of"]) if snapshot["price_as_of"] else None
    if price_day is not None and price_day > as_of:
        raise ValueError("parameter price session follows the analysis cutoff")
    # A receipt created during the session cannot use the final close for that day.
    if price_day == timestamp.date() and timestamp.time() < time(16, 0):
        return {}
    values = snapshot["values"]
    if not isinstance(values, dict) or any(
        metric not in REGISTRY or type(value) not in (float, int) or not math.isfinite(value)
        for metric, value in values.items()
    ):
        raise ValueError("invalid numerical parameters in saved snapshot")
    return values


def saved_peer_inputs(receipt, values):
    if not values:
        return {}
    ranks = receipt["parameter_snapshot"].get("sector_percentiles", {})
    if not isinstance(ranks, dict) or any(
        name not in values or type(rank) not in (int, float) or not 0 <= rank <= 1
        for name, rank in ranks.items()
    ):
        raise ValueError("invalid sector percentiles in saved snapshot")
    return {PEER_PREFIX + name: rank for name, rank in ranks.items()}


def read_signals(paths, horizon, model_version, first_day, last_day):
    signals = []
    counts = Counter()
    seen = set()
    for path in paths:
        values = receipt_values(json.loads(path.read_text(encoding="utf-8-sig")))
        for index, value in enumerate(values, 1):
            try:
                receipt = verified_receipt(json.dumps(value))
                if receipt.get("quarterly_evidence") is not None:
                    counts["excluded_quarterly_evidence_only"] += 1
                    continue
                if (
                    receipt["data_status"] != "end_of_day"
                    or receipt["illustrative"] is not False
                ):
                    counts["excluded_non_market_receipts"] += 1
                    continue
                params = receipt["parameters"]
                settings = (
                    params["bullish_above"],
                    params["bearish_below"],
                    params["minimum_coverage"],
                )
                if (
                    receipt["policy_version"] != POLICY
                    or receipt["score"]["model_version"] != model_version
                    or params["horizon"] != horizon
                    or settings != DEFAULT_SETTINGS
                ):
                    counts["excluded_other_model_or_settings"] += 1
                    continue
                timestamp = datetime.fromisoformat(receipt["generated_at"])
                if timestamp.utcoffset() is None:
                    raise ValueError("generation timestamp must include a timezone")
                timestamp = timestamp.astimezone(EXCHANGE_TIME)
                as_of = date.fromisoformat(receipt["as_of"])
                if as_of > timestamp.date():
                    raise ValueError("as-of date cannot follow the generation date")
                if not first_day <= timestamp.date() <= last_day:
                    counts["excluded_outside_holdout"] += 1
                    continue
                digest = receipt["evidence_hash"]
                if digest in seen:
                    counts["excluded_duplicate_receipts"] += 1
                    continue
                view = receipt["view"]
                if view not in {*DIRECTION, "mixed", "insufficient_evidence"}:
                    raise ValueError("unrecognized research view")
                symbol = receipt["symbol"].strip().upper()
                if not symbol:
                    raise ValueError("missing symbol")
                coverage = receipt["score"].get("coverage")
                if coverage is not None and (
                    type(coverage) not in (int, float) or not 0 <= coverage <= 1
                ):
                    raise ValueError("factor coverage must be a number between zero and one")
                seen.add(digest)
                inputs = saved_parameters(receipt, timestamp, as_of)
                peers = saved_peer_inputs(receipt, inputs)
                signals.append(Signal(timestamp, symbol, as_of, view, digest, coverage, inputs, peers))
            except (HTTPException, KeyError, ValueError, TypeError, AttributeError) as error:
                detail = (
                    "evidence hash failed. Save the original server response JSON"
                    if isinstance(error, HTTPException)
                    else str(error)
                )
                raise ValueError(f"{path.name}, receipt {index}: {detail}") from error
    return sorted(signals), dict(counts)


def return_between(prices, start, end):
    return prices[end] / prices[start] - 1


def known_price_cutoff(signal):
    # A receipt may be generated before the close on its as-of date.
    return min(signal.as_of, signal.generated_at.date() - timedelta(days=1))


def momentum_decision(prices, benchmark, sessions, signal):
    anchor = bisect_right(sessions, known_price_cutoff(signal)) - 1
    if anchor < max(MOMENTUM_SESSIONS):
        return "missing_momentum_history"
    end = sessions[anchor]
    starts = [sessions[anchor - window] for window in MOMENTUM_SESSIONS]
    if not all(day in prices for day in (*starts, end)):
        return "missing_momentum_history"
    outcomes = [
        DIRECTION[signal.view]
        * (return_between(prices, start, end) - return_between(benchmark, start, end))
        for start in starts
    ]
    return "kept" if min(outcomes) > 0 else "momentum_disagreement"


def summarize(rows, cost):
    report = {}
    for side in ("all", *DIRECTION):
        sample = [row for row in rows if side == "all" or row[0] == side]
        count = len(sample)
        price_hits = sum(DIRECTION[view] * stock > cost for view, stock, _ in sample)
        excess_hits = sum(DIRECTION[view] * excess > cost for view, _, excess in sample)
        report[side] = {
            "calls": count,
            "price_direction_hits": price_hits,
            "price_direction_accuracy_pct": percentage(price_hits, count),
            "always_up_accuracy_pct": percentage(
                sum(stock > cost for _, stock, _ in sample), count
            ),
            "benchmark_relative_hits": excess_hits,
            "benchmark_relative_accuracy_pct": percentage(excess_hits, count),
            "always_outperform_accuracy_pct": percentage(
                sum(excess > cost for _, _, excess in sample), count
            ),
        }
    return report


def resolved_windows(signals, prices, benchmark_symbol, sessions, holding_sessions, views, sample):
    benchmark = prices[benchmark_symbol]
    previous_exit = {}
    group = "directional" if views is DIRECTION else "three_way"
    for signal in signals:
        if signal.symbol == benchmark_symbol:
            raise ValueError("benchmark symbol must differ from evaluated stocks")
        if signal.view not in views:
            sample[signal.view] += 1
            continue
        if signal.generated_at.date() < sessions[0]:
            sample["benchmark_history_starts_after_receipt"] += 1
            continue
        entry = bisect_right(sessions, signal.generated_at.date())
        exit_index = entry + holding_sessions
        if entry <= previous_exit.get(signal.symbol, -1):
            sample[f"overlapping_{group}_receipts"] += 1
            continue
        # Reserve the first call's window regardless of its outcome availability.
        previous_exit[signal.symbol] = exit_index
        sample[f"nonoverlapping_{group}_calls"] += 1
        if exit_index >= len(sessions):
            sample["unmatured_or_benchmark_history_ends"] += 1
            continue
        start, end = sessions[entry], sessions[exit_index]
        stock = prices.get(signal.symbol, {})
        if start not in stock or end not in stock:
            sample["missing_stock_endpoint"] += 1
            continue
        stock_return = return_between(stock, start, end)
        relative_return = stock_return - return_between(benchmark, start, end)
        yield signal, stock, stock_return, relative_return, end


def directional_observations(signals, prices, benchmark_symbol, sessions, holding_sessions, sample):
    benchmark = prices[benchmark_symbol]
    for signal, stock, stock_return, relative_return, end in resolved_windows(
        sorted(signals), prices, benchmark_symbol, sessions, holding_sessions, DIRECTION, sample
    ):
        decision = momentum_decision(stock, benchmark, sessions, signal)
        sample[decision] += 1
        strict_decision = confirmation(
            signal.view, signal.coverage, stock, benchmark, sessions, known_price_cutoff(signal)
        )
        rules = {"incumbent"}
        if decision == "kept":
            rules.add("momentum")
        if strict_decision == "kept":
            rules.add("volatility_confirmed")
        yield SettledCall(
            signal.generated_at.date(), end, (signal.view, stock_return, relative_return), frozenset(rules)
        ), strict_decision


def parameter_observations(signals, prices, benchmark_symbol, sessions, holding_sessions, sample):
    benchmark = prices[benchmark_symbol]
    regimes = {}
    for signal, stock, stock_return, relative_return, end in resolved_windows(
        sorted(signals), prices, benchmark_symbol, sessions, holding_sessions, ACTION_BY_VIEW, sample
    ):
        inputs = signal.inputs
        context = {}
        patterns = {}
        if inputs:
            cutoff = known_price_cutoff(signal)
            if cutoff not in regimes:
                regimes[cutoff] = market_inputs(benchmark, sessions, cutoff)
            inputs = inputs | regimes[cutoff]
            context = signal.peer_inputs | stock_inputs(stock, benchmark, sessions, cutoff)
            patterns = pattern_inputs(stock, sessions, cutoff)
        yield ParameterCall(
            signal.generated_at.date(), end, signal.view, stock_return, inputs, context, patterns
        ), relative_return


def evaluate(
    signals, prices, benchmark_symbol, holding_sessions, cost_bps, hold_band_pct=None, earlier_signals=()
):
    if benchmark_symbol not in prices:
        raise ValueError(f"benchmark {benchmark_symbol} is missing from the price file")
    signals = sorted(signals)
    sessions = sorted(prices[benchmark_symbol])
    sample = Counter()
    observations = list(directional_observations(
        signals, prices, benchmark_symbol, sessions, holding_sessions, sample
    ))
    earlier_calls = [
        call for call, _ in directional_observations(
            earlier_signals, prices, benchmark_symbol, sessions, holding_sessions, Counter()
        )
    ]
    cost = cost_bps / 10_000
    issued, calibrated = walk_forward([call for call, _ in observations], earlier_calls, cost)
    baseline = [call.outcome for call, _ in observations]
    candidate = [call.outcome for call, _ in observations if "momentum" in call.rules]
    confirmed = [call.outcome for call, _ in observations if "volatility_confirmed" in call.rules]
    decisions = [(call.outcome[0], decision) for call, decision in observations]
    report = {
        "market_data_first_session": sessions[0].isoformat(),
        "market_data_last_session": sessions[-1].isoformat(),
        "eligible_receipts": len(signals),
        "sample": dict(sample),
        "candidate_retained_pct": percentage(len(candidate), len(baseline)),
        "current_model": summarize(baseline, cost),
        "momentum_confirmed_candidate": summarize(candidate, cost),
        "volatility_confirmed_candidate": {
            **confirmation_summary(decisions),
            "on_issued_calls": summarize(confirmed, cost),
        },
        "walk_forward_candidate": {**calibrated, "on_issued_calls": summarize(issued, cost)},
    }
    if hold_band_pct is not None:
        three_way_sample = Counter()
        rows = list(parameter_observations(
            signals, prices, benchmark_symbol, sessions, holding_sessions, three_way_sample
        ))
        earlier_parameters = [
            call for call, _ in parameter_observations(
                earlier_signals, prices, benchmark_symbol, sessions, holding_sessions, Counter()
            )
        ]
        report["buy_sell_hold"] = {
            "sample": dict(three_way_sample),
            "stock_return": action_accuracy(
                ((call.view, call.stock_return) for call, _ in rows), hold_band_pct
            ),
            "benchmark_relative": action_accuracy(
                ((call.view, relative_return) for call, relative_return in rows), hold_band_pct
            ),
        }
        parameters = [call for call, _ in rows]
        report["broad_parameter_candidate"] = walk_forward_parameters(parameters, earlier_parameters, hold_band_pct)
        report["baseline_gated_decision_candidate"] = walk_forward_decisions(
            parameters, earlier_parameters, hold_band_pct, holding_sessions
        )
        report["probability_forecast_candidate"] = walk_forward_probabilities(
            parameters, earlier_parameters, hold_band_pct, holding_sessions
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipts", required=True, type=Path, nargs="+")
    parser.add_argument("--prices", required=True, type=Path)
    parser.add_argument("--benchmark", required=True, type=str.upper)
    parser.add_argument("--horizon", choices=HOLDING_SESSIONS, required=True)
    parser.add_argument("--holdout-from", required=True, type=date.fromisoformat)
    parser.add_argument("--holdout-through", required=True, type=date.fromisoformat)
    parser.add_argument("--cost-bps", required=True, type=float)
    parser.add_argument("--hold-band-pct", type=float)
    parser.add_argument("--model-version", default=MODEL_VERSION)
    args = parser.parse_args()
    if args.holdout_from > args.holdout_through:
        parser.error("holdout-from must be on or before holdout-through")
    if not math.isfinite(args.cost_bps) or not 0 <= args.cost_bps <= 10_000:
        parser.error("cost-bps must be between zero and 10,000")
    hold_band_pct = args.hold_band_pct
    if hold_band_pct is None:
        hold_band_pct = HOLD_BAND_PCT[args.horizon]
    if not math.isfinite(hold_band_pct) or not 0 < hold_band_pct <= 100:
        parser.error("hold-band-pct must be greater than zero and at most 100")
    holding_sessions = HOLDING_SESSIONS[args.horizon]
    try:
        signals, exclusions = read_signals(
            args.receipts, args.horizon, args.model_version, args.holdout_from, args.holdout_through
        )
        results = evaluate(
            signals, read_prices(args.prices), args.benchmark, holding_sessions, args.cost_bps, hold_band_pct
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps({
        "status": "evaluated" if results["buy_sell_hold"]["stock_return"]["overall"]["calls"] else "no_resolved_market_calls",
        "data_provenance": "operator-supplied prices and hash-checked EquityAI receipts",
        "model_version": args.model_version,
        "policy_version": POLICY,
        "horizon": args.horizon,
        "holding_sessions": holding_sessions,
        "benchmark": args.benchmark,
        "cost_bps": args.cost_bps,
        "default_settings": {"bullish_above": 65, "bearish_below": 35, "minimum_coverage": 0.7},
        "holdout_from": args.holdout_from.isoformat(),
        "holdout_through": args.holdout_through.isoformat(),
        "exclusions": exclusions,
        **results,
    }, indent=2))


if __name__ == "__main__":
    main()
