"""Replay sparse and staggered nonlinear stock models against the prior HOLD specialist."""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from importlib.util import find_spec
from math import isclose, isfinite, sqrt
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_boosted_training import POLICY, fit_boosted, with_direction
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label
from alpha.signal_parameter_model import ACTIONS
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_dense_training import STEP, batches_for, fit_rows
from scripts.replay_hold_accuracy import action, hold_probability_replay, pick_hold_threshold, write_calls
from scripts.replay_market_accuracy import HORIZONS, load_prices, resolve_period
from scripts.replay_sector_direction import BASE, evaluate


MODELS = (BASE, "sparse_boost", "staggered_boost", "staggered_direction", "staggered_blend")
IMPLIED = "staggered_implied_volatility"


def read_vix(path):
    closes = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"date", "index_close"}.issubset(reader.fieldnames or []):
            raise ValueError("India VIX CSV needs date and index_close")
        for row in reader:
            day = date.fromisoformat(row["date"])
            value = float(row["index_close"])
            if day in closes or not isfinite(value) or value <= 0:
                raise ValueError(f"Invalid India VIX close at {day}")
            closes[day] = value
    if not closes:
        raise ValueError("India VIX history is empty")
    return closes


def vix_inputs(sessions, close_by_date):
    values = {}
    for i, day in enumerate(sessions):
        latest = close_by_date.get(day)
        if latest is None:
            continue
        previous = close_by_date.get(sessions[i - 5]) if i >= 5 else None
        values[day] = latest, np.log(latest / previous) if previous is not None else np.nan
    return values


def with_vix(batch, history, holding):
    level, change = history.get(batch.day, (np.nan, np.nan))
    realized = 100 * batch.market_risk * sqrt(252 / holding)
    relative = np.clip(np.log(level / realized), -3, 3)
    inputs = np.r_[batch.market, np.log(level / 20), change, relative, relative * batch.market[1]]
    return replace(batch, market=inputs)


def walk_forward(sparse, dense, references, band, *, vix=None, holding=None):
    months = defaultdict(list)
    dates = {day for _, day in references}
    for batch in sparse:
        if batch.day in dates:
            months[batch.day.replace(day=1)].append(batch)
    matched, folds = [], {}
    for month, batches in sorted(months.items()):
        sparse_train, dense_train = fit_rows(sparse, month), fit_rows(dense, month)
        sparse_model = fit_boosted(sparse_train, band)
        dense_model = fit_boosted(dense_train, band, train_direction=True)
        if sparse_model is None or dense_model is None:
            continue
        implied_model = None
        if vix is not None:
            implied_model = fit_boosted([with_vix(batch, vix, holding) for batch in dense_train], band)
            if implied_model is None:
                continue
        folds[month.isoformat()] = {
            "sparse_fit_dates": len(sparse_train),
            "staggered_fit_dates": len(dense_train),
            "sparse_fit_blocks": len({batch.block for batch in sparse_train}),
            "staggered_fit_blocks": len({batch.block for batch in dense_train}),
            "latest_training_settlement": max(batch.settled_on for batch in [*sparse_train, *dense_train]),
        }
        for batch in batches:
            sparse_prob, _ = sparse_model.predict(batch)
            dense_prob, conditional = dense_model.predict(batch)
            if implied_model is not None:
                implied_prob, _ = implied_model.predict(with_vix(batch, vix, holding))
            for position, symbol in enumerate(batch.symbols):
                item = references.get((symbol, batch.day))
                if item is None:
                    continue
                call, reference = item
                if call.settled_on != batch.settled_on or not isclose(
                    call.stock_return, batch.returns[position], rel_tol=0, abs_tol=1e-10,
                ):
                    raise ValueError(f"Mismatched price outcome for {symbol} on {batch.day}")
                variants = {
                    BASE: reference,
                    "sparse_boost": sparse_prob[position],
                    "staggered_boost": dense_prob[position],
                    "staggered_direction": with_direction(reference, conditional[position]),
                    "staggered_blend": (dense_prob[position] + reference) / 2,
                }
                if implied_model is not None:
                    variants[IMPLIED] = implied_prob[position]
                matched.append((call, variants))
    return matched, folds


def replay(histories, counts, args, horizon, vix):
    holding, band_pct = HORIZONS[horizon], HOLD_BAND_PCT[horizon]
    band = band_pct / 100
    train, test, details, excluded, _ = resolve_period(
        histories, args.source, args.train_from, args.development_from, horizon, counts,
        include_chart_patterns=False,
    )
    baseline = hold_probability_replay(train, test, horizon, holding, band_pct)
    hold_threshold = pick_hold_threshold([row for row in baseline if row[0].settled_on < args.evaluation_from], band)
    references = {(details[id(call)]["symbol"], call.issued_on): (call, variants[BASE]) for call, variants in baseline}
    sparse, dense = batches_for(histories, sorted(counts), args.train_from, holding, band, {})
    paired, folds = walk_forward(sparse, dense, references, band, vix=vix, holding=holding)
    eligible = sum(call.issued_on >= args.evaluation_from for call in test)
    models = (*MODELS, IMPLIED) if vix is not None else MODELS
    scored, final = evaluate(paired, models, eligible, args.evaluation_from, band_pct, hold_threshold)
    events = []
    for call, variants in final:
        row = {**details[id(call)], "actual": outcome_label(call.stock_return, band)}
        for name, values in variants.items():
            row[f"{name}_action"] = ACTIONS[action(values, hold_threshold)]
            row.update({f"{name}_{label}": float(values[i]) for i, label in enumerate(ACTIONS)})
        events.append(row)
    scored.update(hold_threshold=hold_threshold, fit_months=folds, excluded_price_windows=dict(excluded))
    if vix is not None:
        scored["holdout_with_vix_close"] = sum(call.issued_on in vix for call, _ in final)
    return scored, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    parser.add_argument("--history-from", type=date.fromisoformat, default=date(2019, 1, 1))
    parser.add_argument("--train-from", type=date.fromisoformat, default=date(2020, 2, 1))
    parser.add_argument("--development-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--evaluation-from", type=date.fromisoformat, default=date(2025, 1, 1))
    parser.add_argument("--horizon", choices=HORIZONS, action="append")
    parser.add_argument("--vix-csv", type=Path, help="Optional dated India VIX closing levels")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if find_spec("sklearn") is None:
        parser.error("This offline replay requires scikit-learn")
    histories = load_prices(args.prices, args.history_from, args.through)
    counts = Counter(day for rows in histories.values() for day in rows)
    if not counts or not min(counts) < args.train_from < args.development_from < args.evaluation_from < max(counts):
        parser.error("Stock closes must span warm-up, training, development and evaluation")
    report = {
        "policy": POLICY, "source": args.source, "prices_sha256": file_digest(args.prices),
        "data_from": min(counts), "data_through": max(counts), "training_scheduled_from": args.train_from,
        "evaluation_from": args.evaluation_from, "staggered_training_step": STEP,
        "scope": "historical research on matched non-overlapping stock windows", "horizons": {},
    }
    vix = vix_inputs(sorted(counts), read_vix(args.vix_csv)) if args.vix_csv else None
    if args.vix_csv:
        report["vix_sha256"] = file_digest(args.vix_csv)
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon in args.horizon or ["long_term", "swing"]:
        result, rows = replay(histories, counts, args, horizon, vix)
        report["horizons"][horizon] = result
        write_calls(args.output / f"{horizon}-calls.csv", rows)
        chosen = result["selected_on_development"]
        print(horizon, result["matched_holdout"], chosen, result["holdout_decisions"][chosen]["accuracy_pct"], flush=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
