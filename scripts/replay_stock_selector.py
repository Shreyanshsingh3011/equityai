"""Compare a disagreement-aware forecast selector on the original dated stock calls."""

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_model_selector import FEATURE_NAMES, MIN_SWITCH_GAIN, POLICY, fit_stock_selector
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_probabilities import summarize
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_market_accuracy import HORIZONS
from scripts.train_stock_factors import (
    BASELINES, FINAL_FROM, baseline_cases, build_cases, grouped_scores, months_of, read_panel,
)


INCUMBENTS = {"swing": "two_stage", "long_term": "return_distribution"}
LOOKBACK = timedelta(days=1096)
POLICIES = ("selector", "adaptive_mix")


def score(rows, name, band_pct, eligible):
    return {**summarize(rows, name, eligible, band_pct), **grouped_scores(rows, name, band_pct)}


def fit_for_month(history, month, incumbent, band):
    ready = [
        (case, probabilities)
        for case, probabilities in history
        if month - LOOKBACK <= case.issued_on and case.settled_on < month
    ]
    model = fit_stock_selector(ready, incumbent, band)
    return model, ready


def switch_evidence(rows):
    daily_gains = Counter()
    for row in rows:
        if row["switched"]:
            selected_hit = row["selected_action"] == row["actual"]
            incumbent_hit = row["incumbent_action"] == row["actual"]
            daily_gains[row["issued_on"]] += int(selected_hit) - int(incumbent_hit)
    return {
        "switch_dates": len(daily_gains),
        "improved_dates": sum(gain > 0 for gain in daily_gains.values()),
        "worsened_dates": sum(gain < 0 for gain in daily_gains.values()),
        "net_correct_calls": daily_gains.total(),
    }


def evaluate(cases, predictions, horizon, checkpoint_month):
    incumbent = INCUMBENTS[horizon]
    band_pct = HOLD_BAND_PCT[horizon]
    band = band_pct / 100
    history = [(case, predictions[key]) for key, case in cases.items()]
    test = [case for case in cases.values() if case.issued_on >= FINAL_FROM]
    matched, switches, rows = [], [], []
    folds = {}
    for month, sample in months_of(test):
        model, ready = fit_for_month(history, month, incumbent, band)
        group = [(case, predictions[case.symbol, case.issued_on]) for case in sample]
        if model is None:
            anchor = np.stack([sources[incumbent] for _, sources in group])
            proposed, mixed = anchor, anchor
            flags = np.full(len(group), False)
            lift = np.zeros(len(group))
        else:
            proposed, mixed, flags, lift = model.predict(group)
        folds[month.isoformat()] = {
            "training_calls": len(ready), "training_dates": len({case.issued_on for case, _ in ready}),
            "latest_training_settlement": max((case.settled_on.isoformat() for case, _ in ready), default=None),
            "switched": int(flags.sum()),
        }
        for (case, sources), chosen, mixture, switched, advantage in zip(group, proposed, mixed, flags, lift):
            compared = {**sources, "selector": chosen, "adaptive_mix": mixture}
            matched.append((case, compared))
            if switched:
                switches.append((case, compared))
            actual = outcome_label(case.stock_return, band)
            rows.append({
                "symbol": case.symbol, "issued_on": case.issued_on, "settled_on": case.settled_on,
                "realized_return": case.stock_return, "actual": actual,
                "incumbent_action": ACTIONS[int(sources[incumbent].argmax())],
                "selected_action": ACTIONS[int(chosen.argmax())], "switched": bool(switched),
                "estimated_switch_gain_pct_points": float(100 * advantage),
                **{f"{name}_{action}": float(value)
                   for name in (*POLICIES, *BASELINES) for action, value in zip(ACTIONS, compared[name])},
            })
    comparisons = (*POLICIES, *BASELINES)
    result = {
        "incumbent": incumbent, "matched": len(matched), "switches": len(switches),
        "switch_coverage_pct": percentage(len(switches), len(matched)),
        "paired_switch_evidence": switch_evidence(rows),
        "models": {name: score(matched, name, band_pct, len(test)) for name in comparisons},
        "switched_only": {name: score(switches, name, band_pct, len(test)) for name in comparisons},
        "folds": folds,
    }
    model, ready = fit_for_month(history, checkpoint_month, incumbent, band)
    checkpoint = None if model is None else {
        "policy": POLICY, "horizon": horizon, "incumbent": incumbent,
        "as_of": checkpoint_month.isoformat(), "training_calls": len(ready),
        "latest_training_settlement": max(case.settled_on for case, _ in ready).isoformat(),
        "decision_weights": model.decisions.tolist(), "mix_weights": model.mix.tolist(),
        "features": FEATURE_NAMES, "minimum_switch_gain": MIN_SWITCH_GAIN,
        "supported_pairs": sorted(model.supported_pairs), "class_order": ACTIONS,
    }
    return result, rows, checkpoint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    metadata, histories = read_panel(args.prices, args.baseline)
    session_days = sorted({day for rows in histories.values() for day in rows})
    start = date.fromisoformat(metadata["training_scheduled_from"])
    current_fit = date.fromisoformat(metadata["data_through"]).replace(day=1)
    report = {
        "policy": POLICY, "source": metadata["source"], "prices_sha256": metadata["prices_sha256"],
        "data_through": metadata["data_through"], "evaluation_from": FINAL_FROM.isoformat(), "horizons": {},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon, window in HORIZONS.items():
        band = HOLD_BAND_PCT[horizon] / 100
        calculated = build_cases(histories, session_days, start, window, band)
        file = args.baseline / f"{horizon}-calls.csv"
        cases, predictions, excluded = baseline_cases(file, {(row.symbol, row.issued_on): row for row in calculated}, band)
        data, rows, checkpoint = evaluate(cases, predictions, horizon, current_fit)
        data.update({"input_forecasts_sha256": file_digest(file), "excluded_missing_inputs": excluded})
        report["horizons"][horizon] = data
        if rows:
            with (args.output / f"{horizon}-calls.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        if checkpoint is not None:
            (args.output / f"{horizon}-model.json").write_text(json.dumps(checkpoint, indent=2) + "\n", encoding="utf-8")
        print(horizon, data["matched"], "matched", data["switches"], "switched", flush=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
