"""Bounded local API benchmark over 24 synthetic companies, never hosted data."""

import json, os, statistics, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

with tempfile.TemporaryDirectory(prefix="equityai-workspace-") as folder:
    os.environ.update(
        DATABASE_URL="sqlite:///" + str(Path(folder) / "benchmark.db"),
        DATABASE_SCHEMA="",
        APP_ENV="development",
        AUTO_MIGRATE="true",
        RATE_LIMIT_BACKEND="memory",
    )
    from fastapi.testclient import TestClient
    from alpha.main import app
    from alpha.store import engine
    from alpha.scoring import score

    try:
        with TestClient(app) as client:
            assert client.post("/api/v1/auth/demo").status_code == 200
            checks = {}
            for name, method, url, body in [
                ("personal_home", "GET", "/api/v1/workspace", None),
                (
                    "two_stock_comparison",
                    "POST",
                    "/api/v1/research/compare",
                    {"symbols": ["TCS", "INFY"], "model": "long_term"},
                ),
            ]:
                response = client.request(method, url, json=body)
                assert response.status_code == 200
                timings = []
                for _ in range(30):
                    started = time.perf_counter()
                    response = client.request(method, url, json=body)
                    assert response.status_code == 200
                    timings.append((time.perf_counter() - started) * 1000)
                checks[name] = {
                    "median_ms": round(statistics.median(timings), 2),
                    "p95_ms": round(sorted(timings)[28], 2),
                    "response_bytes": len(response.content),
                    "runs": 30,
                }
            data = response.json()
            full = len(json.dumps([score(s["symbol"]) for s in data["items"]]).encode())
            projected = len(json.dumps([s["analysis"] for s in data["items"]]).encode())
            result = {
                "environment": "local TestClient, SQLite, warm caches, 24 synthetic companies; excludes vendor/network latency",
                "endpoints": checks,
                "factor_payload_bytes": projected,
                "full_score_payload_bytes": full,
                "unused_metric_details_removed_bytes": full - projected,
            }
            (ROOT / "evidence/workspace-performance.json").write_text(
                json.dumps(result, indent=2)
            )
            print(json.dumps(result))
    finally:
        engine.dispose()
