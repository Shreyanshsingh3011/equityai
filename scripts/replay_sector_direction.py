"""Compare conditional-direction and volatility models on matched stock windows."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_hold_specialist import BUY, HOLD, SELL, fit_hold
from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_sector_direction import ARMS, LOOKBACK, POLICY, factor_inputs, fit_direction
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_chart_structure import score
from scripts.replay_hold_accuracy import (
    action, decision_metrics, hold_probability_replay, issued_report, lock_action_thresholds,
    pick_hold_threshold, write_calls,
)
from scripts.replay_market_accuracy import HORIZONS, load_prices, resolve_period


BASE = "hold_specialist"
RISK = "systematic_residual_hold"
BALANCED_MARKET = "market_equal_side_weight"
BALANCED_RESIDUAL = "residual_equal_side_weight"
BLEND = "balanced_residual_blend"
MIN_DEVELOPMENT_WINDOWS = 5


def prepare_observer(histories, indices, sessions, market, evidence):
    positions = {day: i for i, day in enumerate(sessions)}

    def aligned(closes):
        return np.array([closes.get(day, {}).get("close", np.nan) for day in sessions])

    stocks = {symbol: aligned(closes) for symbol, closes in histories.items()}
    market_closes = aligned(indices[market])
    sector_closes = {name: aligned(closes) for name, closes in indices.items() if name != market}
    cache = {}

    def collect(call, symbol):
        index = positions[call.issued_on]
        key = symbol, index
        if index < LOOKBACK:
            return
        if key not in cache:
            window = slice(index - LOOKBACK, index + 1)
            cache[key] = factor_inputs(stocks[symbol][window], market_closes[window],
                                       {name: series[window] for name, series in sector_closes.items()})
        if cache[key] is not None:
            evidence[id(call)] = cache[key]

    return collect


def probabilities(hold, up):
    result = np.empty(3)
    result[HOLD] = hold
    result[BUY] = (1 - hold) * up
    result[SELL] = (1 - hold) * (1 - up)
    return result


def factor_hold_call(call, evidence):
    return replace(call, context={**call.context, "stock_volatility_20": evidence.daily_volatility})


def walk_forward_direction(history, baseline, evidence, band, sessions, *, match_sector):
    arms = ARMS if match_sector else ARMS[:1]
    training = [
        (call, values) for call in history
        if (values := evidence.get(id(call))) is not None and (not match_sector or values.sector is not None)
    ]
    risk_training = [factor_hold_call(call, values) for call, values in training] if match_sector else []
    months = defaultdict(list)
    for call, options in baseline:
        values = evidence.get(id(call))
        if values is not None and (not match_sector or values.sector is not None):
            months[call.issued_on.replace(day=1)].append((call, options[BASE], values))

    paired = []
    balanced_arm = "stock_residual" if match_sector else "market"
    for month, sample in sorted(months.items()):
        models = {arm: fit_direction(training, month, band, arm) for arm in arms}
        balanced = fit_direction(training, month, band, balanced_arm, equal_side_weight=True)
        if balanced is None or any(model is None for model in models.values()):
            continue
        hold_model = fit_hold(risk_training, month, band, sessions) if match_sector else None
        if match_sector and hold_model is None:
            continue
        for call, base, values in sample:
            choices = {BASE: base}
            for arm, model in models.items():
                choices[arm] = probabilities(base[HOLD], model.predict(values.values))
            reweighted = probabilities(base[HOLD], balanced.predict(values.values))
            choices[BALANCED_RESIDUAL if match_sector else BALANCED_MARKET] = reweighted
            if hold_model is not None:
                hold_call = factor_hold_call(call, values)
                hold = hold_model.predict(hold_call.inputs | hold_call.context)
                if hold is None:
                    continue
                choices[RISK] = probabilities(hold, models["stock_residual"].predict(values.values))
                choices[BLEND] = (base + reweighted) / 2
            paired.append((call, choices))
    return paired


def decisions(rows, model, hold_threshold):
    return [(call, action(variants[model], hold_threshold), variants[model]) for call, variants in rows]


def choose_model(development, models, band, threshold):
    scores = {name: decision_metrics(decisions(development, name, threshold), band) for name in models}
    control = scores[BASE]
    if len({call.issued_on for call, _ in development}) < MIN_DEVELOPMENT_WINDOWS or control["recall_pct"]["sell"] is None:
        return BASE, scores
    candidates = [
        name for name in models if name != BASE
        and scores[name]["accuracy_pct"] > control["accuracy_pct"]
        and scores[name]["recall_pct"]["sell"] > control["recall_pct"]["sell"]
    ]
    chosen = max(candidates, key=lambda name: (scores[name]["accuracy_pct"], scores[name]["recall_pct"]["sell"])) if candidates else BASE
    return chosen, scores


def evaluate(pairs, models, final_eligible, evaluation_from, band_pct, hold_threshold):
    band = band_pct / 100
    development = [row for row in pairs if row[0].settled_on < evaluation_from]
    final = [row for row in pairs if row[0].issued_on >= evaluation_from]
    selected, development_scores = choose_model(development, models, band, hold_threshold)
    thresholds = lock_action_thresholds(decisions(development, selected, hold_threshold), band)
    block = {
        "eligible_holdout": final_eligible,
        "matched_holdout": len(final),
        "matched_holdout_pct": percentage(len(final), final_eligible),
        "development_windows": len({call.issued_on for call, _ in development}),
        "holdout_windows": len({call.issued_on for call, _ in final}),
        "selected_on_development": selected,
        "development": development_scores,
        "holdout_decisions": {
            name: decision_metrics(decisions(final, name, hold_threshold), band) for name in models
        },
        "holdout_probabilities": {name: score(final, name, final_eligible, band_pct) for name in models},
        "issued_holdout": issued_report(decisions(final, selected, hold_threshold), thresholds, final_eligible, band),
    }
    return block, final


def replay(history, test, details, horizon, evaluation_from, evidence):
    window, band_pct = HORIZONS[horizon], HOLD_BAND_PCT[horizon]
    band = band_pct / 100
    baseline = hold_probability_replay(history, test, horizon, window, band_pct)
    threshold = pick_hold_threshold([row for row in baseline if row[0].settled_on < evaluation_from], band)
    eligible = sum(call.issued_on >= evaluation_from for call in test)
    full = [*history, *test]
    market_rows = walk_forward_direction(full, baseline, evidence, band, window, match_sector=False)
    sector_rows = walk_forward_direction(full, baseline, evidence, band, window, match_sector=True)
    market, market_final = evaluate(
        market_rows, (BASE, "market", BALANCED_MARKET), eligible, evaluation_from, band_pct, threshold,
    )
    sector, sector_final = evaluate(
        sector_rows, (BASE, *ARMS, RISK, BALANCED_RESIDUAL, BLEND), eligible, evaluation_from, band_pct, threshold,
    )
    events = []
    for panel, rows in (("market", market_final), ("sector", sector_final)):
        for call, choices in rows:
            row = {**details[id(call)]}
            row.update(panel=panel, sector_exposure=evidence[id(call)].sector,
                       actual=outcome_label(call.stock_return, band))
            for name, values in choices.items():
                selected = action(values, threshold)
                row[f"{name}_action"] = ACTIONS[selected]
                row.update({f"{name}_{label}": float(values[i]) for i, label in enumerate(ACTIONS)})
            events.append(row)
    sector["assigned_sector_counts"] = dict(Counter(evidence[id(call)].sector for call, _ in sector_final))
    return {
        "hold_threshold": threshold,
        "market": market,
        "sector": sector,
        "baseline_holdout": sum(call.issued_on >= evaluation_from for call, _ in baseline),
    }, events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("indices", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--index-source", required=True)
    parser.add_argument("--market", default="NIFTY_50")
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    parser.add_argument("--history-from", type=date.fromisoformat, default=date(2019, 1, 1))
    parser.add_argument("--train-from", type=date.fromisoformat, default=date(2020, 2, 1))
    parser.add_argument("--development-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--evaluation-from", type=date.fromisoformat, default=date(2025, 1, 1))
    parser.add_argument("--horizon", choices=HORIZONS, action="append")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    histories = load_prices(args.prices, args.history_from, args.through)
    indices = load_prices(args.indices, args.history_from, args.through)
    counts = Counter(day for history in histories.values() for day in history)
    if not counts or not min(counts) < args.train_from < args.development_from < args.evaluation_from < max(counts):
        parser.error("Stock data must span warm-up, training, development and evaluation")
    if args.market not in indices or len(indices) < 2:
        parser.error("Index data must contain the named market and at least one sector index")
    evidence = {}
    observer = prepare_observer(histories, indices, sorted(counts), args.market, evidence)
    report = {
        "policy": POLICY, "source": args.source, "index_source": args.index_source, "market": args.market,
        "prices_sha256": file_digest(args.prices), "indices_sha256": file_digest(args.indices),
        "price_from": min(counts), "price_through": max(counts), "evaluation_from": args.evaluation_from,
        "sector_assignment": "Strongest same-direction residual association in both trailing 63-session halves",
        "scope": "historical research; the target and entry rule are unchanged", "horizons": {},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon in args.horizon or ["long_term", "swing"]:
        train, test, details, exclusions, _ = resolve_period(
            histories, args.source, args.train_from, args.development_from, horizon, counts,
            observe_inputs=observer, include_chart_patterns=False,
        )
        summary, rows = replay(train, test, details, horizon, args.evaluation_from, evidence)
        report["horizons"][horizon] = {**summary, "excluded_prices": dict(exclusions)}
        write_calls(args.output / f"{horizon}-calls.csv", rows)
        for panel in ("market", "sector"):
            item = summary[panel]
            chosen = item["selected_on_development"]
            print(horizon, panel, item["matched_holdout"], chosen,
                  item["holdout_decisions"][chosen]["accuracy_pct"], flush=True)
        evidence.clear()
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
