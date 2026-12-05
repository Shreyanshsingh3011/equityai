"""Compare a fixed earnings-surprise adjustment with price and volume alone."""

import argparse
import csv
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_earnings import read_earnings
from alpha.signal_earnings_surprise import (
    MAX_LOG_WEIGHT, POLICY, PROFIT_METRIC, PROFIT_POLICY, PROFIT_SURPRISE_SCALE, SURPRISE_SCALE, read_surprises,
)
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_probabilities import BLEND_MODEL, summarize, walk_forward_probabilities
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_market_accuracy import HORIZONS, resolve_period
from scripts.train_stock_factors import grouped_scores, read_panel


def event_schedule(events, histories, sessions, horizon):
    plan, keyed = defaultdict(set), {}
    excluded = Counter()
    for event in events:
        if event.symbol not in histories:
            excluded["symbol_outside_price_cohort"] += 1
            continue
        index = bisect_right(sessions, event.filing.announced)
        if index >= len(sessions):
            excluded["result_after_latest_market_session"] += 1
            continue
        if index + 1 + horizon >= len(sessions):
            excluded["pending_exit"] += 1
            continue
        day = sessions[index]
        key = event.symbol, day
        if key in keyed:
            raise ValueError("More than one eligible filing per symbol and decision date")
        keyed[key] = event
        plan[day].add(event.symbol)
    return plan, keyed, excluded


def adjusted_probabilities(base, weights):
    adjusted = base * weights
    return adjusted / adjusted.sum()


def forecast_arms(base, event, cutoff, profit=None):
    revenue_weights = event.effects(cutoff)
    compared = {"price_and_volume": base, "with_revenue_surprise": adjusted_probabilities(base, revenue_weights)}
    if profit is not None:
        profit_weights = profit.effects(cutoff)
        compared["with_profit_surprise"] = adjusted_probabilities(base, profit_weights)
        # Average log weights so the combination has the same maximum tilt as either input.
        compared["with_revenue_and_profit"] = adjusted_probabilities(base, np.sqrt(revenue_weights * profit_weights))
    return compared


def event_key(event):
    return event.symbol, event.filing.period_end


def replay(histories, price_info, events, horizon, *, profits=None):
    counts = Counter(day for rows in histories.values() for day in rows)
    sessions = sorted(counts)
    window = HORIZONS[horizon]
    band = HOLD_BAND_PCT[horizon]
    comparable = events if profits is None else [event for event in events if event_key(event) in profits]
    schedule, keyed, excluded = event_schedule(comparable, histories, sessions, window)
    if profits is not None:
        excluded["no_comparable_profit_preview"] += len(events) - len(comparable)
    arms = ("price_and_volume", "with_revenue_surprise")
    if profits is not None:
        arms += ("with_profit_surprise", "with_revenue_and_profit")
    source = price_info["source"]
    start = date.fromisoformat(price_info["training_scheduled_from"])
    _, sample, details, _, _ = resolve_period(
        histories, source, start, min(sessions), horizon, counts, event_schedule=schedule,
        include_chart_patterns=False,
    )
    excluded["insufficient_stock_price_history"] += len(keyed) - len(sample)
    pairs = []
    decisions = []
    if sample:
        last_month = max(call.issued_on for call in sample).replace(day=1)
        available_sessions = {day: count for day, count in counts.items() if day < last_month}
        training, _, _, _, _ = resolve_period(
            histories, source, start, date.max, horizon, available_sessions, include_chart_patterns=False,
        )

        def observe(call, probabilities):
            row = details[id(call)]
            event = keyed[(row["symbol"], call.issued_on)]
            profit = profits[event_key(event)] if profits is not None else None
            compared = forecast_arms(probabilities[BLEND_MODEL], event, call.issued_on, profit)
            pairs.append((call, compared))
            decision = {
                "symbol": event.symbol, "period_end": event.filing.period_end, "preview_published": event.published,
                "released": event.filing.announced, "decision": call.issued_on, "entry": row["entry_on"],
                "exit": call.settled_on, "expected_revenue_cr": event.expected, "reported_revenue_cr": event.reported,
                "surprise_pct": event.fraction * 100, "actual": outcome_label(call.stock_return, band / 100),
                "preview_publisher": event.publisher, "preview_source": event.source, "preview_locator": event.locator,
                "result_source": event.filing.source_url, "result_locator": event.filing.source_locator,
            }
            if profit is not None:
                decision.update({
                    "expected_owner_profit_cr": profit.expected, "reported_owner_profit_cr": profit.reported,
                    "profit_surprise_pct": 100 * profit.fraction, "profit_preview_published": profit.published,
                    "profit_preview_publisher": profit.publisher, "profit_preview_source": profit.source,
                    "profit_preview_locator": profit.locator,
                })
            for name, distribution in compared.items():
                decision[f"{name}_call"] = ACTIONS[int(distribution.argmax())]
                decision.update({f"{name}_{action}": float(value) for action, value in zip(ACTIONS, distribution)})
            decisions.append(decision)

        walk_forward_probabilities((), training, band, window, future=sample, observe_future=observe)
    excluded["no_price_model_forecast"] += len(sample) - len(pairs)
    summary = {
        "holding_sessions": window, "paired_calls": len(pairs),
        "changed_calls": sum(np.argmax(values[arms[0]]) != np.argmax(values[arms[1]]) for _, values in pairs),
        "models": {name: {**summarize(pairs, name, len(comparable), band), **grouped_scores(pairs, name, band)} for name in arms},
        "exclusions": dict(excluded),
    }
    if profits is not None:
        summary["profit_changed_from_revenue_calls"] = sum(row[f"{arms[1]}_call"] != row[f"{arms[-1]}_call"] for row in decisions)
        summary["opposing_revenue_and_profit_surprises"] = sum(row["surprise_pct"] * row["profit_surprise_pct"] < 0 for row in decisions)
    return summary, decisions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("price_replay", type=Path)
    parser.add_argument("--verified-filings", type=Path, required=True)
    parser.add_argument("--previews", type=Path, required=True)
    parser.add_argument("--profit-previews", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    metadata, histories = read_panel(args.prices, args.price_replay)
    filings = read_earnings(args.verified_filings)
    events = read_surprises(args.previews, filings)
    profits = None
    if args.profit_previews:
        profits = {event_key(event): event for event in read_surprises(args.profit_previews, filings, metric=PROFIT_METRIC)}
        if unknown := set(profits) - {event_key(event) for event in events}:
            parser.error(f"Profit previews without paired revenue previews: {sorted(unknown)}")
    result = {
        "policy": PROFIT_POLICY if profits is not None else POLICY,
        "fixed_tilt": {"maximum_log_weight": MAX_LOG_WEIGHT, "surprise_scale": SURPRISE_SCALE},
        "scope": "paired historical research using one published broker estimate per event",
        "events": len(events), "data_through": metadata["data_through"], "prices_sha256": metadata["prices_sha256"],
        "observed_volume_available": any("volume" in row for history in histories.values() for row in history.values()),
        "expectations_sha256": file_digest(args.previews), "filings_sha256": file_digest(args.verified_filings),
        "horizons": {},
    }
    if profits is not None:
        result["profit_expectations_sha256"] = file_digest(args.profit_previews)
        result["comparable_profit_events"] = len(profits)
        result["fixed_tilt"]["profit_surprise_scale"] = PROFIT_SURPRISE_SCALE
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon in HORIZONS:
        summary, pairs = replay(histories, metadata, events, horizon, profits=profits)
        result["horizons"][horizon] = summary
        if pairs:
            with (args.output / f"{horizon}-calls.csv").open("w", encoding="utf-8", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=list(pairs[0]))
                writer.writeheader()
                writer.writerows(pairs)
        changes = summary.get("profit_changed_from_revenue_calls", summary["changed_calls"])
        message = "action changes after adding profit" if profits is not None else "action changes after adding revenue"
        print(horizon, summary["paired_calls"], "matched", changes, message, flush=True)
    (args.output / "backtest.json").write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
