"""Freeze private research forecasts before measuring their market outcomes."""

import argparse
import hashlib
import json
import sys
from bisect import bisect_right
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, action_accuracy, outcome_label, percentage
from alpha.signal_parameters import market_inputs, stock_inputs
from alpha.signal_probabilities import BLEND_MODEL, BLEND_POLICY, POLICY, ProbabilityInput, walk_forward_probabilities
from scripts.paper_forecast_ledger import (
    ISSUE_PROBABILITY, TRACE_POLICY, decision, decision_counts, seal_trace, verify_registration, verify_trace,
)
from scripts.private_audit_io import write_once
from scripts.replay_market_accuracy import HORIZONS, benchmark_from_history, load_prices, price_snapshot, resolve_period


EXCHANGE_TIME = timezone(timedelta(hours=5, minutes=30))
FIRST_HISTORY = date(2019, 1, 1)
FIRST_TRAINING = date(2020, 2, 1)
KIND = "prospective-price-model-v1"
VIEWS = tuple(ACTION_BY_VIEW)


def market_calendar(histories):
    return sorted({day for rows in histories.values() for day in rows})


def capture(prices, source, destination, *, now=lambda: datetime.now(EXCHANGE_TIME), ledger_directory=None):
    started_at = now().astimezone(EXCHANGE_TIME)
    issued_on = started_at.date()
    output = destination / f"{issued_on}.json"
    if output.exists():
        if ledger_directory is not None:
            register_batch(output, ledger_directory, now=now)
        return {"status": "already_captured", "path": str(output)}
    with prices.open("rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    histories = load_prices(prices, FIRST_HISTORY, issued_on - timedelta(days=1))
    sessions = market_calendar(histories)
    if len(sessions) < 300:
        raise ValueError("Price history is too short to prepare the paper forecasts")
    cutoff = sessions[-1]
    closes = {
        symbol: {day: row["close"] for day, row in series.items()}
        for symbol, series in histories.items()
    }
    benchmark = benchmark_from_history(closes, sessions)
    market = market_inputs(benchmark, sessions, cutoff)
    samples, symbols, evidence = [], {}, {}
    for symbol, series in closes.items():
        stock = stock_inputs(series, benchmark, sessions, cutoff)
        if "stock_return_252" not in stock:
            continue
        technical = price_snapshot(histories[symbol], source, symbol, cutoff, sessions[-300:], benchmark)
        sample = ProbabilityInput(issued_on, technical | market | stock, stock)
        symbols[id(sample)] = symbol
        evidence[symbol] = dict(sorted(sample.inputs.items()))
        samples.append(sample)
    horizons = {}
    for horizon, holding_sessions in HORIZONS.items():
        archived, _, _, _, _ = resolve_period(histories, source, FIRST_TRAINING, issued_on, horizon, sessions)
        items = {}

        def observe(sample, models):
            probabilities = {
                name: dict(zip(ACTION_BY_VIEW.values(), values.tolist())) for name, values in models.items()
            }
            view = VIEWS[int(models[BLEND_MODEL].argmax())]
            item = {"experimental_view": view, "probabilities": probabilities}
            item["decision"] = decision(item)
            items[symbols[id(sample)]] = item

        band = HOLD_BAND_PCT[horizon]
        report = walk_forward_probabilities(
            (), archived, band, holding_sessions, future=samples, observe_future=observe
        )
        horizons[horizon] = {
            "holding_sessions": holding_sessions, "hold_band_pct": band, "prepared": len(samples),
            "weights": report["monthly_blend_weights"].get(issued_on.replace(day=1).isoformat()),
            "items": items, "unavailable_symbols": sorted(evidence.keys() - items.keys()),
        }
    finished_at = now().astimezone(EXCHANGE_TIME)
    if finished_at.date() != issued_on:
        raise ValueError("The exchange date changed during capture. Run again for the new date.")
    batch = {
        "kind": KIND, "policy": POLICY, "blend_policy": BLEND_POLICY, "data_source": source,
        "generated_at": finished_at.isoformat(), "price_data_through": cutoff.isoformat(),
        "prices_sha256": checksum, "scope": "Private paper forecasts for prospective evaluation",
        "entry_rule": "First session close after generation date", "horizons": horizons,
        "input_evidence": evidence,
    }
    seal_trace(batch)
    destination.mkdir(parents=True, exist_ok=True)
    try:
        write_once(output, lambda file: json.dump(batch, file, indent=2))
    except FileExistsError:
        if ledger_directory is not None:
            register_batch(output, ledger_directory, now=now)
        return {"status": "already_captured", "path": str(output)}
    if ledger_directory is not None:
        register_batch(output, ledger_directory, now=now)
    return {
        "status": "captured", "path": str(output), "generated_at": batch["generated_at"],
        "price_data_through": batch["price_data_through"],
        "counts": {horizon: len(result["items"]) for horizon, result in horizons.items()},
    }


def score_batch(batch, histories, *, sessions=None):
    if batch["kind"] != KIND or batch["blend_policy"] != BLEND_POLICY:
        raise ValueError("Unsupported private paper-forecast format")
    verify_trace(batch)
    issued = datetime.fromisoformat(batch["generated_at"]).astimezone(EXCHANGE_TIME).date()
    sessions = market_calendar(histories) if sessions is None else sessions
    entry_index = bisect_right(sessions, issued)
    result = {}
    for horizon, record in batch["horizons"].items():
        end_index = entry_index + record["holding_sessions"]
        forecast_count = len(record["items"])
        counts = decision_counts(record)
        if end_index >= len(sessions):
            result[horizon] = {"status": "awaiting_outcomes", "forecasts": forecast_count, "paper_decisions": counts}
            continue
        entry, end = sessions[entry_index], sessions[end_index]
        observations = []
        at_ninety = []
        probability_errors = []
        for symbol, forecast in record["items"].items():
            prices = histories.get(symbol, {})
            if entry in prices and end in prices:
                observed = prices[end]["close"] / prices[entry]["close"] - 1
                pair = (forecast["experimental_view"], observed)
                observations.append(pair)
                probabilities = forecast["probabilities"][BLEND_MODEL]
                actual = outcome_label(observed, record["hold_band_pct"] / 100)
                probability_errors.append(sum(
                    (probabilities[action] - (action == actual)) ** 2 for action in ACTION_BY_VIEW.values()
                ))
                if decision(forecast) != "no_call":
                    at_ninety.append(pair)
        result[horizon] = {
            "status": "evaluated",
            "entry_session": entry.isoformat(),
            "exit_session": end.isoformat(),
            "missing_endpoints": forecast_count - len(observations),
            "paper_decisions": counts,
            "accuracy": action_accuracy(observations, record["hold_band_pct"]),
            "brier_score": mean(probability_errors) if observations else None,
            "at_90_coverage_pct": percentage(len(at_ninety), forecast_count),
            "at_90_accuracy": action_accuracy(at_ninety, record["hold_band_pct"])["overall"],
        }
    return result


def register_batch(path, ledger_directory, *, now=lambda: datetime.now(EXCHANGE_TIME)):
    original = path.read_bytes()
    batch = json.loads(original)
    if batch["kind"] != KIND or batch["policy"] != POLICY or batch["blend_policy"] != BLEND_POLICY:
        raise ValueError("Unsupported private paper-forecast format")
    verify_trace(batch)
    issued = datetime.fromisoformat(batch["generated_at"])
    if issued.tzinfo is None or path.stem != issued.astimezone(EXCHANGE_TIME).date().isoformat():
        raise ValueError("The saved batch needs a matching issue date and timezone")
    if date.fromisoformat(batch["price_data_through"]) >= issued.astimezone(EXCHANGE_TIME).date():
        raise ValueError("Paper forecasts must use prices from before issuance")
    if verify_registration(path, ledger_directory):
        return {"status": "already_registered", "batch": path.name}
    registered = now().astimezone(EXCHANGE_TIME)
    if registered < issued:
        raise ValueError("Paper forecast cannot be registered before its issue time")
    registration = {
        "batch": path.name, "original_sha256": hashlib.sha256(original).hexdigest(),
        "issued_at": batch["generated_at"], "registered_at": registered.isoformat(),
        "price_data_through": batch["price_data_through"], "prices_sha256": batch["prices_sha256"],
        "model_policy": batch["policy"], "blend_policy": batch["blend_policy"],
        "decision_policy": TRACE_POLICY, "minimum_issue_probability": ISSUE_PROBABILITY,
        "input_evidence_recorded_at_issue": "trace_sha256" in batch,
        "horizons": {name: decision_counts(record) for name, record in batch["horizons"].items()},
    }
    ledger_directory.mkdir(parents=True, exist_ok=True)
    try:
        write_once(ledger_directory / path.name, lambda file: json.dump(registration, file, indent=2))
    except FileExistsError:
        verify_registration(path, ledger_directory)
        return {"status": "already_registered", "batch": path.name}
    return {"status": "registered", **registration}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    save = modes.add_parser("capture")
    save.add_argument("prices", type=Path)
    save.add_argument("--source", required=True)
    save.add_argument("--output", type=Path, required=True)
    save.add_argument("--ledger", type=Path)
    score = modes.add_parser("score")
    score.add_argument("prices", type=Path)
    score.add_argument("batch", type=Path)
    register = modes.add_parser("register")
    register.add_argument("batch", type=Path)
    register.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "capture":
        result = capture(args.prices, args.source, args.output, ledger_directory=args.ledger)
    elif args.mode == "register":
        result = register_batch(args.batch, args.ledger)
    else:
        with args.batch.open(encoding="utf-8") as file:
            batch = json.load(file)
        issued = datetime.fromisoformat(batch["generated_at"]).astimezone(EXCHANGE_TIME).date()
        latest_closed_day = datetime.now(EXCHANGE_TIME).date() - timedelta(days=1)
        result = score_batch(batch, load_prices(args.prices, issued, latest_closed_day))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
