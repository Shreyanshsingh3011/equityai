from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json, secrets
import pytest
from sqlalchemy import delete, select
from alpha import market, rate_limit, release_validation
from alpha.data import CUTOFF
from alpha.store import (
    db,
    User,
    Usage,
    Session,
    AuthAction,
    Observation,
    Resource,
    MarketPointer,
    MarketSnapshot,
    now,
)


@pytest.fixture
def operator(client):
    body = {
        "email": secrets.token_hex(8) + "@release.test",
        "name": "Release reviewer",
        "password": "release-review-password-42",
        "consent": True,
    }
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 200
    user = response.json()
    with db() as session:
        session.get(User, user["id"]).role = "admin"
    return client, user


@pytest.fixture
def source(operator):
    client, user = operator
    try:
        dataset = deepcopy(market.fixture.load("TCS"))
        dataset.instrument.update(
            data_status="end_of_day", source_id="upstox", retrieved_at=now()
        )
        with db() as session:
            market.save_snapshot(
                session, user["id"], dataset, [{"endpoint": "mock source for tests"}]
            )
            market.activate(session, user["id"], "upstox_internal")
        market.invalidate()
        yield operator
    finally:
        with db() as session:
            session.execute(delete(Resource).where(Resource.id == "market:active"))
            session.execute(delete(MarketPointer))
            session.execute(delete(MarketSnapshot))
        market.invalidate()


def comparison(client):
    preview = client.get("/api/v1/admin/validation/candidates?symbol=TCS").json()
    metric = next(value for value in preview["items"] if value["id"] == "01-01")
    return {
        "symbol": "TCS",
        "metric_id": "01-01",
        "dataset_version": preview["dataset_version"],
        "as_of": preview["as_of"],
        "reference_value": metric["value"],
        "reference_unit": metric["unit"],
        "reference_period": metric["reference_period"],
        "source_name": "Independent reference fixture",
        "source_url": "https://nsearchives.nseindia.com/test-reference.pdf",
        "source_locator": "Annual statement page 12",
        "independently_sourced": True,
    }


def test_shared_counter_is_atomic_private_and_windowed(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_SECRET", secrets.token_urlsafe(40))
    instant = 1780000000
    peer = "192.0.2.51"
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(lambda _: rate_limit.allow(peer, "auth", 7, instant)[0], range(30))
        )
    assert sum(results) == 7
    with db() as session:
        row = session.get(Usage, rate_limit.counter_id(peer, "auth", instant))
        assert row.count == 7
        assert peer not in row.id and peer not in row.user_id
    assert rate_limit.allow("192.0.2.52", "auth", 7, instant)[0]
    assert rate_limit.allow(peer, "auth", 7, instant + 60)[0]


def test_database_middleware_limits_survive_memory_clear(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "database")
    monkeypatch.setenv("RATE_LIMIT_SECRET", secrets.token_urlsafe(40))
    from alpha.main import limits

    # Keep this burst within one fixed-minute window, even on slow build hosts.
    original_allow = rate_limit.allow
    monkeypatch.setattr(
        rate_limit,
        "allow",
        lambda peer, bucket, capacity: original_allow(
            peer, bucket, capacity, 1780000020
        ),
    )

    for _ in range(30):
        assert client.post("/api/v1/auth/login", json={}).status_code == 422
        limits.clear()
    blocked = client.post("/api/v1/auth/login", json={})
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["retry-after"]) <= 60
    assert client.get("/api/v1/auth/me").status_code == 401


def test_limiter_failure_is_closed_and_sanitized(client, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "database")
    monkeypatch.setenv("RATE_LIMIT_SECRET", "")
    response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "RATE_LIMIT_UNAVAILABLE"
    assert "SECRET" not in response.text


def test_maintenance_retains_current_and_business_usage():
    from alpha.maintenance import run

    old = (datetime.now(timezone.utc).date() - timedelta(days=4)).isoformat()
    tag = secrets.token_hex(12)
    with db() as session:
        session.add(
            Usage(
                id=tag + "old",
                user_id=rate_limit.OWNER,
                day=old,
                feature="request_auth",
                count=1,
            )
        )
        session.add(
            Usage(id=tag + "business", user_id=tag, day=old, feature="reports", count=1)
        )
        session.add(
            Session(
                token_hash=tag + "expired",
                user_id=tag,
                expires_at="2000-01-01T00:00:00+00:00",
            )
        )
        session.add(
            Session(
                token_hash=tag + "current",
                user_id=tag,
                expires_at="2099-01-01T00:00:00+00:00",
            )
        )
    result = run()
    assert result["rate_limit_counters_deleted"] >= 1
    with db() as session:
        assert session.get(Usage, tag + "old") is None
        assert session.get(Usage, tag + "business") is not None
        assert session.get(Session, tag + "expired") is None
        assert session.get(Session, tag + "current") is not None


def test_release_controls_require_owner(authenticated):
    for path in ("/admin/release", "/admin/validation/candidates?symbol=TCS"):
        assert authenticated.get("/api/v1" + path).status_code == 403
    assert authenticated.post("/api/v1/admin/validation", json={}).status_code == 403


def test_demo_comparison_is_practice_and_idempotent(operator):
    client, _ = operator
    body = comparison(client)
    first = client.post("/api/v1/admin/validation", json=body)
    assert first.status_code == 200, first.text
    assert first.json()["passed"] and not first.json()["counts_towards_source_target"]
    assert client.post("/api/v1/admin/validation", json=body).json()["duplicate"]
    ready = client.get("/api/v1/admin/release").json()
    assert ready["compared_indicators"] == 0 and not ready["production_ready"]
    assert sum(row["required"] for row in ready["categories"]) == 130


@pytest.mark.parametrize(
    "change",
    [
        {"reference_unit": "USD"},
        {"reference_period": "2000-01-01"},
        {"source_url": "https://api.upstox.com/reference"},
        {"independently_sourced": False},
        {"reference_value": float("inf")},
        {"absolute_tolerance": 1000},
        {"relative_tolerance": 0.5},
    ],
)
def test_invalid_reference_comparisons_rejected(operator, change):
    client, _ = operator
    body = comparison(client) | change
    if "reference_value" in change:
        body["reference_value"] = "Infinity"
    assert client.post("/api/v1/admin/validation", json=body).status_code == 422


def test_real_source_target_counts_unique_metrics_and_latest_result(source):
    client, _ = source
    body = comparison(client)
    first = client.post("/api/v1/admin/validation", json=body)
    assert first.status_code == 200, first.text
    assert first.json()["counts_towards_source_target"]
    assert client.get("/api/v1/admin/release").json()["compared_indicators"] == 1
    failed = client.post(
        "/api/v1/admin/validation",
        json=body
        | {
            "reference_value": body["reference_value"] + 100,
            "review_notes": "Reference discrepancy recorded",
        },
    )
    assert not failed.json()["passed"]
    assert client.get("/api/v1/admin/release").json()["compared_indicators"] == 0
    assert (
        client.post(
            "/api/v1/admin/validation/" + failed.json()["id"] + "/withdraw",
            json={"reason": "Source transcription requires fresh review"},
        ).status_code
        == 200
    )
    # Withdrawing the latest receipt must not silently revive an earlier pass.
    assert client.get("/api/v1/admin/release").json()["compared_indicators"] == 0
    fresh = client.post(
        "/api/v1/admin/validation",
        json=body
        | {"review_notes": "Fresh source review after correcting transcription"},
    )
    assert fresh.json()["counts_towards_source_target"]
    assert client.get("/api/v1/admin/release").json()["compared_indicators"] == 1
    assert (
        client.post(
            "/api/v1/admin/validation/" + fresh.json()["id"] + "/withdraw",
            json={"reason": "Review explicitly withdrawn for retesting"},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/admin/release").json()["compared_indicators"] == 0


def test_engine_change_and_stale_source_cannot_reuse_comparison(source, monkeypatch):
    client, _ = source
    body = comparison(client)
    assert client.post("/api/v1/admin/validation", json=body).json()[
        "counts_towards_source_target"
    ]
    monkeypatch.setattr(
        release_validation, "engine_fingerprint", lambda: "new-engine-fingerprint"
    )
    assert client.get("/api/v1/admin/release").json()["compared_indicators"] == 0
    assert (
        client.post(
            "/api/v1/admin/validation", json=body | {"dataset_version": "stale-version"}
        ).status_code
        == 409
    )


def test_decimal_tolerance_handles_boundary_without_float_drift():
    assert release_validation.comparison_values(0.305, 0.3, 0.005, 0)[2]
    assert not release_validation.comparison_values(0.305001, 0.3, 0.005, 0)[2]
