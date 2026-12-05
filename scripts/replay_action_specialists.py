"""Audit separate Sell and Hold decisions against dated NSE probability replays."""

import argparse
import csv
import hashlib
import json
from datetime import date
from math import isclose, log, sqrt
from pathlib import Path
from statistics import stdev

import numpy as np

from replay_market_accuracy import HORIZONS, load_prices

from alpha.signal_action_specialists import ActionCase, replay_action_specialists
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_probabilities import BLEND_MODEL


VOLATILITY_SESSIONS = 20


def file_hash(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def recent_volatility(history, sessions, horizon):
    if len(sessions) != VOLATILITY_SESSIONS + 1 or any(day not in history for day in sessions):
        return None
    levels = [log(history[day]["close"]) for day in sessions]
    return stdev(after - before for before, after in zip(levels, levels[1:])) * sqrt(horizon)


def load_cases(path, histories, sessions, positions, horizon, band):
    rows = {}
    cases = []
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            issued, entry, settled = (date.fromisoformat(row[field]) for field in ("issued_on", "entry_on", "settled_on"))
            symbol = row["symbol"]
            key = (symbol, issued)
            if key in rows or symbol not in histories or not issued < entry < settled:
                raise ValueError(f"Invalid or repeated forecast for {symbol} on {issued}")
            rows[key] = row
            raw = [row[f"{BLEND_MODEL}_{action}"] for action in ACTIONS]
            if not any(raw):
                row["research_reason"] = "original_probabilities_unavailable"
                continue
            probabilities = np.array([float(value) for value in raw])
            if not np.isfinite(probabilities).all() or np.any(probabilities < 0) or not isclose(probabilities.sum(), 1):
                raise ValueError(f"Invalid probabilities for {symbol} on {issued}")
            index = positions[issued]
            history = histories[symbol]
            observed = history[settled]["close"] / history[entry]["close"] - 1
            trailing = history[issued]["close"] / history[sessions[max(0, index - horizon)]]["close"] - 1
            if (index < horizon or positions[entry] != index + 1
                    or positions[settled] != positions[entry] + horizon
                    or not isclose(float(row["realized_return"]), observed, abs_tol=1e-12)
                    or not isclose(float(row["past_same_horizon_return"]), trailing, abs_tol=1e-12)
                    or row["actual"] != outcome_label(observed, band)):
                raise ValueError(f"Forecast dates or returns disagree with the source for {symbol} on {issued}")
            vol = recent_volatility(history, sessions[max(0, index - VOLATILITY_SESSIONS):index + 1], horizon)
            if vol is None:
                row["research_reason"] = "incomplete_volatility_history"
                continue
            cases.append(ActionCase(symbol, issued, settled, observed, trailing, vol, probabilities))
    return cases, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("baseline", type=Path, help="Output directory from --probability-only")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    baseline = json.loads((args.baseline / "backtest.json").read_text(encoding="utf-8"))
    digest = file_hash(args.prices)
    if digest != baseline["prices_sha256"]:
        parser.error("Prices must match the archived probability replay input checksum")
    histories = load_prices(args.prices, date.fromisoformat(baseline["data_from"]), date.fromisoformat(baseline["data_through"]))
    sessions = sorted({day for history in histories.values() for day in history})
    positions = {day: index for index, day in enumerate(sessions)}
    report = {key: baseline[key] for key in ("source", "prices_sha256", "data_from", "data_through", "holdout_from")}
    report["horizons"] = {}
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon, window in HORIZONS.items():
        band = HOLD_BAND_PCT[horizon]
        source = args.baseline / f"{horizon}-calls.csv"
        cases, rows = load_cases(source, histories, sessions, positions, window, band / 100)

        def observe(case, forecasts, selected, reason):
            row = rows[(case.symbol, case.issued_on)]
            if forecasts is not None:
                row.update({f"specialist_{action}": float(value) for action, value in zip(ACTIONS, forecasts)})
            row.update({"horizon_volatility": case.horizon_volatility, "research_action": selected, "research_reason": reason})

        result = replay_action_specialists(cases, band, observe=observe)
        result.update({
            "input_forecasts_sha256": file_hash(source),
            "eligible_calls": len(rows),
            "all_no_calls": sum(not row.get("research_action") for row in rows.values()),
        })
        result["selected_coverage_pct"] = percentage(len(rows) - result["all_no_calls"], len(rows))
        report["horizons"][horizon] = result
        selected = result["on_same_selected_calls"]["specialists"]["overall"]
        print(horizon, selected, "eligible", len(rows), flush=True)
        with (args.output / f"{horizon}-calls.csv").open("w", encoding="utf-8", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=sorted({key for row in rows.values() for key in row}))
            writer.writeheader()
            writer.writerows(rows.values())
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
