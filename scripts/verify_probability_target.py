"""Measure a frozen confidence tier on non-overlapping forward market windows."""

import argparse
import json
import sys
from bisect import bisect_right
from datetime import date, datetime, timedelta
from math import expm1, log
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_probabilities import BLEND_POLICY, POLICY
from scripts.paper_forecast_ledger import ISSUE_PROBABILITY, decision, verify_registration, verify_trace
from scripts.prospective_probability import EXCHANGE_TIME, KIND
from scripts.replay_market_accuracy import HORIZONS, load_prices
from scripts.validate_signal_accuracy import read_prices


TARGET = ISSUE_PROBABILITY
ALPHA = 0.05
TILTS = (0.25, 0.5, 1.0, 2.0, 4.0)


def batch_date(batch):
    verify_trace(batch)
    timestamp = datetime.fromisoformat(batch["generated_at"])
    if timestamp.tzinfo is None:
        raise ValueError("A forecast batch must record its issue time and timezone")
    issued = timestamp.astimezone(EXCHANGE_TIME).date()
    if date.fromisoformat(batch["price_data_through"]) >= issued:
        raise ValueError("The forecast must use prices from before issuance")
    if (batch["kind"], batch["policy"], batch["blend_policy"]) != (KIND, POLICY, BLEND_POLICY):
        raise ValueError("Score each frozen forecast policy separately")
    return issued


def qualified_views(record):
    return {
        symbol: item["experimental_view"] for symbol, item in record["items"].items()
        if decision(item) != "no_call"
    }


def anytime_lower_bound(block_rates, *, comparisons=len(HORIZONS)):
    if not block_rates:
        return None
    # For X in [0, 1], exp(tilt * X) lies below its endpoint chord.
    # Apply Ville's inequality at each tilt and Jensen's inequality to
    # the conditional block means. Split alpha across tilts and tested comparisons.
    correction = log(len(TILTS) * comparisons / ALPHA) / len(block_rates)
    rate = fmean(block_rates)
    return max(0.0, *(expm1(tilt * rate - correction) / expm1(tilt) for tilt in TILTS))


def verify_target(batches, histories, sessions):
    # Select windows from issue dates and the exchange calendar, before looking at returns.
    ordered = sorted(((batch_date(batch), batch) for batch in batches), key=lambda item: item[0])
    if len(ordered) != len({day for day, _ in ordered}):
        raise ValueError("Use only one frozen batch per issue date")
    results = {}
    for horizon, holding_sessions in HORIZONS.items():
        previous_exit = -1
        eligible = qualified_count = observed_count = hits = 0
        pending = pending_eligible = pending_qualified = overlaps = missing = 0
        block_rates = []
        for issued, batch in ordered:
            record = batch["horizons"][horizon]
            if record["hold_band_pct"] != HOLD_BAND_PCT[horizon] or record["holding_sessions"] != holding_sessions:
                raise ValueError("Use the same horizon and Hold band in every batch")
            prepared = record.get("prepared", len(record["items"]))
            if type(prepared) is not int or prepared < len(record["items"]):
                raise ValueError("The eligible count must include every saved forecast")
            qualifying = qualified_views(record)
            entry_index = bisect_right(sessions, issued)
            exit_index = entry_index + holding_sessions
            if entry_index <= previous_exit:
                overlaps += 1
                continue
            if exit_index >= len(sessions):
                pending += 1
                pending_eligible += prepared
                pending_qualified += len(qualifying)
                continue
            previous_exit = exit_index
            entry, exit_day = sessions[entry_index], sessions[exit_index]
            eligible += prepared
            qualified_count += len(qualifying)
            block_hits = block_calls = 0
            for symbol, view in qualifying.items():
                prices = histories.get(symbol, {})
                if entry not in prices or exit_day not in prices:
                    missing += 1
                    continue
                observed = prices[exit_day]["close"] / prices[entry]["close"] - 1
                block_hits += outcome_label(observed, HOLD_BAND_PCT[horizon] / 100) == ACTION_BY_VIEW[view]
                block_calls += 1
            if block_calls:
                hits += block_hits
                observed_count += block_calls
                block_rates.append(block_hits / block_calls)
        estimate = fmean(block_rates) if block_rates else None
        lower = anytime_lower_bound(block_rates)
        if missing:
            status = "missing_outcomes"
        elif lower is not None and lower > TARGET and hits / observed_count > TARGET:
            status = "target_exceeded_in_scored_windows"
        elif observed_count and (hits / observed_count <= TARGET or estimate <= TARGET):
            status = "observed_accuracy_below_target"
        elif observed_count:
            status = "insufficient_forward_evidence"
        else:
            status = "awaiting_forward_evidence" if pending else "no_qualifying_calls"
        results[horizon] = {
            "status": status, "eligible_stock_windows": eligible, "qualifying_calls": qualified_count,
            "coverage_pct": percentage(qualified_count, eligible), "scored_calls": observed_count, "correct": hits,
            "call_accuracy_pct": percentage(hits, observed_count), "scored_non_overlapping_windows": len(block_rates),
            "date_balanced_accuracy_pct": percentage(estimate, 1) if estimate is not None else None,
            "date_balanced_lower_bound_pct": percentage(lower, 1) if lower is not None else None,
            "overlapping_batches_skipped": overlaps, "pending_batches": pending,
            "pending_eligible_stock_windows": pending_eligible, "pending_qualifying_calls": pending_qualified,
            "missing_endpoints": missing,
        }
    return {"probability_tier_pct": 90, "accuracy_target_pct": 90, "bound": "one-sided time-uniform 95%", "horizons": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("batches", type=Path, nargs="+")
    parser.add_argument("--calendar", type=Path, required=True, help="CSV of verified exchange sessions")
    parser.add_argument("--ledger", type=Path, help="Check original file hashes against this registration directory")
    args = parser.parse_args()
    if args.ledger is not None:
        for path in args.batches:
            if not verify_registration(path, args.ledger):
                parser.error(f"Missing ledger registration for {path.name}")
    batches = [json.loads(path.read_text(encoding="utf-8")) for path in args.batches]
    first_date = min(batch_date(batch) for batch in batches)
    last_closed = datetime.now(EXCHANGE_TIME).date() - timedelta(days=1)
    schedules = read_prices(args.calendar)
    if len(schedules) != 1:
        parser.error("The session calendar must contain one exchange benchmark series")
    sessions = sorted(day for day in next(iter(schedules.values())) if day <= last_closed)
    histories = load_prices(args.prices, first_date, last_closed)
    print(json.dumps(verify_target(batches, histories, sessions), indent=2))


if __name__ == "__main__":
    main()
