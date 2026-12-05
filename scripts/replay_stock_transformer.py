"""Train and replay a small numeric attention model on point-in-time stock data."""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import log1p
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.chart_patterns import NAMES, PATTERN_PREFIX, pattern_inputs
from alpha.signal_earnings import earnings_snapshot, read_earnings
from alpha.signal_market_breadth import FIELDS as BREADTH_FIELDS, breadth_inputs, read_breadth
from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS, design, training_design, transform
from alpha.signal_parameters import STOCK_WINDOWS
from alpha.signal_probabilities import summarize
from alpha.signal_two_stage import fit_two_stage, sigmoid
from scripts.replay_market_accuracy import HORIZONS, PRICE_METRICS, benchmark_from_history, load_prices, resolve_period


POLICY = "market-token-attention-v1"
TRANSFER_POLICY = "disjoint-nse-pretraining-v1"
PATCHES = 8
PATCH_SESSIONS = 5
ARCHIVE_START = date(2019, 1, 1)
FIRST_FORECAST = date(2020, 2, 1)
MIN_ROWS = 180
MIN_DATES = 7
PATCH_FIELDS = (
    "patch_stock_return", "patch_market_return", "patch_relative_return", "patch_volatility",
    "patch_downside", "patch_drawdown", "patch_mean_log_volume",
)
EARNINGS_FIELDS = (
    "filing_income_growth_yoy", "filing_profit_change_to_prior_income", "filing_profit_margin",
    "filing_margin_change_yoy", "filing_age_days",
)
EXCHANGE_FIELDS = (*BREADTH_FIELDS, "breadth_participation_x_momentum", "breadth_dispersion_x_beta")
STOCK_FIELDS = tuple(
    f"{name}_{window}" for window in STOCK_WINDOWS
    for name in ("stock_return", "stock_relative_return", "stock_volatility", "stock_log_drawdown", "stock_beta")
)
MARKET_FIELDS = tuple(f"market_{name}_{window}" for window in (20, 63, 126) for name in ("return", "volatility"))
FEATURE_GROUPS = {
    "price_and_volume": tuple(metric.id for metric in PRICE_METRICS),
    "ordered_price_patches": PATCH_FIELDS,
    "market_and_stock_history": (*MARKET_FIELDS, *STOCK_FIELDS),
    "chart_patterns": tuple(PATTERN_PREFIX + name for name in NAMES),
    "published_earnings": EARNINGS_FIELDS,
    "market_breadth": EXCHANGE_FIELDS,
}
FEATURES = tuple(key for group in FEATURE_GROUPS.values() for key in group)


def market_tokens(call, symbol, histories, closes, benchmark, sessions, session_index, breadth, filings):
    cutoff = session_index[call.issued_on]
    history = histories[symbol]
    stock = closes[symbol]
    tokens = []
    for ending in range(cutoff - (PATCHES - 1) * PATCH_SESSIONS, cutoff + 1, PATCH_SESSIONS):
        days = sessions[ending - PATCH_SESSIONS:ending + 1]
        price_logs = np.log([stock[day] for day in days])
        market_logs = np.log([benchmark[day] for day in days])
        changes = np.diff(price_logs)
        stock_return = price_logs[-1] - price_logs[0]
        market_return = market_logs[-1] - market_logs[0]
        token = dict(zip(PATCH_FIELDS, (
            stock_return, market_return, stock_return - market_return,
            changes.std(ddof=1), np.sqrt(np.mean(np.minimum(changes, 0) ** 2)),
            np.min(price_logs - np.maximum.accumulate(price_logs)),
        )))
        daily_bars = [history[day] for day in days[1:]]
        if all("volume" in bar for bar in daily_bars):
            token["patch_mean_log_volume"] = sum(log1p(bar["volume"]) for bar in daily_bars) / PATCH_SESSIONS
        anchor = days[-1]
        _, earnings = earnings_snapshot(filings.get(symbol, ()), anchor)
        token.update(earnings)
        token.update(breadth_inputs(breadth, anchor, {}))
        token.update(pattern_inputs(stock, sessions, anchor))
        tokens.append(token)
    tokens[-1].update(call.inputs | call.context | call.patterns)
    return np.array([[token.get(key, np.nan) for key in FEATURES] for token in tokens], dtype=np.float32)


def linear_comparator(training, sample, band):
    fitting = training_design(training, [call.inputs | call.context | call.patterns for call in training], band)
    if fitting is None:
        return None
    keys, medians, scales, matrix, _, _, labels = fitting
    rows_by_date = Counter(call.issued_on for call in training)
    weights = np.array([1 / rows_by_date[call.issued_on] for call in training])
    coefficients = fit_two_stage(
        matrix, labels != ACTIONS.index("hold"), labels == ACTIONS.index("buy"), sample_weights=weights,
    )
    raw = design([call.inputs | call.context | call.patterns for call in sample], keys)
    move, up = sigmoid(transform(raw, medians, scales) @ coefficients).T
    return np.column_stack((move * up, move * (1 - up), 1 - move))


def quarter_start(day):
    return day.replace(month=1 + 3 * ((day.month - 1) // 3), day=1)


def walk_forward(train, test, tokens, detail, band_pct, *, initial=None):
    from alpha.signal_transformer import fit_transformer

    quarters = defaultdict(list)
    for call in test:
        quarters[quarter_start(call.issued_on)].append(call)
    archive = sorted([*train, *test], key=lambda call: call.settled_on)
    settled = 0
    band = band_pct / 100
    matched = []
    parameters = None
    folds = []
    latest_model = None
    for quarter, sample in sorted(quarters.items()):
        while settled < len(archive) and archive[settled].settled_on < quarter:
            settled += 1
        training = archive[:settled]
        dates = [call.issued_on.toordinal() for call in training]
        if len(training) < MIN_ROWS or len(set(dates)) < MIN_DATES:
            continue
        labels = [ACTIONS.index(outcome_label(call.stock_return, band)) for call in training]
        comparator = linear_comparator(training, sample, band)
        if comparator is None:
            continue
        training_tokens = np.stack([tokens[id(call)] for call in training])
        initialization = {"initial": initial} if initial is not None else {}
        model = fit_transformer(training_tokens, np.asarray(labels), np.asarray(dates), **initialization)
        predicted = model.predict_proba(np.stack([tokens[id(call)] for call in sample]))
        parameters = model.parameter_count
        latest_model = model
        folds.append({"quarter": quarter, "trained_calls": len(training), "training_dates": len(set(dates))})
        for call, attention, baseline in zip(sample, predicted, comparator):
            values = {"transformer": attention, "linear_snapshot": baseline}
            matched.append((call, values))
            row = detail[id(call)]
            row["actual"] = outcome_label(call.stock_return, band)
            for name, distribution in values.items():
                for action, value in zip(ACTION_BY_VIEW.values(), distribution):
                    row[f"{name}_{action}"] = float(value)
    return {
        "policy": TRANSFER_POLICY if initial is not None else POLICY,
        "eligible_calls": len(test),
        "matched_calls": len(matched),
        "coverage_pct": percentage(len(matched), len(test)),
        "trainable_parameters": parameters,
        "folds": folds,
        "models": {name: summarize(matched, name, len(test), band_pct) for name in ("transformer", "linear_snapshot")},
    }, latest_model


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def build_replay(histories, source, holdout, horizon, breadth, filings):
    sessions = sorted({day for rows in histories.values() for day in rows})
    closes = {symbol: {day: row["close"] for day, row in rows.items()} for symbol, rows in histories.items()}
    benchmark = benchmark_from_history(closes, sessions)
    indices = {day: index for index, day in enumerate(sessions)}
    tokens = {}

    def observe(call, symbol):
        tokens[id(call)] = market_tokens(call, symbol, histories, closes, benchmark, sessions, indices, breadth, filings)

    archive, test, detail, excluded, _ = resolve_period(
        histories, source, FIRST_FORECAST, holdout, horizon, sessions,
        filings=filings, breadth=breadth, observe_inputs=observe,
    )
    return archive, test, detail, excluded, tokens


def pretrain(histories, source, holdout, horizon, breadth, filings):
    from alpha.signal_transformer import fit_transformer

    # Stock selection happens before calling this function. The archive builder
    # only sees the earlier source segment and requires a realized outcome.
    archive, _, _, _, tokens = build_replay(histories, source, holdout, horizon, breadth, filings)
    settled = [call for call in archive if call.settled_on < holdout]
    dates = np.array([call.issued_on.toordinal() for call in settled])
    if len(settled) < MIN_ROWS or len(np.unique(dates)) < MIN_DATES:
        raise ValueError(f"The disjoint {horizon} pretraining archive needs more resolved calls")
    band = HOLD_BAND_PCT[horizon] / 100
    labels = np.array([ACTIONS.index(outcome_label(call.stock_return, band)) for call in settled])
    print(horizon, f"pretraining on {len(settled)} settled stock windows", flush=True)
    model = fit_transformer(np.stack([tokens[id(call)] for call in settled]), labels, dates)
    return model, {
        "calls": len(settled), "decision_dates": len(np.unique(dates)),
        "last_settled_on": max(call.settled_on for call in settled),
        "outcomes": dict(Counter(ACTIONS[index] for index in labels)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--breadth", required=True, type=Path)
    parser.add_argument("--filings", required=True, type=Path)
    parser.add_argument("--through", required=True, type=date.fromisoformat)
    parser.add_argument("--holdout-from", type=date.fromisoformat, default=date(2023, 1, 1))
    parser.add_argument("--pretraining-prices", type=Path, help="Initialize from older windows on stocks outside this replay")
    parser.add_argument("--horizon", choices=HORIZONS, help="Run only one holding horizon")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    histories = load_prices(args.prices, ARCHIVE_START, args.through)
    breadth = read_breadth(args.breadth)
    filings = read_earnings(args.filings)
    sessions = sorted({day for rows in histories.values() for day in rows})
    if not sessions or not sessions[0] < FIRST_FORECAST < args.holdout_from < sessions[-1]:
        parser.error("The data must span warmup, training and test periods")
    report = {
        "source": args.source, "price_sha256": sha256(args.prices),
        "breadth_sha256": sha256(args.breadth), "filing_sha256": sha256(args.filings),
        "data_through": sessions[-1], "holdout_from": args.holdout_from,
        "patches": PATCHES, "sessions_per_patch": PATCH_SESSIONS, "feature_groups": FEATURE_GROUPS, "horizons": {},
    }
    pretraining_histories = None
    if args.pretraining_prices is not None:
        old = load_prices(args.pretraining_prices, ARCHIVE_START, args.holdout_from - timedelta(days=1))
        pretraining_histories = {symbol: prices for symbol, prices in old.items() if symbol not in histories}
        if not pretraining_histories:
            parser.error("Pretraining requires a disjoint set of stock symbols")
        report["pretraining_universe"] = {
            "input_sha256": sha256(args.pretraining_prices), "symbols": len(pretraining_histories),
            "excluded_overlapping_symbols": len(old) - len(pretraining_histories),
            "latest_price_date": max(day for rows in pretraining_histories.values() for day in rows),
        }
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon, holding in HORIZONS.items():
        if args.horizon and args.horizon != horizon:
            continue
        initial = None
        if pretraining_histories is not None:
            initial, pretraining = pretrain(
                pretraining_histories, args.source, args.holdout_from, horizon, breadth, filings
            )
        archive, test, detail, excluded, tokens = build_replay(
            histories, args.source, args.holdout_from, horizon, breadth, filings
        )
        result, model = walk_forward(archive, test, tokens, detail, HOLD_BAND_PCT[horizon], initial=initial)
        if initial is not None:
            result["pretraining"] = pretraining
        result["exclusions"] = dict(excluded)
        result["holding_sessions"] = holding
        seen = np.isfinite(np.stack(list(tokens.values()))).any(axis=(0, 1)) if tokens else np.zeros(len(FEATURES), dtype=bool)
        observed_features = {feature for feature, usable in zip(FEATURES, seen) if usable}
        result["observed_input_counts"] = {
            name: len(observed_features.intersection(group))
            for name, group in FEATURE_GROUPS.items()
        }
        if model is not None:
            model.save(args.output / f"{horizon}-model.npz")
        report["horizons"][horizon] = result
        print(horizon, result["models"]["transformer"]["accuracy"]["overall"], flush=True)
        with (args.output / f"{horizon}-calls.csv").open("w", encoding="utf-8", newline="") as file:
            rows = list(detail.values())
            writer = csv.DictWriter(file, fieldnames=sorted({key for row in rows for key in row}))
            writer.writeheader()
            writer.writerows(rows)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
