"""Train stock-specific probability adjustments and replay a locked historical comparison."""

import argparse
import csv
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from math import isclose, sqrt
from pathlib import Path
from statistics import fmean

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_factor_model import CONFIGURATIONS, POLICY, FactorCase, fit_factor_model
from alpha.signal_outcomes import HOLD_BAND_PCT, action_accuracy, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS, VIEW_BY_ACTION
from alpha.signal_probability_stack import POLICY as STACK_POLICY, consensus, fit_mix_weight, fit_probability_stack, weighted_mix
from alpha.signal_probabilities import BLEND_MODEL, MODELS, RECENT_DATES, summarize
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_market_accuracy import HORIZONS, load_prices


DEVELOPMENT_FROM = date(2023, 1, 1)
FINAL_FROM = date(2025, 1, 1)
PRETRAIN_THROUGH = date(2022, 12, 31)
ARCHIVE_START = date(2019, 1, 1)
BASELINES = (*MODELS, BLEND_MODEL, "always_buy", "momentum")
STACK_MODELS = ("challenger", "learned_mix", "stock_consensus", *BASELINES)


def ranks(values):
    """Equal ranks for ties, centered within the stocks available at the cutoff."""
    compared = values[:, None] - values[None, :]
    return ((compared > 0).sum(axis=1) + .5 * (compared == 0).sum(axis=1)) * (2 / len(values)) - 1


def stock_factors(closes, window, band):
    """The last row is the forecast cutoff and each column is one adjusted stock series."""
    levels = np.log(closes[-127:])
    returns = np.diff(levels[-64:], axis=0)
    recent = returns[-20:]
    risk20, risk63 = recent.std(axis=0, ddof=1), returns.std(axis=0, ddof=1)
    trailing = [levels[-1] - levels[-1 - count] for count in (5, 20, 63, 126)]
    relative = [ranks(values) for values in trailing]
    market20, market63 = np.tanh(trailing[1].mean() / .04), np.tanh(trailing[2].mean() / .08)
    range20 = levels[-21:]
    bottom = range20.min(axis=0)
    span = range20.max(axis=0) - bottom
    position = np.divide(range20[-1] - bottom, span, out=np.full_like(span, .5), where=span > 0)
    market_volatility = returns.mean(axis=1)
    market_risk_change = np.clip(np.log((market_volatility[-20:].std() + .001)
                                       / (market_volatility.std() + .001)), -2, 2)
    fields = {
        "volatility_to_hold_band": np.clip(np.log(np.maximum(.005, risk20 * sqrt(window)) / band), -3, 3),
        "risk_rank": ranks(risk20),
        "volatility_change": np.clip(np.log((risk20 + .001) / (risk63 + .001)), -2, 2),
        "drawdown_63": np.clip((levels[-1] - levels[-64:].max(axis=0)) / .20, -3, 0),
        "downside_share": 2 * (recent < 0).mean(axis=0) - 1,
        "range_position_20": 2 * position - 1,
        "relative_return_rank_20_x_market_trend": relative[1] * market20,
        "market_trend_20": np.full(len(position), market20),
        "market_trend_63": np.full(len(position), market63),
        "market_risk_change": np.full(len(position), market_risk_change),
        "market_participation": np.full(len(position), 2 * (trailing[1] > 0).mean() - 1),
    }
    fields.update({f"relative_return_rank_{count}": values for count, values in zip((5, 20, 63, 126), relative)})
    return [dict(zip(fields, values)) for values in zip(*fields.values())]


def historical_priors(cases, band):
    settled = defaultdict(Counter)
    ordered = sorted(cases, key=lambda case: case.settled_on)
    index = 0
    priors = {}
    for month in sorted({case.issued_on.replace(day=1) for case in cases}):
        while index < len(ordered) and ordered[index].settled_on < month:
            case = ordered[index]
            settled[case.issued_on][outcome_label(case.stock_return, band)] += 1
            index += 1
        counts = Counter()
        for day in sorted(settled)[-RECENT_DATES:]:
            counts.update(settled[day])
        priors[month] = np.array([(counts[action] + 1) / (counts.total() + len(ACTIONS)) for action in ACTIONS])
    return [replace(case, prior=priors[case.issued_on.replace(day=1)]) for case in cases]


def build_cases(histories, sessions, start, window, band):
    symbols = sorted(histories)
    index = {day: i for i, day in enumerate(sessions)}
    panel = np.full((len(sessions), len(symbols)), np.nan)
    for column, symbol in enumerate(symbols):
        for day, row in histories[symbol].items():
            panel[index[day], column] = row["close"]
    cases = []
    first = bisect_right(sessions, start) - 1
    for anchor in range(first, len(sessions) - window - 1, window + 1):
        if anchor < 252:
            continue
        entry, end = anchor + 1, anchor + window + 1
        history = panel[anchor - 252:anchor + 1]
        known = np.flatnonzero(np.isfinite(history).all(axis=0))
        if not len(known):
            continue
        features = stock_factors(history[:, known], window, band)
        for column, factors in zip(known, features):
            if np.isfinite(panel[[entry, end], column]).all():
                value = panel[end, column] / panel[entry, column] - 1
                cases.append(FactorCase(symbols[column], sessions[anchor], sessions[end], value, factors, np.empty(0)))
    return historical_priors(cases, band)


def baseline_cases(path, available, band):
    cases = {}
    archived = {}
    mismatches = 0
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if not row["actual"]:
                continue
            key = row["symbol"], date.fromisoformat(row["issued_on"])
            case = available.get(key)
            if case is None:
                mismatches += 1
                continue
            if (key in cases or case.settled_on.isoformat() != row["settled_on"]
                    or not isclose(float(row["realized_return"]), case.stock_return, abs_tol=1e-12)):
                raise ValueError(f"Archived replay differs from adjusted prices for {key}")
            models = {name: np.array([float(row[f"{name}_{action}"]) for action in ACTIONS]) for name in (*MODELS, BLEND_MODEL)}
            for values in models.values():
                if not np.isfinite(values).all() or (values < 0).any() or not isclose(values.sum(), 1):
                    raise ValueError(f"Invalid archived baseline probabilities for {key}")
            if not np.allclose(models["settled_frequency"], case.prior, rtol=0, atol=1e-8):
                raise ValueError(f"Rebuilt pre-decision class prior differs from the archived one for {key}")
            models["momentum"] = np.eye(len(ACTIONS))[ACTIONS.index(outcome_label(float(row["past_same_horizon_return"]), band))]
            models["always_buy"] = np.eye(len(ACTIONS))[ACTIONS.index("buy")]
            cases[key], archived[key] = case, models
    return cases, archived, mismatches


def months_of(cases):
    months = defaultdict(list)
    for case in cases:
        months[case.issued_on.replace(day=1)].append(case)
    return sorted(months.items())


def fit_replay(training, broader, sample, configuration, band):
    archive = [*training, *broader] if CONFIGURATIONS[configuration][2] else training
    predictions = {}
    folds = []
    checkpoint = None
    for month, block in months_of(sample):
        eligible = [case for case in archive if case.settled_on < month]
        model = fit_factor_model(eligible, configuration, band)
        if model is None:
            continue
        probabilities = model.predict(block)
        predictions.update({(row.symbol, row.issued_on): p for row, p in zip(block, probabilities)})
        last_outcome = max(row.settled_on for row in eligible)
        folds.append({"month": month.isoformat(), "fit_rows": len(eligible),
                      "fit_dates": len({row.issued_on for row in eligible}), "latest_settlement": last_outcome.isoformat()})
        checkpoint = {**model.checkpoint(), "as_of": month.isoformat(), "training_through": last_outcome.isoformat()}
    return predictions, folds, checkpoint


def grouped_scores(rows, name, band_pct):
    by_date = defaultdict(list)
    band = band_pct / 100
    for case, choices in rows:
        actual = ACTIONS.index(outcome_label(case.stock_return, band))
        values = choices[name]
        target = np.eye(len(ACTIONS))[actual]
        by_date[case.issued_on].append((int(values.argmax()) == actual, np.square(values - target).sum()))
    return {
        "date_weighted_accuracy_pct": 100 * fmean(fmean(hit for hit, _ in pairs) for pairs in by_date.values()) if by_date else None,
        "date_weighted_brier": fmean(fmean(loss for _, loss in pairs) for pairs in by_date.values()) if by_date else None,
        "decision_dates": len(by_date),
    }


def evaluate(training, broader, sample, stored, band_pct, locked=None):
    band = band_pct / 100
    if locked is None:
        early = [case for case in sample.values() if case.settled_on < FINAL_FROM]
        trials = {name: fit_replay(training, broader, early, name, band)[0] for name in CONFIGURATIONS}
        shared = set.intersection(*(set(values) for values in trials.values()))
        development = [(case, {**stored[key], **{name: values[key] for name, values in trials.items()}})
                       for key, case in sample.items() if key in shared]
        if not development:
            raise ValueError("No shared predictions in development period")
        selection = {name: grouped_scores(development, name, band_pct) for name in (*trials, *BASELINES)}
        locked = max(trials, key=lambda name: (
            selection[name]["date_weighted_accuracy_pct"], -selection[name]["date_weighted_brier"],
        ))
    else:
        selection = None
    final = [case for case in sample.values() if case.issued_on >= FINAL_FROM]
    trained, folds, checkpoint = fit_replay(training, broader, final, locked, band)
    matched = [(case, {**stored[key], "challenger": trained[key]}) for key, case in sample.items() if key in trained]
    models = {
        name: {**summarize(matched, name, len(final), band_pct), **grouped_scores(matched, name, band_pct)}
        for name in ("challenger", *BASELINES)
    }
    qualified = [(case, choices) for case, choices in matched if choices["challenger"].max() >= .90]
    conditional = {
        name: action_accuracy([(VIEW_BY_ACTION[ACTIONS[int(scores[name].argmax())]], case.stock_return)
                               for case, scores in qualified], band_pct)["overall"]
        for name in ("challenger", *BASELINES)
    }
    report = {
        "locked_configuration": locked, "development_selection": selection,
        "eligible": len(final), "matched": len(matched), "coverage_pct": percentage(len(matched), len(final)),
        "models": models, "same_calls_at_90_probability": conditional, "folds": folds,
    }
    return report, checkpoint, matched


def evaluate_stack(sample, stored, band_pct, training_cutoff):
    band = band_pct / 100
    matched, folds = [], []
    checkpoint = None
    final = [case for case in sample.values() if case.issued_on >= FINAL_FROM]
    archived = [(case, stored[key]) for key, case in sample.items()]
    for month, block in months_of(final):
        training = [(case, forecasts) for case, forecasts in archived if case.settled_on < month]
        model = fit_probability_stack(training, band)
        weight = fit_mix_weight(training, band)
        inputs = [(case, stored[case.symbol, case.issued_on]) for case in block]
        pooled = consensus(inputs)
        calibrated = model.predict(inputs) if model is not None else pooled
        blended = weighted_mix(inputs, weight)
        if model is not None:
            latest = max(case.settled_on for case, _ in training).isoformat()
            folds.append({"month": month.isoformat(), "fit_rows": len(training), "latest_settlement": latest,
                          "return_distribution_mix_weight": weight})
        for (case, forecasts), average, stacked, mixed in zip(inputs, pooled, calibrated, blended):
            matched.append((case, {**forecasts, "stock_consensus": average, "challenger": stacked, "learned_mix": mixed}))
    models = {name: {**summarize(matched, name, len(final), band_pct), **grouped_scores(matched, name, band_pct)}
              for name in STACK_MODELS}
    training = [(case, predictions) for case, predictions in archived if case.settled_on < training_cutoff]
    latest_model = fit_probability_stack(training, band)
    if latest_model is not None:
        checkpoint = {
            **latest_model.checkpoint(), "as_of": training_cutoff.isoformat(),
            "training_through": max(case.settled_on for case, _ in training).isoformat(),
            "training_rows": len(training), "return_distribution_mix_weight": fit_mix_weight(training, band),
        }
    return {
        "locked_configuration": STACK_POLICY, "eligible": len(final), "matched": len(matched),
        "coverage_pct": percentage(len(matched), len(final)), "models": models, "folds": folds,
    }, checkpoint, matched


def read_panel(price_file, baseline):
    report = json.loads((baseline / "backtest.json").read_text(encoding="utf-8"))
    if file_digest(price_file) != report["prices_sha256"]:
        raise ValueError("Adjusted prices do not match their archived replay")
    data = load_prices(price_file, date.fromisoformat(report["data_from"]), date.fromisoformat(report["data_through"]))
    return report, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--secondary-prices", type=Path, required=True)
    parser.add_argument("--secondary-baseline", type=Path, required=True)
    parser.add_argument("--pretraining-prices", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stack", action="store_true", help="Calibrate the existing stock-level probability models")
    args = parser.parse_args()
    if not args.stack and args.pretraining_prices is None:
        parser.error("Factor selection requires --pretraining-prices")
    panels = [
        ("primary", args.baseline, *read_panel(args.prices, args.baseline)),
        ("secondary", args.secondary_baseline, *read_panel(args.secondary_prices, args.secondary_baseline)),
    ]
    report = {
        "policy": STACK_POLICY if args.stack else POLICY,
        "development_from": DEVELOPMENT_FROM.isoformat(), "final_from": FINAL_FROM.isoformat(), "panels": {},
    }
    if not args.stack:
        evaluation_symbols = set().union(*(set(histories) for _, _, _, histories in panels))
        pretraining = load_prices(args.pretraining_prices, ARCHIVE_START, PRETRAIN_THROUGH)
        broad = {symbol: history for symbol, history in pretraining.items() if symbol not in evaluation_symbols}
        broad_dates = sorted({day for history in broad.values() for day in history})
        if not broad_dates:
            parser.error("No pre-holdout prices for issuers disjoint from both evaluation panels")
        report.update({
            "pretraining_symbols": len(broad), "pretraining_through": broad_dates[-1].isoformat(),
            "pretraining_sha256": file_digest(args.pretraining_prices),
        })
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon, window in HORIZONS.items():
        band = HOLD_BAND_PCT[horizon]
        start = date.fromisoformat(panels[0][2]["training_scheduled_from"])
        broader = [] if args.stack else build_cases(broad, broad_dates, start, window, band / 100)
        locked = None
        for name, baseline, provenance, histories in panels:
            sessions = sorted({day for history in histories.values() for day in history})
            training = build_cases(histories, sessions, date.fromisoformat(provenance["training_scheduled_from"]), window, band / 100)
            index = {(case.symbol, case.issued_on): case for case in training if case.issued_on >= DEVELOPMENT_FROM}
            baseline_file = baseline / f"{horizon}-calls.csv"
            sample, stored, missing = baseline_cases(baseline_file, index, band / 100)
            if args.stack:
                training_cutoff = date.fromisoformat(provenance["data_through"]).replace(day=1)
                result, checkpoint, matched = evaluate_stack(sample, stored, band, training_cutoff)
            else:
                result, checkpoint, matched = evaluate(training, broader, sample, stored, band, locked)
            locked = result["locked_configuration"]
            panel = report["panels"].setdefault(name, {
                "price_source": provenance["source"], "prices_sha256": provenance["prices_sha256"],
                "data_through": provenance["data_through"], "horizons": {},
            })
            panel["horizons"][horizon] = {**result, "baseline_sha256": file_digest(baseline_file),
                                       "excluded_missing_inputs": missing, "pretraining_rows": len(broader)}
            if checkpoint is not None:
                (args.output / f"{name}-{horizon}-model.json").write_text(json.dumps(checkpoint, indent=2) + "\n", encoding="utf-8")
            with (args.output / f"{name}-{horizon}-calls.csv").open("w", encoding="utf-8", newline="") as handle:
                compared = STACK_MODELS if args.stack else ("challenger", *BASELINES)
                columns = [f"{model}_{action}" for model in compared for action in ACTIONS]
                writer = csv.writer(handle)
                writer.writerow(["symbol", "issued_on", "settled_on", "actual", "realized_return", *columns])
                for case, choices in matched:
                    writer.writerow([case.symbol, case.issued_on, case.settled_on, outcome_label(case.stock_return, band / 100),
                                     case.stock_return, *(p for model in compared for p in choices[model])])
            print(name, horizon, locked, result["models"]["challenger"]["accuracy"]["overall"], flush=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
