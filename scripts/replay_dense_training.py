"""Replay staggered training and market-relative targets on identical NSE decisions."""

import argparse
import csv
import json
import sys
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_dense_training import (
    POLICY, WindowBatch, calibrated_probabilities, market_stock_fit, two_stage_fit, two_stage_predict,
)
from alpha.signal_market_breadth import read_breadth
from alpha.signal_outcomes import HOLD_BAND_PCT, percentage
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_probabilities import summarize
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_market_accuracy import HORIZONS
from scripts.train_stock_factors import (
    BASELINES, FINAL_FROM, baseline_cases, build_cases, grouped_scores, ranks, read_panel, stock_factors,
)


STEP = 5
FIRST_REPLAY = date(2021, 1, 1)
DEVELOPMENT_FROM = date(2023, 1, 1)
HISTORY_DAYS = 1461
CALIBRATION_DATES = 24
MIN_CALIBRATION_DATES = 6
VARIANTS = ("sparse_control", "staggered", "market_and_stock")
ACTIVITY_MODEL = "staggered_trading_activity"
STOCK_FIELDS = (
    "volatility_to_hold_band", "risk_rank", "volatility_change", "drawdown_63", "downside_share",
    "range_position_20", "relative_return_rank_5", "relative_return_rank_20",
    "relative_return_rank_63", "relative_return_rank_126", "relative_return_rank_20_x_market_trend",
)


def feature_snapshot(prices, market, volume, breadth, holding, band):
    changes = np.diff(np.log(prices[-64:]), axis=0)
    risk = np.maximum(.005, changes[-20:].std(axis=0, ddof=1) * np.sqrt(holding))
    daily_market = np.diff(market[-64:])
    market_risk = max(.005, float(daily_market[-20:].std(ddof=1)) * np.sqrt(holding))
    momentum = market[-1] - market[-21]
    slow_trend = market[-1] - market[-64]
    technical = stock_factors(prices, holding, band)
    beta = np.mean((daily_market - daily_market.mean())[:, None] * (changes - changes.mean(axis=0)), axis=0)
    beta = np.clip(beta / max(daily_market.var(), 1e-8) - 1, -2, 2)
    old_trend = np.log(prices[-21] / prices[0])
    volume_ready = np.isfinite(volume[-63:]).all(axis=0)
    volume_turn = np.zeros(len(technical))
    if volume_ready.any():
        traded = np.log1p(volume[-63:, volume_ready])
        volume_turn[volume_ready] = np.clip(traded[-5:].mean(axis=0) - traded.mean(axis=0), -3, 3)
    stock = np.column_stack((
        np.ones(len(technical)),
        [[row[name] for name in STOCK_FIELDS] for row in technical],
        ranks(old_trend), beta, volume_turn, volume_ready,
        np.array([row["volatility_to_hold_band"] for row in technical]) * np.tanh(momentum / .04),
    ))
    breadth_ready = all(name in breadth for name in ("breadth_positive_20_share", "breadth_dispersion_mean20"))
    market_inputs = np.array([
        1.0, np.tanh(momentum / .04), np.tanh(slow_trend / .08),
        np.tanh((market[-1] - market[-6]) / .03),
        np.clip(np.log((daily_market[-20:].std() + .001) / (daily_market.std() + .001)), -2, 2),
        2 * breadth["breadth_positive_20_share"] - 1 if breadth_ready else 0,
        np.tanh((breadth["breadth_dispersion_mean20"] - .03) / .02) if breadth_ready else 0,
        float(breadth_ready),
    ])
    return stock, market_inputs, risk, market_risk, momentum


def price_arrays(histories, sessions):
    columns = sorted(histories)
    positions = {day: index for index, day in enumerate(sessions)}
    prices = np.full((len(sessions), len(columns)), np.nan)
    volume = np.full_like(prices, np.nan)
    for column, symbol in enumerate(columns):
        for day, row in histories[symbol].items():
            index = positions[day]
            prices[index, column] = row["close"]
            volume[index, column] = row.get("volume", np.nan)
    ratios = prices[1:] / prices[:-1]
    counts = np.isfinite(ratios).sum(axis=1)
    if (counts == 0).any():
        raise ValueError("The market proxy requires paired closes on every session")
    market = np.r_[0, np.cumsum(np.log(np.nansum(ratios, axis=1) / counts))]
    return columns, prices, volume, market


def trade_activity(partitions, symbols, sessions):
    import duckdb

    files = sorted(partitions.glob("nse_*.parquet"))
    if not files:
        raise ValueError("No archived NSE trade partitions found")
    matrix = np.full((len(sessions), len(symbols), 2), np.nan)
    row_ids, column_ids = ({value: idx for idx, value in enumerate(axis)} for axis in (sessions, symbols))
    with duckdb.connect(config={"threads": 4}) as connection:
        rows = connection.execute(
            """
            select date, symbol, turnover, trades
            from read_parquet(?)
            where series = 'EQ' and symbol = any(?)
              and date between ? and ?
              and isfinite(turnover) and turnover > 0 and trades > 0
            """,
            [[str(path) for path in files], symbols, sessions[0], sessions[-1]],
        ).fetchall()
    for day, symbol, turnover, trades in rows:
        if day in row_ids:
            row, column = row_ids[day], column_ids[symbol]
            if np.isfinite(matrix[row, column, 0]):
                raise ValueError(f"Duplicated trading activity for {symbol} on {day}")
            matrix[row, column] = (turnover, trades)
    return matrix


def activity_features(archive):
    # Both series must be complete for the same stock across both lookbacks.
    available = np.isfinite(archive).all(axis=(0, 2))
    features = np.zeros((len(available), 4))
    if available.any():
        levels = np.log(archive[:, available])
        changes = np.clip(levels[-5:].mean(axis=0) - levels.mean(axis=0), -3, 3)
        features[available] = np.column_stack((changes, changes[:, 0] - changes[:, 1], np.ones(len(changes))))
    return features


def batches_for(histories, sessions, start, holding, band, breadth, partitions=None):
    symbols, prices, volume, market = price_arrays(histories, sessions)
    sparse, dense = [], []
    origin = bisect_right(sessions, start) - 1
    stride = holding + 1
    trades = trade_activity(partitions, symbols, sessions) if partitions is not None else None
    for index in range(max(252, origin), len(sessions) - stride):
        regular = (index - origin) % stride == 0
        staggered = (index - origin) % STEP == 0
        if not (regular or staggered):
            continue
        first, entry, exit_index = index - 252, index + 1, index + stride
        window = prices[first:index + 1]
        columns = np.flatnonzero(np.isfinite(window).all(axis=0))
        if not len(columns):
            continue
        stock, market_input, risk, market_risk, trend = feature_snapshot(
            window[:, columns], market[first:index + 1], volume[first:index + 1, columns],
            breadth.get(sessions[index], {}), holding, band,
        )
        entry_prices, exit_prices = prices[entry, columns], prices[exit_index, columns]
        settled = np.isfinite(entry_prices) & np.isfinite(exit_prices)
        if not settled.any():
            continue
        activity = activity_features(trades[index - 62:index + 1, columns[settled]]) if trades is not None else None
        batch = WindowBatch(
            sessions[index], sessions[exit_index], (index - origin) // stride,
            tuple(symbols[column] for column in columns[settled]), exit_prices[settled] / entry_prices[settled] - 1,
            risk[settled], stock[settled], market_input, market[exit_index] - market[entry], market_risk, trend, activity,
        )
        if regular:
            sparse.append(batch)
        if staggered:
            dense.append(batch)
    return sparse, dense


def fit_rows(batches, month):
    earliest = month - timedelta(days=HISTORY_DAYS)
    return [batch for batch in batches if earliest <= batch.day and batch.settled_on < month]


def walk_forward(sparse, dense, band, use_activity=False):
    months = defaultdict(list)
    for batch in sparse:
        if batch.day >= FIRST_REPLAY:
            months[batch.day.replace(day=1)].append(batch)
    predictions, profiles, folds = {}, {}, {}
    residuals = []
    quantiles = (np.arange(32) + .5) / 32
    for month, current in sorted(months.items()):
        sparse_train, dense_train = fit_rows(sparse, month), fit_rows(dense, month)
        if len(sparse_train) < 8 or len(dense_train) < 8:
            continue
        control, staggered = two_stage_fit(sparse_train, band), two_stage_fit(dense_train, band)
        if control is None or staggered is None:
            continue
        trading = two_stage_fit(dense_train, band, use_activity=True) if use_activity else None
        split = market_stock_fit(dense_train)
        matured = [errors for settles, errors in residuals if settles < month][-CALIBRATION_DATES:]
        calibrated = np.sort(np.concatenate(matured)) if len(matured) >= MIN_CALIBRATION_DATES else None
        folds[month.isoformat()] = {
            "sparse_fit_rows": sum(len(batch.symbols) for batch in sparse_train),
            "staggered_fit_rows": sum(len(batch.symbols) for batch in dense_train),
            "sparse_fit_dates": len(sparse_train), "staggered_fit_dates": len(dense_train),
            "staggered_time_blocks": len({batch.block for batch in dense_train}),
            "latest_training_settlement": max(batch.settled_on for batch in [*sparse_train, *dense_train]).isoformat(),
            "calibration_dates": len(matured),
        }
        for batch in current:
            predicted = split.location(batch)
            raw_errors = (np.log1p(batch.returns) - predicted) / batch.risk
            residuals.append((batch.settled_on, np.quantile(raw_errors, quantiles)))
            if calibrated is None:
                continue
            comparison = {
                "sparse_control": two_stage_predict(control, batch),
                "staggered": two_stage_predict(staggered, batch),
                "market_and_stock": calibrated_probabilities(calibrated, predicted, batch.risk, band),
            }
            if trading is not None:
                comparison[ACTIVITY_MODEL] = two_stage_predict(trading, batch, use_activity=True)
            for position, symbol in enumerate(batch.symbols):
                key = symbol, batch.day
                predictions[key] = {name: values[position] for name, values in comparison.items()}
                profiles[key] = batch.market_trend
    return predictions, profiles, folds


def assessment(rows, name, band, trends):
    result = {**summarize(rows, name, len(rows), band), **grouped_scores(rows, name, band)}
    buckets = defaultdict(list)
    for case, forecasts in rows:
        trend = trends[(case.symbol, case.issued_on)]
        label = "rising_tape" if trend > .02 else "falling_tape" if trend < -.02 else "rangebound_tape"
        buckets[label].append((case, forecasts))
    result["past_20_session_market_trend"] = {bucket: grouped_scores(sample, name, band) for bucket, sample in buckets.items()}
    return result


def previous_blend(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {
            (row["symbol"], date.fromisoformat(row["issued_on"])): np.array([float(row[f"learned_mix_{action}"]) for action in ACTIONS])
            for row in csv.DictReader(handle)
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prices", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--secondary-prices", type=Path, required=True)
    parser.add_argument("--secondary-baseline", type=Path, required=True)
    parser.add_argument("--breadth", type=Path, required=True)
    parser.add_argument("--learned-blend", type=Path, required=True)
    parser.add_argument("--trade-partitions", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    breadth = read_breadth(args.breadth)
    panels = [
        ("primary", args.baseline, *read_panel(args.prices, args.baseline)),
        ("secondary", args.secondary_baseline, *read_panel(args.secondary_prices, args.secondary_baseline)),
    ]
    report = {"policy": POLICY, "stride_sessions": STEP, "breadth_sha256": file_digest(args.breadth), "panels": {}}
    variants = (*VARIANTS, ACTIVITY_MODEL) if args.trade_partitions is not None else VARIANTS
    if args.trade_partitions is not None:
        report["trade_partition_sha256"] = {
            path.name: file_digest(path) for path in sorted(args.trade_partitions.glob("nse_*.parquet"))
        }
    args.output.mkdir(parents=True, exist_ok=True)
    for horizon, holding in HORIZONS.items():
        chosen = None
        for name, baseline, info, histories in panels:
            band = HOLD_BAND_PCT[horizon]
            sessions = sorted({day for history in histories.values() for day in history})
            start = date.fromisoformat(info["training_scheduled_from"])
            sparse, dense = batches_for(histories, sessions, start, holding, band / 100, breadth, args.trade_partitions)
            predictions, trends, folds = walk_forward(sparse, dense, band / 100, use_activity=args.trade_partitions is not None)
            original_cases = build_cases(histories, sessions, start, holding, band / 100)
            index = {(case.symbol, case.issued_on): case for case in original_cases if case.issued_on >= DEVELOPMENT_FROM}
            original_file = baseline / f"{horizon}-calls.csv"
            blend_file = args.learned_blend / f"{name}-{horizon}-calls.csv"
            known, baselines, _ = baseline_cases(original_file, index, band / 100)
            old_blend = previous_blend(blend_file)
            earlier = [(case, predictions[key]) for key, case in known.items()
                       if key in predictions and case.settled_on < FINAL_FROM]
            if chosen is None:
                selection = {variant: grouped_scores(earlier, variant, band) for variant in variants}
                if not earlier:
                    raise ValueError("No comparable out-of-sample development dates")
                chosen = max(variants, key=lambda variant: (
                    selection[variant]["date_weighted_accuracy_pct"], -selection[variant]["date_weighted_brier"],
                ))
            else:
                selection = None
            later = [(case, {**baselines[key], **predictions[key], "previous_learned_blend": old_blend[key]})
                     for key, case in known.items()
                     if case.issued_on >= FINAL_FROM and key in predictions and key in old_blend]
            details = {variant: assessment(later, variant, band, trends) for variant in
                       (*variants, *BASELINES, "previous_learned_blend")}
            activity_keys = {(symbol, batch.day) for batch in sparse if batch.activity is not None
                             for symbol, available in zip(batch.symbols, batch.activity[:, -1]) if available}
            eligible = sum(case.issued_on >= FINAL_FROM for case in known.values())
            entry = report["panels"].setdefault(name, {
                "data_through": info["data_through"], "price_source": info["source"],
                "prices_sha256": info["prices_sha256"], "horizons": {},
            })
            entry["horizons"][horizon] = {
                "development_selection": selection, "selected_variant": chosen, "matched": len(later),
                "eligible": eligible, "coverage_pct": percentage(len(later), eligible), "models": details, "folds": folds,
                "observed_trading_activity": sum((case.symbol, case.issued_on) in activity_keys for case, _ in later),
                "original_forecasts_sha256": file_digest(original_file), "prior_blend_sha256": file_digest(blend_file),
            }
            with (args.output / f"{name}-{horizon}-calls.csv").open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["symbol", "issued_on", "settled_on", "realized_return", *(
                    f"{variant}_{action}" for variant in details for action in ACTIONS
                )])
                for case, values in later:
                    writer.writerow([case.symbol, case.issued_on, case.settled_on, case.stock_return,
                                     *(value for variant in details for value in values[variant])])
            print(name, horizon, chosen, {variant: details[variant]["accuracy"]["overall"] for variant in variants}, flush=True)
    (args.output / "backtest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
