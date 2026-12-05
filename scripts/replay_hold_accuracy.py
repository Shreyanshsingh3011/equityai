"""Walk-forward evaluation of an independent Hold model and a frozen issuance policy."""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_hold_specialist import HOLD, POLICY, fit_hold, replace_hold
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_probabilities import walk_forward_probabilities
from scripts.paper_forecast_ledger import file_digest
from scripts.paper_signal_trial import MIN_COVERAGE
from scripts.replay_breakout_events import event_replay
from scripts.replay_chart_structure import INCUMBENTS, score
from scripts.replay_market_accuracy import HORIZONS, load_prices, resolve_period
from scripts.verify_probability_target import anytime_lower_bound


TARGET = .90
HOLD_THRESHOLDS = (.15, .20, .25, .30, .35, .40, .45, .50)
ISSUE_THRESHOLDS = tuple(i / 100 for i in range(30, 96, 5))
MIN_CALIBRATION_CALLS = 30
MIN_CALIBRATION_WINDOWS = 6


def action(probabilities, hold_threshold=None):
    if hold_threshold is None:
        return int(probabilities.argmax())
    if probabilities[HOLD] >= hold_threshold:
        return HOLD
    return max((idx for idx, name in enumerate(ACTIONS) if name != "hold"), key=probabilities.__getitem__)


def decision_metrics(rows, band):
    matrix = {name: dict.fromkeys(ACTIONS, 0) for name in ACTIONS}
    for call, selected, _ in rows:
        actual = outcome_label(call.stock_return, band)
        matrix[ACTIONS[selected]][actual] += 1
    recall = {
        name: percentage(matrix[name][name], sum(row[name] for row in matrix.values()))
        for name in ACTIONS
    }
    return {
        "calls": len(rows),
        "accuracy_pct": percentage(sum(matrix[name][name] for name in ACTIONS), len(rows)),
        "balanced_accuracy_pct": fmean(recall.values()) if None not in recall.values() else None,
        "recall_pct": recall,
        "precision_pct": {name: percentage(matrix[name][name], sum(matrix[name].values())) for name in ACTIONS},
        "confusion_matrix_predicted_by_observed": matrix,
    }


def by_window(rows, band):
    windows = defaultdict(list)
    for call, selected, _ in rows:
        windows[call.issued_on].append(ACTIONS[selected] == outcome_label(call.stock_return, band))
    return [fmean(hits) for hits in windows.values()]


def proposed(rows, hold_threshold):
    return [(call, action(choices["hold_specialist"], hold_threshold), choices["hold_specialist"]) for call, choices in rows]


def pick_hold_threshold(development, band):
    default = decision_metrics(proposed(development, None), band)
    if default["balanced_accuracy_pct"] is None:
        return None
    selected = None
    best = default["balanced_accuracy_pct"]
    for threshold in HOLD_THRESHOLDS:
        metrics = decision_metrics(proposed(development, threshold), band)
        if metrics["balanced_accuracy_pct"] > best and metrics["accuracy_pct"] >= default["accuracy_pct"]:
            selected, best = threshold, metrics["balanced_accuracy_pct"]
    return selected


def lock_action_thresholds(rows, band):
    minima = {}
    for i, name in enumerate(ACTIONS):
        candidates = [(call, selected, values) for call, selected, values in rows if selected == i]
        for threshold in ISSUE_THRESHOLDS:
            qualifying = [row for row in candidates if row[2][i] >= threshold]
            rates = by_window(qualifying, band)
            if len(qualifying) < MIN_CALIBRATION_CALLS or len(rates) < MIN_CALIBRATION_WINDOWS:
                continue
            accuracy = decision_metrics(qualifying, band)["accuracy_pct"]
            if accuracy > 100 * TARGET and fmean(rates) > TARGET:
                minima[name] = threshold
                break
    return minima


def issued_report(final, minima, eligible, band):
    issued = [row for row in final if row[2][row[1]] >= minima.get(ACTIONS[row[1]], float("inf"))]
    rates = by_window(issued, band)
    lower = anytime_lower_bound(rates)
    measured = decision_metrics(issued, band)
    return {
        **measured,
        "minimum_model_score_by_action": {name: minima.get(name) for name in ACTIONS},
        "coverage_pct": percentage(len(issued), eligible),
        "no_call": eligible - len(issued),
        "window_balanced_accuracy_pct": 100 * fmean(rates) if rates else None,
        "confidence_lower_bound_pct": 100 * lower if lower is not None else None,
        "decision_windows": len(rates),
        "historical_target_met": bool(
            eligible and len(issued) / eligible >= MIN_COVERAGE and lower is not None and lower > TARGET
            and measured["accuracy_pct"] > 100 * TARGET
        ),
    }


def hold_probability_replay(train, test, horizon, sessions, band_pct):
    incumbent = INCUMBENTS[horizon]
    observed = {}
    walk_forward_probabilities(
        test, train, band_pct, sessions,
        observe=lambda call, forecasts: observed.update({id(call): forecasts[incumbent]}),
    )
    band = band_pct / 100
    monthly = defaultdict(list)
    for call in test:
        monthly[call.issued_on.replace(day=1)].append(call)
    history = [*train, *test]
    matches = []
    for month, block in sorted(monthly.items()):
        specialist = fit_hold(history, month, band, sessions)
        if specialist is None:
            continue
        for call in block:
            original = observed.get(id(call))
            if original is None:
                continue
            hold = specialist.predict(call.inputs | call.context)
            if hold is not None:
                matches.append((call, {"incumbent": original, "hold_specialist": replace_hold(original, hold)}))
    return matches


def replay_hold_accuracy(train, test, details, horizon, sessions, band_pct, evaluation_from):
    incumbent = INCUMBENTS[horizon]
    band = band_pct / 100
    matches = hold_probability_replay(train, test, horizon, sessions, band_pct)
    development = [(call, choices) for call, choices in matches if call.settled_on < evaluation_from]
    final = [(call, choices) for call, choices in matches if call.issued_on >= evaluation_from]
    eligible = sum(call.issued_on >= evaluation_from for call in test)
    hold_threshold = pick_hold_threshold(development, band)
    thresholds = lock_action_thresholds(proposed(development, hold_threshold), band)
    final_proposals = proposed(final, hold_threshold)
    original = {id(call): choices["incumbent"] for call, choices in final}
    for call, selected, probabilities in final_proposals:
        item = details[id(call)]
        selected_action = ACTIONS[selected]
        item.update({
            "actual": outcome_label(call.stock_return, band),
            "hold_policy_action": selected_action,
            "issued_action": selected_action
            if probabilities[selected] >= thresholds.get(selected_action, float("inf")) else "no_call",
            **{f"hold_specialist_{name}": float(probabilities[i]) for i, name in enumerate(ACTIONS)},
            **{f"incumbent_{name}": float(original[id(call)][i]) for i, name in enumerate(ACTIONS)},
        })
    return {
        "policy": POLICY,
        "incumbent_model": incumbent,
        "evaluation_from": evaluation_from,
        "development_matched_rows": len(development),
        "hold_threshold_selected_on_development": hold_threshold,
        "holdout_eligible_rows": eligible,
        "holdout_matched_rows": len(final),
        "holdout": {name: score(final, name, eligible, band_pct) for name in ("incumbent", "hold_specialist")},
        "holdout_fixed_decision": decision_metrics(final_proposals, band),
        "holdout_issued_decisions": issued_report(final_proposals, thresholds, eligible, band),
    }


def write_calls(path, rows):
    rows = list(rows)
    fields = sorted({name for row in rows for name in row})
    with path.open("w", encoding="utf-8", newline="") as handle:
        if fields:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--history-from", type=date.fromisoformat, default=date(2019, 1, 1))
    parser.add_argument("--train-from", type=date.fromisoformat, default=date(2020, 2, 1))
    parser.add_argument("--development-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--evaluation-from", type=date.fromisoformat, default=date(2025, 1, 1))
    parser.add_argument("--breakouts", action="store_true", help="Evaluate on all qualified full-candle event dates")
    args = parser.parse_args()
    histories = load_prices(args.prices, args.history_from, args.through)
    counts = Counter(day for history in histories.values() for day in history)
    if not counts or not min(counts) < args.train_from < args.development_from < args.evaluation_from < max(counts):
        parser.error("Price history must span warm-up, training, development and evaluation")
    sessions = sorted(counts)
    args.output.mkdir(parents=True, exist_ok=True)
    report = {
        "source": args.source, "prices_sha256": file_digest(args.prices), "data_from": sessions[0],
        "data_through": sessions[-1], "training_scheduled_from": args.train_from,
        "evaluation_from": args.evaluation_from, "symbols": len(histories),
        "entry": "next trading session's adjusted close", "minimum_issued_coverage_pct": 100 * MIN_COVERAGE,
        "scope": "historical research replay; no live validation", "horizons": {},
    }
    for horizon, window in HORIZONS.items():
        band = HOLD_BAND_PCT[horizon]
        train, test, details, skips, _ = resolve_period(
            histories, args.source, args.train_from, args.development_from, horizon, counts,
            include_chart_patterns=False,
        )
        results = replay_hold_accuracy(train, test, details, horizon, window, band, args.evaluation_from)
        results["excluded_price_windows"] = dict(skips)
        report["horizons"][horizon] = results
        write_calls(args.output / f"{horizon}-hold-calls.csv", (row for row in details.values() if "actual" in row))
        if args.breakouts:
            events, rows = event_replay(histories, sessions, args.evaluation_from, window, band)
            results["breakouts"] = events
            write_calls(args.output / f"{horizon}-breakout-calls.csv", rows)
        print(horizon, results["holdout_fixed_decision"]["accuracy_pct"], "fixed decision accuracy", flush=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
