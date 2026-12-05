"""Replay probability post-processing against saved out-of-sample predictions."""

import argparse
import csv
import hashlib
import json
import sys
from datetime import date
from math import isfinite
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, outcome_label
from alpha.signal_recalibration import HistoricalForecast, MODELS, walk_forward_recalibration


def read_forecasts(path):
    calls = []
    seen = set()
    actions = tuple(ACTION_BY_VIEW.values())
    fields = {f"{name}_{action}" for name in MODELS for action in actions}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not fields.issubset(reader.fieldnames or []):
            raise ValueError("Input must contain the saved Transformer and linear forecast columns")
        for row in reader:
            if not any(row.get(key) for key in fields):
                continue
            if any(not row.get(key) for key in fields):
                raise ValueError("A saved forecast has incomplete probabilities")
            issued = date.fromisoformat(row["issued_on"])
            entry = date.fromisoformat(row["entry_on"])
            settled = date.fromisoformat(row["settled_on"])
            observed = float(row["realized_return"])
            key = (row["symbol"], issued)
            if key in seen or not row["symbol"] or not issued < entry < settled or not isfinite(observed):
                raise ValueError("Invalid or duplicate forecast row")
            seen.add(key)
            probabilities = {
                name: np.array([float(row[f"{name}_{action}"]) for action in actions]) for name in MODELS
            }
            if any(
                not np.isfinite(values).all() or (values < 0).any() or (values > 1).any() or abs(values.sum() - 1) > 1e-6
                for values in probabilities.values()
            ):
                raise ValueError("Forecast probabilities must sum to one")
            calls.append(HistoricalForecast(row["symbol"], issued, settled, observed, probabilities))
    return calls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("forecasts", type=Path)
    parser.add_argument("--horizon", required=True, choices=HOLD_BAND_PCT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    calls = read_forecasts(args.forecasts)
    hold_band = HOLD_BAND_PCT[args.horizon]
    results = []

    def observe(row, probabilities, decision):
        results.append({
            "symbol": row.symbol, "issued_on": row.issued_on, "settled_on": row.settled_on,
            "realized_return": row.stock_return, "actual": outcome_label(row.stock_return, hold_band / 100),
            "decision_at_60_pct": ACTION_BY_VIEW[decision] if decision else "no_call",
            **dict(zip(("buy", "sell", "hold"), probabilities.tolist())),
        })

    report = walk_forward_recalibration(calls, hold_band, observe=observe)
    with args.forecasts.open("rb") as file:
        report["archive_sha256"] = hashlib.file_digest(file, "sha256").hexdigest()
    report["horizon"] = args.horizon
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if results:
        with (args.output / "calls.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(results[0]))
            writer.writeheader()
            writer.writerows(results)
    print(json.dumps({
        name: entry["accuracy"]["overall"] for name, entry in report["models"].items()
    }, indent=2))


if __name__ == "__main__":
    main()
