"""Observed local CPU checks. 5,000 synthetic identities reuse 24 fixture path shapes."""

import json, platform, time, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))
from alpha.data import adapter, CATALOG, Dataset
from alpha.metrics import Context, compute_all
from alpha.scoring import universe, score
from alpha.main import Rule, screen_matcher

universe.cache_clear()
score.cache_clear()
start = time.perf_counter()
stocks = universe()
cold = time.perf_counter() - start
start = time.perf_counter()
for _ in range(100):
    universe()
warm = (time.perf_counter() - start) / 100

templates = [adapter.load(s[0]).as_of("2026-11-10") for s in CATALOG]
benchmarks = [np.array([b["close"] for b in d.bars]) for d in templates]
start = time.perf_counter()
available = 0
for i in range(5000):
    j = i % len(templates)
    d = templates[j]
    identity = dict(d.instrument, symbol=f"PERF{i:05d}")
    values = compute_all(
        Context(Dataset(identity, d.bars, d.financials, d.ownership), benchmarks[j])
    )
    available += sum(v["value"] is not None for v in values)
    if (i + 1) % 500 == 0:
        print(
            f"Computed {i+1}/5000 identities, {time.perf_counter()-start:.1f}s",
            flush=True,
        )
elapsed = time.perf_counter() - start

rows = [list(stocks.values())[i % len(stocks)] for i in range(5000)]
rule = Rule(
    mode="and",
    rules=[
        Rule(metric="03-01", op="gt", value=0),
        Rule(metric="01-01", op="gte", value=12),
    ],
)
times = []
for _ in range(30):
    start = time.perf_counter()
    matches = sum(map(screen_matcher(rule, stocks.values()), rows))
    times.append((time.perf_counter() - start) * 1000)
result = {
    "environment": {
        "python": platform.python_version(),
        "platform": platform.platform(),
    },
    "cold_universe_24_symbols_seconds": cold,
    "warm_cached_universe_seconds": warm,
    "full_registry_5000_identities": {
        "seconds": elapsed,
        "metrics_evaluated": 5000 * 270,
        "implemented_formula_calls": 5000 * 210,
        "non_null_results": available,
        "identity_count": 5000,
        "independent_path_shapes": 24,
        "note": "New calculation context per identity; fixtures reuse 24 deterministic path/statement shapes. Not a live 5,000-company dataset.",
    },
    "screen_5000_precomputed_rows": {
        "p50_ms": float(np.median(times)),
        "p95_ms": float(np.quantile(times, 0.95)),
        "matched": matches,
        "runs": 30,
    },
    "limitations": [
        "Local microbenchmark, not a concurrency/load SLA.",
        "No vendor latency, production DB history, delisting corpus or real 5,000-company data.",
    ],
}
(ROOT / "evidence/performance.json").write_text(
    json.dumps(result, indent=2), encoding="utf-8"
)
print(json.dumps(result, indent=2), flush=True)
