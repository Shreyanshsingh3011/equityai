"""Test if a longer Nifty history contributes to matched equity direction forecasts."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_market_transfer import POLICY, RECENT_DAYS, fit_market, market_exposure, market_history, transfer_direction
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_hold_accuracy import action, hold_probability_replay, pick_hold_threshold, write_calls
from scripts.replay_market_accuracy import HORIZONS, load_prices, resolve_period
from scripts.replay_sector_direction import BASE, evaluate


RECENT = "recent_index_transfer"
LONG = "long_index_transfer"
BEAR = "long_index_bearish_only"
MODELS = (BASE, RECENT, LONG, BEAR)


def beta_at(stock, prices, market_days, positions, day):
    index = positions[day]
    if index < 63:
        return None
    dates = market_days[index - 63:index + 1]
    stock_closes = np.array([stock.get(d, {}).get("close", np.nan) for d in dates])
    market_closes = np.array([prices[d] for d in dates])
    return market_exposure(stock_closes, market_closes)


def fit_summary(model):
    return {
        "training_rows": model.count, "training_blocks": model.blocks,
        "first_market_issue": model.first_issue, "latest_market_settlement": model.last_outcome,
        "historical_up_share": model.prior,
    }


def walk_forward(baseline, stock_histories, market_prices, details, window, band):
    features, outcomes, market = market_history(market_prices, window)
    days = sorted(market_prices)
    positions = {day: i for i, day in enumerate(days)}
    months = defaultdict(list)
    for call, variants in baseline:
        if call.issued_on in features:
            months[call.issued_on.replace(day=1)].append((call, variants[BASE]))
    paired, index_forecasts, folds = [], {}, {}
    for cutoff, sample in sorted(months.items()):
        recent = fit_market(market, cutoff, band, recent=True)
        long = fit_market(market, cutoff, band)
        if recent is None or long is None:
            continue
        folds[cutoff.isoformat()] = {"recent_market": fit_summary(recent), "long_market": fit_summary(long)}
        for call, original in sample:
            day = call.issued_on
            symbol = details[id(call)]["symbol"]
            beta = beta_at(stock_histories[symbol], market_prices, days, positions, day)
            if beta is None:
                continue
            if day not in index_forecasts:
                short_p, long_p = recent.chance_up(features[day]), long.chance_up(features[day])
                index_forecasts[day] = short_p, long_p, recent.evidence_shift(short_p), long.evidence_shift(long_p)
            _, _, recent_shift, long_shift = index_forecasts[day]
            paired.append((call, {
                BASE: original,
                RECENT: transfer_direction(original, recent_shift, beta),
                LONG: transfer_direction(original, long_shift, beta),
                BEAR: transfer_direction(original, min(0.0, long_shift), beta),
            }))
    return paired, index_forecasts, outcomes, folds


def measure_index(forecasts, outcomes, evaluation_from, band):
    """Score index direction on disjoint intervals with precommitted outcome bands."""
    selected = []
    previous_settlement = date.min
    for day, moves in sorted(forecasts.items()):
        if day < evaluation_from or day < previous_settlement or day not in outcomes:
            continue
        settle, observed = outcomes[day]
        previous_settlement = settle
        actual = outcome_label(observed, band)
        if actual != "hold":
            selected.append((actual == "buy", moves))
    return {
        "meaningful_non_overlapping_moves": len(selected),
        "always_up_pct": percentage(sum(up for up, _ in selected), len(selected)),
        "recent_fit_pct": percentage(sum(up == (p[0] >= .5) for up, p in selected), len(selected)),
        "long_fit_pct": percentage(sum(up == (p[1] >= .5) for up, p in selected), len(selected)),
    }


def replay(histories, counts, market_prices, args, horizon):
    window, band_pct = HORIZONS[horizon], HOLD_BAND_PCT[horizon]
    band = band_pct / 100
    train, test, details, excluded, _ = resolve_period(
        histories, args.source, args.train_from, args.development_from, horizon, counts,
        include_chart_patterns=False,
    )
    baseline = hold_probability_replay(train, test, horizon, window, band_pct)
    threshold = pick_hold_threshold([row for row in baseline if row[0].settled_on < args.evaluation_from], band)
    paired, index_forecasts, outcomes, folds = walk_forward(baseline, histories, market_prices, details, window, band)
    eligible = sum(call.issued_on >= args.evaluation_from for call in test)
    reported, final = evaluate(paired, MODELS, eligible, args.evaluation_from, band_pct, threshold)
    rows = []
    for call, choices in final:
        row = {**details[id(call)], "actual": outcome_label(call.stock_return, band)}
        short_p, long_p, short_shift, long_shift = index_forecasts[call.issued_on]
        row.update(recent_index_up=short_p, long_index_up=long_p,
                   recent_index_shift=short_shift, long_index_shift=long_shift)
        for name, values in choices.items():
            row[f"{name}_action"] = ACTIONS[action(values, threshold)]
            row.update({f"{name}_{label}": float(values[i]) for i, label in enumerate(ACTIONS)})
        rows.append(row)
    reported.update(
        hold_threshold=threshold, fit_months=folds, excluded_price_windows=dict(excluded),
        index_direction=measure_index(index_forecasts, outcomes, args.evaluation_from, band),
    )
    return reported, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("market_prices", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--market-source", required=True)
    parser.add_argument("--market", default="NIFTY_50")
    parser.add_argument("--history-from", type=date.fromisoformat, default=date(2019, 1, 1))
    parser.add_argument("--train-from", type=date.fromisoformat, default=date(2020, 2, 1))
    parser.add_argument("--development-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--evaluation-from", type=date.fromisoformat, default=date(2025, 1, 1))
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    parser.add_argument("--horizon", choices=HORIZONS, action="append")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    histories = load_prices(args.prices, args.history_from, args.through)
    counts = Counter(day for history in histories.values() for day in history)
    if not counts or not min(counts) < args.train_from < args.development_from < args.evaluation_from < max(counts):
        parser.error("Stock data must span warm-up, training, development and evaluation")
    supplied = load_prices(args.market_prices, date.min, args.through)
    if args.market not in supplied:
        parser.error("Market history does not contain the specified index symbol")
    market_prices = {day: value["close"] for day, value in supplied[args.market].items()}
    report = {
        "policy": POLICY, "source": args.source, "market_source": args.market_source,
        "price_sha256": file_digest(args.prices), "market_sha256": file_digest(args.market_prices),
        "stock_from": min(counts), "stock_through": max(counts),
        "index_from": min(market_prices), "index_through": max(market_prices), "index_closes": len(market_prices),
        "recent_days": RECENT_DAYS, "evaluation_from": args.evaluation_from, "horizons": {},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon in args.horizon or ["long_term", "swing"]:
        result, rows = replay(histories, counts, market_prices, args, horizon)
        report["horizons"][horizon] = result
        write_calls(args.output / f"{horizon}-calls.csv", rows)
        chosen = result["selected_on_development"]
        print(horizon, result["matched_holdout"], chosen,
              result["holdout_decisions"][chosen]["accuracy_pct"], flush=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
