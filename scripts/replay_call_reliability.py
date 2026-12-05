"""Measure selective consensus accuracy and baselines on the same stock calls."""

import argparse
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from statistics import fmean

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_call_reliability import POLICY, TIERS, fit_call_reliability, reliability_design
from alpha.signal_outcomes import HOLD_BAND_PCT, action_accuracy, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS, VIEW_BY_ACTION
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_market_accuracy import HORIZONS
from scripts.train_stock_factors import FINAL_FROM, baseline_cases, build_cases, months_of, read_panel


BASELINES = ("always_buy", "momentum", "two_stage", "return_distribution")
LOOKBACK = timedelta(days=1096)


def tier_comparison(rows, band_pct, eligible):
    models = {
        "consensus": action_accuracy([(VIEW_BY_ACTION[ACTIONS[call]], case.stock_return)
                                      for case, _, call, _, _ in rows], band_pct),
        **{
            name: action_accuracy([(VIEW_BY_ACTION[ACTIONS[sources[name].argmax()]], case.stock_return)
                                   for case, sources, _, _, _ in rows], band_pct)
            for name in BASELINES
        },
    }
    return {
        "coverage_pct": percentage(len(rows), eligible), "decision_dates": len({row[0].issued_on for row in rows}),
        "on_same_calls": models,
    }


def evaluate(available, archived, band_pct):
    band = band_pct / 100
    cohorts = sorted(available.items())
    histories = [(case, archived[key]) for key, case in cohorts]
    final = [case for case in available.values() if case.issued_on >= FINAL_FROM]
    observations = []
    folds = {}
    for month, sample in months_of(final):
        training = [(case, sources) for case, sources in histories
                    if month - LOOKBACK <= case.issued_on and case.settled_on < month]
        model = fit_call_reliability(training, band)
        if model is None:
            continue
        pairs = [(case, archived[case.symbol, case.issued_on]) for case in sample]
        _, initial, raw = reliability_design(pairs)
        calls, fitted = model.predict(pairs)
        if not np.array_equal(initial, calls):
            raise ValueError("Reliability calibration changed a proposed action")
        observations.extend((case, sources, call, estimate, confidence)
                            for (case, sources), call, estimate, confidence in zip(pairs, calls, fitted, raw))
        folds[month.isoformat()] = {"training_calls": len(training),
                                    "latest_training_settlement": max(case.settled_on for case, _ in training).isoformat()}
    dates = Counter(row[0].issued_on for row in observations)
    weights = np.array([1 / dates[row[0].issued_on] for row in observations])
    actual = np.array([ACTIONS[row[2]] == outcome_label(row[0].stock_return, band) for row in observations])
    return {
        "eligible_calls": len(final), "calibrated_calls": len(observations), "folds": folds,
        "all_matched": tier_comparison(observations, band_pct, len(final)),
        "models": {
            name: {
                "date_weighted_binary_brier": float(np.average(
                    (np.array([row[index] for row in observations]) - actual) ** 2, weights=weights,
                )) if len(observations) else None,
                "mean_correctness_score": fmean(row[index] for row in observations) if observations else None,
                "tiers": {str(round(100 * threshold)): tier_comparison(
                    [row for row in observations if row[index] >= threshold], band_pct, len(final),
                ) for threshold in TIERS},
            }
            for name, index in (("calibrated", 3), ("raw_consensus", 4))
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    metadata, histories = read_panel(args.prices, args.baseline)
    sessions = sorted({day for history in histories.values() for day in history})
    result = {
        "policy": POLICY, "source": metadata["source"], "data_through": metadata["data_through"],
        "prices_sha256": metadata["prices_sha256"], "horizons": {},
    }
    for horizon, window in HORIZONS.items():
        band = HOLD_BAND_PCT[horizon]
        rows = build_cases(histories, sessions, date.fromisoformat(metadata["training_scheduled_from"]), window, band / 100)
        index = {(case.symbol, case.issued_on): case for case in rows}
        source = args.baseline / f"{horizon}-calls.csv"
        available, stored, _ = baseline_cases(source, index, band / 100)
        summary = evaluate(available, stored, band)
        summary["original_forecasts_sha256"] = file_digest(source)
        result["horizons"][horizon] = summary
        scored = summary["models"]["calibrated"]["tiers"]["55"]
        print(horizon, scored["on_same_calls"]["consensus"]["overall"], "coverage_pct", scored["coverage_pct"], flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
