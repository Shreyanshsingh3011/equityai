"""Evaluate strictly lagged FX, oil and US equity inputs on the original NSE calls."""

import argparse
import csv
import json
import sys
from bisect import bisect_left
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_outcomes import HOLD_BAND_PCT
from scripts.paper_forecast_ledger import file_digest
from scripts.replay_delivery_calibration import replay
from scripts.replay_liquidity_pool import archived_panel, selector_forecasts
from scripts.replay_market_accuracy import HORIZONS, benchmark_from_history
from scripts.train_stock_factors import FINAL_FROM, read_panel


POLICY = 'lagged-global-macro-calibration-v1'
MAX_STALE_DAYS = 7
MARKETS = ('usdinr', 'crude', 'nasdaq')
FEATURES = tuple(f'{market}_return_{lookback}' for lookback in (5, 20) for market in MARKETS) + tuple(
    f'{market}_stock_relative_exposure' for market in MARKETS
)


def read_closes(path, column):
    if path.suffix == '.parquet':
        import pyarrow.parquet as parquet

        records = parquet.read_table(path, columns=['date', column]).to_pylist()
        fields = ['date', column]
    else:
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            records = list(reader)
            fields = reader.fieldnames or []
    day_column = 'date' if 'date' in fields else 'observation_date'
    if column not in fields or day_column not in fields:
        raise ValueError(f'Invalid closing-price fields in {path.name}')
    closes = {}
    for row in records:
        day = date.fromisoformat(str(row[day_column])[:10])
        if day in closes:
            raise ValueError(f'Duplicate observation on {day} in {path.name}')
        value = row[column]
        if value not in (None, '', '.'):
            number = float(value)
            if not np.isfinite(number):
                raise ValueError(f'Nonfinite close on {day} in {path.name}')
            closes[day] = number
    if not closes:
        raise ValueError(f'No observed closes in {path.name}')
    return closes


def prior_closes(closes, sessions):
    """Map each NSE session to a close strictly before the session's calendar date."""
    days = sorted(closes)
    result = np.full(len(sessions), np.nan)
    for i, day in enumerate(sessions):
        index = bisect_left(days, day) - 1
        if index >= 0 and (day - days[index]).days <= MAX_STALE_DAYS:
            value = closes[days[index]]
            # A real nonpositive quote has no log return. Preserve missingness through that date.
            if value > 0:
                result[i] = np.log(value)
    return result


def macro_vectors(keys, histories, external):
    sessions = sorted({day for history in histories.values() for day in history})
    positions = {day: i for i, day in enumerate(sessions)}
    levels = np.column_stack([prior_closes(external[name], sessions) for name in MARKETS])
    closes = {name: {day: bar['close'] for day, bar in rows.items()} for name, rows in histories.items()}
    benchmark = benchmark_from_history(closes, sessions)
    market = np.log([benchmark[day] for day in sessions])
    dated = {}
    for day in {day for _, day in keys}:
        i = positions[day]
        if i < 126 or not np.isfinite(levels[[i, i - 5, i - 20]]).all():
            continue
        changes = np.diff(levels[i - 126:i + 1], axis=0)
        valid = np.isfinite(changes).all(axis=1)
        if valid.sum() < 100:
            continue
        reference = changes[valid]
        daily_scale = np.maximum(.0005, reference.std(axis=0))
        x = np.clip((reference - reference.mean(axis=0)) / daily_scale, -4, 4)
        trends = [np.tanh((levels[i] - levels[i - n]) / (np.sqrt(n) * daily_scale)) for n in (5, 20)]
        dated[day] = (sessions[i - 126:i + 1], np.diff(market[i - 126:i + 1])[valid], valid, x, trends)
    results = {}
    for symbol, day in keys:
        if day not in dated:
            continue
        stock_dates, sample_market, mask, x, trends = dated[day]
        close = np.array([closes[symbol].get(d, np.nan) for d in stock_dates])
        if not np.isfinite(close).all():
            continue
        y = np.diff(np.log(close))[mask] - sample_market
        y = np.clip((y - y.mean()) / max(.002, y.std()), -4, 4)
        exposure = (x * y[:, None]).mean(axis=0)
        results[symbol, day] = np.r_[*trends, exposure * trends[1]]
    return results


def rename(report):
    if isinstance(report, dict):
        return {name.replace('delivery', 'macro'): rename(value) for name, value in report.items()}
    if isinstance(report, str):
        return report.replace('delivery', 'macro')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for market in MARKETS:
        parser.add_argument('--' + market, required=True, type=Path)
    for panel in ('primary', 'secondary', 'earlier'):
        parser.add_argument('--' + panel, required=True, nargs=2, type=Path, metavar=('PRICES', 'REPLAY'))
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--settled-after', type=date.fromisoformat, help='Report a separate evaluation slice after this exit cutoff')
    args = parser.parse_args()
    external = {name: read_closes(getattr(args, name), 'NASDAQCOM' if name == 'nasdaq' else 'close') for name in MARKETS}
    panels = {}
    for label in ('primary', 'secondary', 'earlier'):
        prices, baseline = getattr(args, label)
        meta, histories = read_panel(prices, baseline)
        archives = archived_panel(prices, baseline)[1]
        keys = {key for cases, _, _ in archives.values() for key in cases}
        panels[label] = meta, archives, macro_vectors(keys, histories, external)
    result = {'policy': POLICY, 'feature_names': FEATURES, 'market_hashes': {m: file_digest(getattr(args, m)) for m in MARKETS},
              'horizons': {}}
    for horizon in HORIZONS:
        locked = None
        output = {}
        for name, (meta, archives, vectors) in panels.items():
            cases, stored, digest = archives[horizon]
            from_date = date(2016, 1, 1) if name == 'earlier' else FINAL_FROM
            compared = replay(selector_forecasts(cases, stored, horizon), vectors, HOLD_BAND_PCT[horizon], from_date,
                              locked, settled_after=args.settled_after)
            locked = compared['selected_on_primary']
            output[name] = {**rename(compared), 'prices_sha256': meta['prices_sha256'], 'baseline_sha256': digest}
        result['horizons'][horizon] = output
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
