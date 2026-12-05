"""Print a private, dated Buy/Sell/Hold accuracy report for real market inputs."""

import argparse
from datetime import date, datetime, timedelta
from decimal import DecimalException
import json
from pathlib import Path
import re
import sys
from tempfile import mkdtemp

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.stock_chat import DISCLAIMER
from scripts.build_adjusted_closes import build as build_closes
from scripts.capture_signal_receipts import capture
from scripts.import_paper_market import read_paper_snapshot
from scripts.paper_forecast_ledger import verify_registration
from scripts.paper_signal_trial import PROTOCOL, daily_pair_capture, daily_trial
from scripts.prospective_probability import score_batch
from scripts.validate_signal_accuracy import (
    EXCHANGE_TIME,
    HOLD_BAND_PCT,
    HOLDING_SESSIONS,
    MODEL_VERSION,
    evaluate,
    read_prices,
    read_signals,
)


DEFAULT_DATA = ROOT / ".private/signal-validation"
DEFAULT_BENCHMARK = "NIFTY500TRI"
BENCHMARK_EXPORT = "nifty500tri.csv"
RECENT_DAYS = 90
HISTORY_START = date(2013, 1, 1)
CAPTURE_COHORT = "capture-cohort.json"
RAW_PRICE_INPUTS = {
    "closes": "raw-closes.csv",
    "actions": "reviewed-actions.csv",
    "review": "price-review.csv",
    "calendar": BENCHMARK_EXPORT,
}


def report_paper_forecasts(batch_paths, prices, benchmark, as_of, *, price_file_available):
    batches = {}
    invalid = 0
    registered = 0
    sessions = sorted(prices.get(benchmark, {}))
    histories = {
        symbol: {day: {"close": close} for day, close in series.items()}
        for symbol, series in prices.items() if symbol != benchmark
    }
    for path in batch_paths:
        try:
            batch = json.loads(path.read_text(encoding="utf-8"))
            timestamp = datetime.fromisoformat(batch["generated_at"])
            if timestamp.tzinfo is None:
                raise ValueError("Missing issue timezone")
            issued = timestamp.astimezone(EXCHANGE_TIME).date()
            if issued > as_of:
                continue
            if path.stem != issued.isoformat():
                raise ValueError("Filename does not match the issue date")
            if issued.isoformat() in batches:
                raise ValueError("Duplicate paper-forecast date")
            in_ledger = verify_registration(path, path.parent.parent / "paper-ledger")
            batches[issued.isoformat()] = score_batch(batch, histories, sessions=sessions)
            registered += int(in_ledger)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ZeroDivisionError):
            invalid += 1
    if not price_file_available:
        status = "waiting_for_adjusted_stock_prices"
    elif not sessions:
        status = "waiting_for_benchmark_calendar"
    elif not batches:
        status = "no_valid_batches_as_of_report"
    elif any(
        horizon["status"] == "evaluated" and horizon["accuracy"]["overall"]["calls"]
        for batch in batches.values() for horizon in batch.values()
    ):
        status = "evaluated"
    elif any(
        horizon["status"] == "evaluated" for batch in batches.values() for horizon in batch.values()
    ):
        status = "missing_price_endpoints"
    else:
        status = "awaiting_outcomes"
    return {"status": status, "batches": batches, "registered_batches": registered, "invalid_batches": invalid}


def daily_report(directory, as_of, benchmark, cost_bps, *, price_file=None):
    price_file = price_file or directory / "adjusted-closes.csv"
    receipt_paths = sorted((directory / "receipts").glob("*.json"))
    paper_paths = sorted((directory / "prospective-probabilities").glob("*.json"))
    report = {
        "as_of_ist": as_of.isoformat(),
        "model_version": MODEL_VERSION,
        "benchmark": benchmark,
        "directional_cost_bps": cost_bps,
        "market_risk": DISCLAIMER,
    }
    benchmark_history = {}
    benchmark_file = directory / BENCHMARK_EXPORT
    if benchmark == DEFAULT_BENCHMARK and benchmark_file.is_file():
        index_prices = read_prices(benchmark_file)
        if set(index_prices) != {DEFAULT_BENCHMARK}:
            raise ValueError(f"{BENCHMARK_EXPORT} must contain only {DEFAULT_BENCHMARK}")
        benchmark_history = {day: close for day, close in index_prices[benchmark].items() if day <= as_of}
        report["benchmark_file"] = {
            "sessions": len(benchmark_history),
            "latest_session": max(benchmark_history).isoformat() if benchmark_history else None,
        }
    required = []
    price_file_available = price_file.is_file()
    if not price_file_available:
        required.append("adjusted-closes.csv")
    if not receipt_paths:
        required.append("receipts/*.json")
    has_trial = (directory / "paper-trial" / PROTOCOL).is_file()
    if required and not paper_paths and not has_trial:
        return {**report, "status": "missing_market_inputs", "required": required}
    prices = {
        symbol: {day: close for day, close in history.items() if day <= as_of}
        for symbol, history in read_prices(price_file).items()
    } if price_file_available else {}
    if benchmark_history:
        supplied = prices.setdefault(benchmark, {})
        for day, close in benchmark_history.items():
            if day in supplied and supplied[day] != close:
                raise ValueError(f"{benchmark} closes disagree for {day}")
            supplied[day] = close
    paper_prices = prices
    if paper_paths:
        paper_available = price_file_available
        if not price_file_available:
            try:
                snapshot = read_paper_snapshot(directory)
                if snapshot is not None:
                    metadata, snapshot_prices = snapshot
                    if metadata["benchmark"] != benchmark:
                        raise ValueError("Paper snapshot and audit benchmark disagree")
                    through = min(as_of, date.fromisoformat(metadata["latest_price_session"]))
                    paper_prices = {
                        symbol: {day: close for day, close in rows.items() if day <= through}
                        for symbol, rows in snapshot_prices.items()
                    }
                    latest_price = max(
                        (day for symbol, rows in paper_prices.items() if symbol != benchmark for day in rows),
                        default=None,
                    )
                    paper_available = True
                    report["paper_market_data"] = {
                        "source": metadata["source"], "revision": metadata["revision"],
                        "available_through": latest_price.isoformat() if latest_price else None,
                        "cohort_size": metadata["cohort_size"],
                        "symbols_with_latest_close": sum(
                            latest_price in rows for symbol, rows in paper_prices.items() if symbol != benchmark
                        ),
                    }
            except (OSError, TypeError, ValueError, KeyError):
                report["paper_market_data"] = {"status": "invalid_snapshot"}
        report["paper_forecasts"] = report_paper_forecasts(
            paper_paths, paper_prices, benchmark, as_of, price_file_available=paper_available
        )
    if has_trial:
        try:
            trial_sessions = sorted(set(benchmark_history) | set(paper_prices.get(benchmark, {})))
            report["paper_trial"] = daily_trial(directory, paper_prices, trial_sessions, as_of)
        except (OSError, ValueError, KeyError, TypeError):
            report["paper_trial"] = {"status": "invalid_trial"}
    if required:
        return {**report, "status": "missing_market_inputs", "required": required}
    if not prices.get(benchmark):
        return {**report, "status": "no_benchmark_sessions_as_of_report"}
    recent_from = as_of - timedelta(days=RECENT_DAYS - 1)
    cohorts = {
        "older_market": (HISTORY_START, recent_from - timedelta(days=1)),
        "recent_market": (recent_from, as_of),
    }
    report.update(status="no_resolved_market_calls", cohorts={})
    archive_signals = {}
    for label, (first_day, last_day) in cohorts.items():
        cohort = {"from": first_day.isoformat(), "through": last_day.isoformat(), "horizons": {}}
        for horizon, sessions in HOLDING_SESSIONS.items():
            signals, exclusions = read_signals(receipt_paths, horizon, MODEL_VERSION, first_day, last_day)
            results = evaluate(
                signals,
                prices,
                benchmark,
                sessions,
                cost_bps,
                HOLD_BAND_PCT[horizon],
                earlier_signals=archive_signals.get(horizon, ()),
            )
            if label == "older_market":
                archive_signals[horizon] = signals
            count = results["buy_sell_hold"]["stock_return"]["overall"]["calls"]
            if count:
                report["status"] = "evaluated"
            cohort["horizons"][horizon] = {
                "status": "evaluated" if count else "no_resolved_market_calls",
                "holding_sessions": sessions,
                "exclusions": exclusions,
                **results,
            }
        report["cohorts"][label] = cohort
    return report


def capture_status(directory, as_of, observed_at):
    path = directory / CAPTURE_COHORT
    if not path.is_file():
        return {"status": "no_capture_cohort"}
    if as_of != observed_at.astimezone(EXCHANGE_TIME).date():
        return {"status": "report_only_for_other_date"}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        configured = data["symbols"] if isinstance(data, dict) else None
        if not isinstance(configured, list) or not configured or any(
            not isinstance(item, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9&._-]{0,31}", item.strip().upper())
            for item in configured
        ):
            return {"status": "invalid_capture_cohort"}
        symbols = sorted({item.strip().upper() for item in configured})
    except (OSError, KeyError, ValueError, TypeError):
        return {"status": "invalid_capture_cohort"}
    try:
        return capture(directory / "receipts", symbols, observed_at)
    except (OSError, ValueError, KeyError, TypeError, HTTPException, SQLAlchemyError) as error:
        # Keep the archive report available and avoid exposing connection details.
        return {"status": "capture_failed", "error_type": type(error).__name__}


def run_daily(directory, as_of, benchmark, cost_bps, observed_at):
    captured = capture_status(directory, as_of, observed_at)
    try:
        paired = daily_pair_capture(directory, as_of, benchmark)
    except (OSError, ValueError, KeyError, TypeError) as error:
        paired = {"status": "pair_capture_failed", "error_type": type(error).__name__}
    raw_paths = {kind: directory / name for kind, name in RAW_PRICE_INPUTS.items()}
    missing = [path.name for path in raw_paths.values() if not path.is_file()]
    if (directory / "adjusted-closes.csv").is_file():
        report = daily_report(directory, as_of, benchmark, cost_bps)
        preparation = {"status": "using_reviewed_adjusted_export"}
    elif missing:
        report = daily_report(directory, as_of, benchmark, cost_bps)
        preparation = {"status": "waiting_for_stock_prices", "missing_raw_files": missing}
    else:
        # Preserve the reviewed input files and reserve the canonical output for supplied exports.
        working = Path(mkdtemp(prefix="daily-prices-", dir=directory))
        derived = working / "adjusted-closes.csv"
        try:
            preparation = build_closes(**raw_paths, output=derived)
            report = daily_report(directory, as_of, benchmark, cost_bps, price_file=derived)
        finally:
            derived.unlink(missing_ok=True)
            working.rmdir()
    preparation = {"capture": captured, "prices": preparation}
    if paired is not None:
        preparation["paper_trial"] = paired
    return {**report, "preparation": preparation}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default=DEFAULT_DATA, type=Path)
    observed_at = datetime.now(EXCHANGE_TIME)
    parser.add_argument("--as-of", default=observed_at.date(), type=date.fromisoformat)
    parser.add_argument("--benchmark", default=DEFAULT_BENCHMARK, type=str.upper)
    args = parser.parse_args()
    if args.as_of < HISTORY_START:
        parser.error("as-of must be on or after 2013-01-01")
    try:
        report = run_daily(args.data_dir, args.as_of, args.benchmark, 20, observed_at)
    except (OSError, ValueError, KeyError, TypeError, DecimalException) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
