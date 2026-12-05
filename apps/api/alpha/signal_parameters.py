"""Capture the supported numerical inputs used for the broad model audit."""

from bisect import bisect_right
from math import isfinite, log
from statistics import covariance, stdev, variance


SNAPSHOT_VERSION = "research-parameters-v1"
PEER_PREFIX = "peer_"
STOCK_PREFIX = "stock_"
STOCK_WINDOWS = (20, 63, 126, 252)


def usable_value(row):
    value = row["value"]
    if (
        row["validity_status"] == "valid"
        and row["source_refs"]
        and type(value) in (int, float)
        and isfinite(value)
    ):
        return value
    return None


def parameter_snapshot(metrics, price_as_of, peers=()):
    # Use computed observations with source references and preserve their raw units.
    values = {
        metric_id: value
        for metric_id, row in metrics.items()
        if (value := usable_value(row)) is not None
    }
    peers = tuple(peers)
    percentiles = {}
    if len(peers) >= 3:
        for name, value in values.items():
            comparison = [
                observed
                for peer in peers
                if name in peer and (observed := usable_value(peer[name])) is not None
            ]
            if len(comparison) >= 3:
                less = sum(peer < value for peer in comparison)
                equal = sum(peer == value for peer in comparison)
                percentiles[name] = (less + 0.5 * equal) / len(comparison)
    return {
        "version": SNAPSHOT_VERSION,
        "price_as_of": price_as_of,
        "values": values,
        "sector_percentiles": percentiles,
    }


def market_inputs(benchmark, sessions, available_through):
    anchor = bisect_right(sessions, available_through) - 1
    inputs = {}
    for window in (20, 63, 126):
        if anchor < window:
            continue
        levels = [log(benchmark[day]) for day in sessions[anchor - window : anchor + 1]]
        changes = [after - before for before, after in zip(levels, levels[1:])]
        inputs[f"market_return_{window}"] = levels[-1] - levels[0]
        inputs[f"market_volatility_{window}"] = stdev(changes)
    return inputs


def stock_inputs(stock, benchmark, sessions, available_through):
    """Use only aligned adjusted closes known before the forecast."""
    anchor = bisect_right(sessions, available_through) - 1
    features = {}
    for window in STOCK_WINDOWS:
        if anchor < window:
            continue
        days = sessions[anchor - window : anchor + 1]
        if any(day not in stock or day not in benchmark for day in days):
            continue
        levels = [log(stock[day]) for day in days]
        index = [log(benchmark[day]) for day in days]
        changes = [end - start for start, end in zip(levels, levels[1:])]
        index_changes = [end - start for start, end in zip(index, index[1:])]
        peak = levels[0]
        drawdown = 0.0
        for level in levels[1:]:
            peak = max(peak, level)
            drawdown = min(drawdown, level - peak)
        total = levels[-1] - levels[0]
        features.update({
            f"stock_return_{window}": total,
            f"stock_relative_return_{window}": total - (index[-1] - index[0]),
            f"stock_volatility_{window}": stdev(changes),
            f"stock_log_drawdown_{window}": drawdown,
        })
        index_variance = variance(index_changes)
        if index_variance > 1e-12:
            features[f"stock_beta_{window}"] = covariance(changes, index_changes) / index_variance
    return features
