"""Account recovery and provider boundary integration checks; no external calls."""

import hashlib, json, secrets, time
import httpx, pytest
from cryptography.fernet import Fernet
from sqlalchemy import delete, select
from alpha import market, upstox, security
from alpha.store import (
    User,
    Resource,
    AuthAction,
    AuthState,
    MarketSnapshot,
    MarketPointer,
    ProviderCredential,
    Job,
    db,
    now,
)
from alpha.metrics import Context, REGISTRY, compute
from alpha.backtest import run, BacktestConfig


@pytest.fixture
def account(client, monkeypatch):
    monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    body = {
        "email": secrets.token_hex(8) + "@example.test",
        "password": "test-account-password-42",
        "name": "Release test",
        "consent": True,
    }
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 200, response.text
    return client, body, response.json()


@pytest.fixture
def operator(account):
    client, body, user = account
    with db() as s:
        s.get(User, user["id"]).role = "admin"
    return account


def test_encryption_authenticated_and_unique(monkeypatch):
    monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    first = security.encrypt("private-token")
    assert first != security.encrypt("private-token")
    assert security.decrypt(first) == "private-token"
    monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    with pytest.raises(Exception):
        security.decrypt(first)


def test_totp_rfc6238_reference():
    # RFC 6238 SHA-1 vector at 59 seconds, truncated to six digits.
    assert security.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 1) == "287082"


def test_session_status_reads_do_not_exhaust_login_budget(authenticated):
    for _ in range(40):
        assert authenticated.get("/api/v1/auth/me").status_code == 200


def test_verification_one_use_and_expiry(account, monkeypatch):
    client, body, user = account
    sent = []
    monkeypatch.setattr(
        "alpha.account_routes.send_account_email",
        lambda email, kind, token: sent.append(token),
    )
    assert client.post("/api/v1/auth/verification/request").status_code == 200
    token = sent.pop()
    assert (
        client.post(
            "/api/v1/auth/verification/confirm", json={"token": token}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/auth/verification/confirm", json={"token": token}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/account/security").json()["email_verified"] is True
    with db() as s:
        expired = security.issue_action(s, s.get(User, user["id"]), "reset_password")
        s.flush()
        s.get(AuthAction, hashlib.sha256(expired.encode()).hexdigest()).expires_at = (
            "2000-01-01T00:00:00+00:00"
        )
    assert (
        client.post(
            "/api/v1/auth/password/reset",
            json={"token": expired, "password": "new-password-long-enough"},
        ).status_code
        == 422
    )


def test_password_reset_revokes_sessions(account, monkeypatch):
    client, body, user = account
    sent = []
    monkeypatch.setattr(
        "alpha.account_routes.send_account_email",
        lambda email, kind, token: sent.append(token),
    )
    assert (
        client.post(
            "/api/v1/auth/password/request", json={"email": body["email"]}
        ).status_code
        == 200
    )
    token = sent.pop()
    reset = {"token": token, "password": "new-password-long-enough-42"}
    assert client.post("/api/v1/auth/password/reset", json=reset).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/password/reset", json=reset).status_code == 422
    assert client.post("/api/v1/auth/login", json=body).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login", json=body | {"password": reset["password"]}
        ).status_code
        == 200
    )


def test_mfa_replay_and_one_use_recovery(account, monkeypatch):
    client, body, user = account
    enrolled = client.post(
        "/api/v1/account/mfa/enroll", json={"password": body["password"]}
    )
    assert enrolled.status_code == 200
    step = int(time.time() // 30)
    secret = enrolled.json()["secret"]
    confirm = client.post(
        "/api/v1/account/mfa/confirm", json={"code": security.totp(secret, step)}
    )
    assert confirm.status_code == 200
    codes = confirm.json()["recovery_codes"]
    assert len(set(codes)) == 8
    with db() as s:
        state = s.get(AuthState, user["id"])
        assert secret not in state.mfa_secret
        assert all(c not in state.recovery_hashes for c in codes)
    client.post("/api/v1/auth/logout")
    assert client.post("/api/v1/auth/login", json=body).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login", json=body | {"totp_code": security.totp(secret, step)}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login", json=body | {"totp_code": codes[0]}
        ).status_code
        == 200
    )
    client.post("/api/v1/auth/logout")
    assert (
        client.post(
            "/api/v1/auth/login", json=body | {"totp_code": codes[0]}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json=body | {"totp_code": security.totp(secret, step + 1)},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/account/mfa/disable",
            json={"password": body["password"], "code": codes[1]},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/auth/me").status_code == 401


def test_email_is_explicitly_unconfigured(account, monkeypatch):
    client, _, _ = account
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert (
        client.get("/api/v1/account/security").json()["email_delivery"]
        == "unconfigured"
    )
    assert client.post("/api/v1/auth/verification/request").status_code == 503
    assert (
        client.post(
            "/api/v1/auth/password/request", json={"email": "missing@example.test"}
        ).status_code
        == 503
    )


def dataset():
    return upstox.normalize(
        {
            "trading_symbol": "TESTEQ",
            "name": "Source company",
            "isin": "INE000000000",
            "instrument_key": "NSE_EQ|INE000000000",
        },
        {"sector": "Banks"},
        {
            "income_statement": [
                {
                    "category": "revenue",
                    "history": [{"period": "Mar 2026", "value": 12}],
                }
            ]
        },
        {
            "history": [
                {"period": "Mar 2026", "total_asset": 100, "total_liability": 60}
            ]
        },
        {},
        [],
        [
            ["2026-11-09T00:00:00+05:30", 100, 105, 99, 104, 1000],
            ["2026-11-10T00:00:00+05:30", 104, 110, 102, 108, 1100],
        ],
        "2026-11-11T10:00:00+00:00",
    )


def test_provider_units_availability_and_no_invented_inputs():
    d = dataset()
    assert d.financials[0]["revenue"] == 120
    assert d.financials[0]["equity"] == 400
    assert d.instrument["sector"] == "Banking"
    assert "shares" not in d.financials[0]
    assert d.as_of("2026-11-10").financials == []
    assert d.as_of("2026-11-10").bars == []
    assert len(d.as_of("2026-11-11").bars) == 2
    result = compute(REGISTRY["03-01"], Context(d))
    assert result["value"] is None
    assert all("synthetic" not in ref for ref in result["source_refs"])


def test_invalid_provider_ohlcv_rejected():
    with pytest.raises(ValueError, match="Invalid provider OHLCV"):
        upstox.normalize(
            {"trading_symbol": "X", "name": "X", "isin": "X", "instrument_key": "X"},
            {},
            {},
            {},
            {},
            [],
            [["2026-11-10T00:00:00+05:30", 100, 99, 98, 100, 5]],
            now(),
        )


def test_provider_http_errors_never_echo_token():
    client = upstox.UpstoxClient(
        "secret-never-echo",
        httpx.MockTransport(
            lambda request: httpx.Response(401, json={"token": "secret-never-echo"})
        ),
    )
    try:
        with pytest.raises(ValueError) as exc:
            client.get("/v2/fundamentals/test/profile")
        assert "secret-never-echo" not in str(exc.value)
    finally:
        client.close()


def test_provider_activation_separation_and_owner_boundary(operator):
    client, body, user = operator
    d = dataset()
    try:
        with db() as s:
            market.save_snapshot(
                s, user["id"], d, [{"endpoint": "test", "response": {"revenue": 12}}]
            )
            market.activate(s, user["id"], "upstox_internal")
        market.invalidate()
        assert [row[0] for row in market.catalog()] == ["TESTEQ"]
        assert (
            client.get("/api/v1/instruments").json()["items"][0]["symbol"] == "TESTEQ"
        )
        assert client.get("/api/v1/market/overview").status_code == 200
        screening = client.post(
            "/api/v1/screens/run",
            json={"rule": {"metric": "03-01", "op": "gt", "value": 0}},
        )
        assert screening.status_code == 200
        assert screening.json()["data_status"] != "simulated"
        assert (
            screening.json()["as_of"]
            == client.get("/api/v1/market/overview").json()["as_of"]
        )
        assert client.get("/api/v1/instruments/TCS").status_code == 404
        assert client.post("/api/v1/auth/demo").status_code == 403
        assert (
            client.get("/api/v1/instruments/TESTEQ/provenance").json()["entitlement"]
            == "internal-development-only"
        )
        assert (
            client.post(
                "/api/v1/backtests",
                json={
                    "symbols": ["TESTEQ"],
                    "start": "2024-01-01",
                    "end": "2026-11-10",
                },
            ).status_code
            == 422
        )
        client.post("/api/v1/auth/logout")
        assert client.get("/api/v1/instruments").status_code == 401
        assert (
            client.post(
                "/api/v1/auth/register",
                json={
                    "email": secrets.token_hex(8) + "@example.test",
                    "password": "long-test-password-42",
                    "name": "Other",
                    "consent": True,
                },
            ).status_code
            == 200
        )
        for path in [
            "/instruments",
            "/market/overview",
            "/portfolios",
            "/research/history?symbol=TESTEQ",
            "/admin/providers",
        ]:
            assert client.get("/api/v1" + path).status_code == 403, path
    finally:
        with db() as s:
            s.execute(delete(Resource).where(Resource.id == "market:active"))
            s.execute(delete(MarketPointer))
            s.execute(delete(MarketSnapshot))
        market.invalidate()


def test_score_history_owned_and_idempotent(account):
    client, body, user = account
    first = client.post("/api/v1/research/snapshots", json={"symbol": "TCS"})
    assert first.status_code == 200
    assert (
        client.post("/api/v1/research/snapshots", json={"symbol": "TCS"}).json()[
            "duplicate"
        ]
        is True
    )
    assert len(client.get("/api/v1/research/history?symbol=TCS").json()["items"]) == 1
    client.post("/api/v1/auth/demo")
    assert client.get("/api/v1/research/history?symbol=TCS").json()["items"] == []


def test_scheduler_requires_secret(client, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "private-scheduler-key")
    assert client.get("/api/v1/internal/jobs").status_code == 403
    assert (
        client.get(
            "/api/v1/internal/jobs",
            headers={"Authorization": "Bearer private-scheduler-key"},
        ).status_code
        == 200
    )


def test_owner_bootstrap_once(client, monkeypatch):
    monkeypatch.setenv(
        "BOOTSTRAP_SECRET", "local-browser-verification-key-not-for-production"
    )
    with db() as s:
        admins = list(s.scalars(select(User.id).where(User.role == "admin")))
        for id in admins:
            s.get(User, id).role = "user"
    body = {
        "email": secrets.token_hex(8) + "@example.test",
        "password": "browser-owner-password-42",
        "name": "Owner test",
        "setup_key": "local-browser-verification-key-not-for-production",
    }
    try:
        response = client.post("/api/v1/auth/bootstrap", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["role"] == "admin"
        assert client.post("/api/v1/auth/bootstrap", json=body).status_code == 409
    finally:
        with db() as s:
            owner = s.scalar(select(User).where(User.email == body["email"]))
            if owner:
                owner.role = "user"
            for id in admins:
                s.get(User, id).role = "admin"


def test_score_alert_event_alert_and_source_reference(operator):
    client, body, user = operator
    response = client.post(
        "/api/v1/alerts",
        json={"symbol": "TCS", "kind": "score", "score_threshold": 0, "op": "above"},
    )
    assert response.status_code == 200 and response.json()["triggered"]
    assert (
        client.post(
            "/api/v1/alerts",
            json={"symbol": "TCS", "kind": "score", "score_threshold": 101},
        ).status_code
        == 422
    )
    created = client.post(
        "/api/v1/alerts",
        json={"symbol": "TCS", "kind": "event", "event_type": "earnings"},
    ).json()
    event = {
        "symbol": "TCS",
        "event_type": "earnings",
        "headline": "Synthetic earnings announcement for testing",
        "source_url": "https://example.test/filing/test-earnings",
        "published_at": now(),
        "internal_use_attested": True,
    }
    imported = client.post("/api/v1/admin/events", json=event)
    assert imported.status_code == 200, imported.text
    assert client.post("/api/v1/admin/events", json=event).json()["duplicate"] is True
    alert = next(
        row
        for row in client.get("/api/v1/alerts").json()["items"]
        if row["id"] == created["id"]
    )
    assert alert["triggered"] and alert["event_source_url"] == event["source_url"]
    assert alert["event_id"] == imported.json()["id"]
    assert (
        client.post(
            "/api/v1/admin/events", json=event | {"source_url": "javascript:alert(1)"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/admin/events", json=event | {"internal_use_attested": False}
        ).status_code
        == 422
    )


def test_provider_job_retry_reclaims_expired_lease(operator, monkeypatch):
    from alpha.provider_routes import run_ingestion_job

    client, body, user = operator
    id = secrets.token_hex(16)
    with db() as s:
        s.add(
            Job(
                id=id,
                kind="upstox_sync",
                status="running",
                attempts=1,
                payload=json.dumps(
                    {
                        "symbol": "TESTEQ",
                        "user_id": user["id"],
                        "_lease_until": "2000-01-01T00:00:00+00:00",
                    }
                ),
            )
        )
    monkeypatch.setattr(
        upstox, "sync", lambda symbol: (dataset(), [{"endpoint": "mock"}])
    )
    try:
        result = run_ingestion_job(id)
        assert result["status"] == "complete"
        assert run_ingestion_job(id)["duplicate"] is True
        with db() as s:
            assert s.get(Job, id).attempts == 2
    finally:
        with db() as s:
            s.execute(delete(MarketPointer))
            s.execute(delete(MarketSnapshot))
            s.delete(s.get(Job, id))
        market.invalidate()


def test_market_versions_pin_immutable_inputs_during_activation(operator):
    from copy import deepcopy
    from alpha.scoring import universe
    from alpha.data import DATASET_VERSION

    client, body, user = operator
    original = dataset()
    try:
        with db() as s:
            market.save_snapshot(s, user["id"], original, [])
            first = market.activate(s, user["id"], "upstox_internal")["version"]
        market.invalidate()
        updated = deepcopy(original)
        updated.bars[-1]["close"] = 106
        with db() as s:
            market.save_snapshot(s, user["id"], updated, [])
            second = market.activate(s, user["id"], "upstox_internal")["version"]
        market.invalidate()
        assert universe("2026-11-11", first)["TESTEQ"]["price"] == 108
        assert universe("2026-11-11", second)["TESTEQ"]["price"] == 106
        assert len(universe("2026-11-10", DATASET_VERSION)) == 24
    finally:
        with db() as s:
            s.execute(delete(Resource).where(Resource.id == "market:active"))
            s.execute(delete(MarketPointer))
            s.execute(delete(MarketSnapshot))
        market.invalidate()
