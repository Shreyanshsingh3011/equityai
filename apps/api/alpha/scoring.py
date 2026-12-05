"""Rules-based, sector-relative scoring. Raw values and ranks remain inspectable."""

from __future__ import annotations
import math
from functools import lru_cache
import numpy as np
from .data import adapter, CATALOG, CUTOFF, DATASET_VERSION, current_cutoff
from .metrics import Context, REGISTRY, compute_all

MODEL_VERSION = "rules-sector-v1.0"
FACTORS = {
    "quality": ["01-01", "01-03", "01-05", "01-15", "01-29", "01-31", "01-32"],
    "growth": ["02-01", "02-03", "02-13", "02-18", "02-21", "02-33", "02-34"],
    "valuation": ["03-01", "03-03", "03-05", "03-08", "03-13"],
    "resilience": ["04-01", "04-05", "04-08", "04-19", "04-20"],
    "technical": [
        "05-13",
        "05-14",
        "05-15",
        "05-16",
        "05-30",
        "05-31",
        "05-33",
        "05-50",
    ],
    "liquidity": ["06-01", "06-02", "06-03", "06-07", "06-09"],
    "governance": ["07-03", "07-04"],
    "risk": ["09-01", "09-03", "09-04", "09-08", "09-11", "09-12", "09-19"],
}
WEIGHTS = {
    "long_term": {
        "quality": 0.25,
        "growth": 0.20,
        "valuation": 0.20,
        "resilience": 0.15,
        "technical": 0.05,
        "liquidity": 0.05,
        "governance": 0.05,
        "risk": 0.05,
    },
    "swing": {
        "quality": 0.05,
        "growth": 0.05,
        "valuation": 0.05,
        "resilience": 0.05,
        "technical": 0.40,
        "liquidity": 0.20,
        "governance": 0.05,
        "risk": 0.15,
    },
    "intraday": {"technical": 0.5, "liquidity": 0.3, "risk": 0.2},
}


def universe(cutoff=None, dataset_version=None):
    from .market import state

    return _universe(cutoff or current_cutoff(), dataset_version or state()["version"])


@lru_cache(maxsize=12)
def _universe(cutoff, dataset_version):
    from .market import datasets as version_datasets

    datasets = [d.as_of(cutoff) for d in version_datasets(dataset_version)]
    # An explicitly synthetic equal-weight price index, never called NIFTY.
    lengths = {len(d.bars) for d in datasets}
    benchmark = None
    same_dates = len({tuple(b["date"] for b in d.bars) for d in datasets}) == 1
    if (
        dataset_version == DATASET_VERSION
        and len(lengths) == 1
        and next(iter(lengths)) > 0
        and same_dates
    ):
        prices = np.array([[b["close"] for b in d.bars] for d in datasets])
        benchmark = np.mean(prices / prices[:, 0, None], axis=0) * 100
    results = {}
    for d in datasets:
        context = Context(d, benchmark)
        values = compute_all(context)
        c = context.c
        try:
            mcap = context.mcap if len(c) and d.financials else None
        except ValueError:
            mcap = None
        results[d.instrument["symbol"]] = {
            **d.instrument,
            "price": float(c[-1]) if len(c) else None,
            "price_as_of": d.bars[-1]["date"] if d.bars else None,
            "change": float((c[-1] / c[-2] - 1) * 100) if len(c) > 1 else None,
            "market_cap": mcap,
            "metrics": {v["id"]: v for v in values},
            "as_of": cutoff,
            "dataset_version": dataset_version,
            "coverage": sum(v["value"] is not None for v in values) / 270,
            "financial_period": (
                d.financials[-1]["period_end"] if d.financials else None
            ),
            "sparkline": [float(v) for v in c[-60::2]],
            "warnings": (
                ["Synthetic fixture; no investment inference."]
                if d.instrument["data_status"] == "simulated"
                else list(d.instrument.get("quality_flags", []))
            )
            + [
                "Annual financials: latest reported fiscal 12-month period; no interpolated quarters.",
            ],
        }
    return results


universe.cache_clear = _universe.cache_clear


def rank_value(value, peers, direction):
    a = np.asarray(peers, dtype=float)
    if len(a) < 3:
        return None
    low, high = np.quantile(a, [0.05, 0.95])
    clipped = np.clip(a, low, high)
    v = float(np.clip(value, low, high))
    median = float(np.median(clipped))
    mad = float(np.median(abs(clipped - median)))
    z = 0.0 if mad == 0 else (v - median) / (1.4826 * mad)
    if direction == "lower":
        z = -z
    score = 100 / (1 + math.exp(-max(-8, min(8, z))))
    # Midrank including self. Identical peers all receive 50.
    percentile = (sum(a < value) + 0.5 * sum(a == value)) / len(a) * 100
    if direction == "lower":
        percentile = 100 - percentile
    return {
        "score": round(score, 3),
        "percentile": round(float(percentile), 3),
        "robust_z": round(z, 4),
        "peer_count": len(a),
    }


def score(symbol, model="long_term", cutoff=None, dataset_version=None):
    from .market import state

    return _score(
        symbol, model, cutoff or current_cutoff(), dataset_version or state()["version"]
    )


@lru_cache(maxsize=1024)
def _score(symbol, model, cutoff, dataset_version):
    if model not in WEIGHTS:
        raise ValueError("Unknown strategy model")
    all_ = universe(cutoff, dataset_version)
    stock = all_[symbol]
    if model == "intraday":
        return {
            "score": None,
            "reason": "LICENSED_INTRADAY_REQUIRED",
            "model": model,
            "model_version": MODEL_VERSION,
            "components": {},
            "coverage": 0,
            "weights": WEIGHTS[model],
            "as_of": cutoff,
            "warnings": [
                "Intraday analytics require entitled timestamped intraday data."
            ],
        }
    peers = [s for s in all_.values() if s["sector"] == stock["sector"]]
    components = {}
    details = {}
    for factor, ids in FACTORS.items():
        ranks = []
        for id in ids:
            value = stock["metrics"][id]["value"]
            values = [
                s["metrics"][id]["value"]
                for s in peers
                if s["metrics"][id]["value"] is not None
            ]
            rank = (
                None
                if value is None
                else rank_value(value, values, REGISTRY[id].direction)
            )
            details[id] = {
                "value": value,
                "direction": REGISTRY[id].direction,
                **(
                    rank
                    or {"score": None, "percentile": None, "peer_count": len(values)}
                ),
            }
            if rank:
                ranks.append(rank["score"])
        coverage = len(ranks) / len(ids)
        components[factor] = {
            "score": round(float(np.mean(ranks)), 2) if coverage >= 0.5 else None,
            "coverage": coverage,
            "metric_ids": ids,
            "weight": WEIGHTS[model].get(factor, 0),
        }
    available = sum(c["weight"] for c in components.values() if c["score"] is not None)
    contributions = {}
    for name, c in components.items():
        effective = (
            c["weight"] / available if c["score"] is not None and available else 0
        )
        c["effective_weight"] = effective
        c["contribution"] = (c["score"] or 0) * effective
        contributions[name] = c["contribution"]
    total = sum(contributions.values()) if available >= 0.6 else None
    return {
        "score": round(total, 2) if total is not None else None,
        "reason": None if total is not None else "INSUFFICIENT_FACTOR_COVERAGE",
        "model": model,
        "model_version": MODEL_VERSION,
        "components": components,
        "contributions": contributions,
        "coverage": available,
        "metric_coverage": stock["coverage"],
        "metric_details": details,
        "weights": WEIGHTS[model],
        "as_of": cutoff,
        "peer_universe": [s["symbol"] for s in peers],
        "warnings": stock["warnings"]
        + (
            ["Only three synthetic peers per industry; ranks are illustrative."]
            if stock["data_status"] == "simulated"
            else [
                f"Peer universe contains {len(peers)} currently available source-backed companies; coverage is required."
            ]
        )
        + [
            "Governance score uses pledge observations only; it is not a governance review.",
        ],
    }


score.cache_clear = _score.cache_clear


def summary(stock):
    s = _score(
        stock["symbol"],
        "long_term",
        stock["as_of"],
        stock.get("dataset_version", DATASET_VERSION),
    )
    return {k: v for k, v in stock.items() if k != "metrics"} | {
        "score": s["score"],
        "pe": stock["metrics"]["03-01"]["value"],
        "roe": stock["metrics"]["01-01"]["value"],
        "revenue_growth": stock["metrics"]["02-01"]["value"],
    }
