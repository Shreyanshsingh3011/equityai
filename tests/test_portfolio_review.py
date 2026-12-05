import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select, delete
from alpha.main import app
from alpha import portfolio_review as pr
from alpha.portfolio import ledger
from alpha.store import db, Resource


def report(client):
    response = client.get("/api/v1/portfolio-review")
    assert response.status_code == 200, response.text
    return response.json()


def limits(client, revision=0, **values):
    return client.put(
        "/api/v1/portfolio-review/limits", json={"revision": revision, **values}
    )


def preview(client, value, **changes):
    return client.post(
        "/api/v1/portfolio-review/stress",
        json={"portfolio_fingerprint": value["portfolio_fingerprint"], **changes},
    )


def create_note(client, title, review_on, status="exploring"):
    r = client.post(
        "/api/v1/journal",
        json={
            "symbol": "TCS",
            "title": title,
            "review_on": review_on,
            "status": status,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_review_requires_account(client):
    assert client.get("/api/v1/portfolio-review").status_code == 401
    assert client.get("/api/v1/review-centre").status_code == 401
    assert limits(client).status_code == 401
    assert (
        client.post(
            "/api/v1/portfolio-review/stress", json={"portfolio_fingerprint": "a" * 64}
        ).status_code
        == 401
    )


def test_ledger_retains_moving_average_and_fees():
    value = ledger(
        [
            {
                "symbol": "TCS",
                "side": "BUY",
                "date": "2025-01-02",
                "quantity": 10,
                "price": 100,
                "fees": 10,
            },
            {
                "symbol": "TCS",
                "side": "SELL",
                "date": "2025-01-03",
                "quantity": 4,
                "price": 120,
                "fees": 2,
            },
        ]
    )
    assert value["holdings"]["TCS"]["quantity"] == 6
    assert value["holdings"]["TCS"]["cost"] == pytest.approx(606)
    assert value["realized"] == pytest.approx(74)
    assert value["fees"] == 12


def test_review_preserves_existing_ledger_order_for_equal_recording_times(authenticated):
    user=authenticated.get('/api/v1/auth/me').json()
    with db() as session:
        session.execute(delete(Resource).where(Resource.user_id==user['id'],Resource.kind=='transaction'))
        for identifier,side,quantity,price,fee in [('z-buy','BUY',10,100,10),('a-sell','SELL',4,120,2)]:
            session.add(Resource(id=user['id']+identifier,user_id=user['id'],kind='transaction',
                created_at='2025-01-02T00:00:00+00:00',payload=json.dumps({'symbol':'TCS','side':side,
                'date':'2025-01-02','quantity':quantity,'price':price,'fees':fee})))
    old=authenticated.get('/api/v1/portfolios')
    assert old.status_code==200,old.text
    current=report(authenticated)
    assert current['positions'][0]['quantity']==old.json()['positions'][0]['quantity']==6
    assert current['positions'][0]['cost']==pytest.approx(old.json()['positions'][0]['cost'])


def test_exposure_conserves_values_and_has_no_recommended_limits(authenticated):
    value = report(authenticated)
    assert value["nav"] == pytest.approx(sum(p["value"] for p in value["positions"]))
    assert sum(p["weight_pct"] for p in value["positions"]) == pytest.approx(100)
    assert sum(s["weight_pct"] for s in value["sectors"]) == pytest.approx(100)
    assert value["limits"]["position_limit_pct"] is None and value["breaches"] == []
    assert value["effective_positions"] == pytest.approx(1 / value["concentration_hhi"])
    assert value["data_status"] == "simulated" and value["dataset_version"]


@pytest.mark.parametrize("shock", [-100, -10, 0, 50, 500])
def test_parallel_stress_has_analytic_reference_and_no_ledger_mutation(
    authenticated, shock
):
    value = report(authenticated)
    before = authenticated.get("/api/v1/portfolios").json()["transactions"]
    r = preview(authenticated, value, market_shock_pct=shock)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["projected_value"] == pytest.approx(value["nav"] * (1 + shock / 100))
    if shock == 0:
        assert result["change"] == 0
    assert result["change_pct"] == pytest.approx(shock, abs=1e-10)
    assert authenticated.get("/api/v1/portfolios").json()["transactions"] == before
    assert "subject to market risk" in result["disclaimer"]


def test_sector_override_replaces_market_move(authenticated):
    value = report(authenticated)
    sector = value["sectors"][0]["sector"]
    r = preview(authenticated, value, market_shock_pct=-10, sector_shocks={sector: -25})
    assert r.status_code == 200
    for row in r.json()["positions"]:
        expected = -25 if row["sector"] == sector else -10
        assert row["shock_pct"] == expected
        assert row["projected_value"] == pytest.approx(
            row["value"] * (1 + expected / 100)
        )
    assert (
        preview(authenticated, value, sector_shocks={"Unknown sector": -20}).status_code
        == 422
    )


def test_sector_breakdown_reconciles_multiple_overrides(authenticated):
    initial = report(authenticated)
    first, second = [row["sector"] for row in initial["sectors"][:2]]
    result = preview(authenticated, initial, market_shock_pct=-10, sector_shocks={first: -25, second: 5})
    assert result.status_code == 200, result.text
    value = result.json()
    rows = {row["sector"]: row for row in value["sector_effects"]}
    assert value["market_only_value"] == pytest.approx(initial["nav"] * 0.9)
    assert rows[first]["override_effect"] == pytest.approx(rows[first]["current_value"] * -0.15)
    assert rows[second]["override_effect"] == pytest.approx(rows[second]["current_value"] * 0.15)
    assert rows[first]["is_override"] and rows[second]["is_override"]
    for name, row in rows.items():
        if name not in (first, second):
            assert not row["is_override"] and row["override_effect"] == pytest.approx(0)
        assert row["projected_value"] == pytest.approx(sum(p["projected_value"] for p in value["positions"] if p["sector"] == name))
    assert sum(row["change"] for row in rows.values()) == pytest.approx(value["change"])
    assert value["projected_value"] == pytest.approx(value["market_only_value"] + value["override_effect"])


def test_saved_assumptions_are_private_idempotent_and_exportable(authenticated):
    c = authenticated
    path = "/api/v1/portfolio-review/scenarios"
    body = {
        "request_id": str(uuid4()),
        "name": "  Banking sensitivity  ",
        "market_shock_pct": -10,
        "sector_shocks": {"Banking": -25},
    }
    response = c.post(path, json=body)
    assert response.status_code == 201, response.text
    saved = response.json()
    assert saved["name"] == "Banking sensitivity"
    assert set(saved) == {*body, "created_at"}
    assert c.post(path, json=body).json() == saved
    assert c.post(path, json={**body, "name": "Other"}).status_code == 409
    assert c.post(path, json={**body, "request_id": str(uuid4()), "name": "BANKING SENSITIVITY"}).status_code == 409
    assert c.get(path).json()["items"] == [saved]
    records = c.get("/api/v1/account/export").json()["records"]
    assert sum(row["kind"] == pr.SCENARIO_KIND for row in records) == 1
    with TestClient(app) as other:
        assert other.get(path).status_code == 401
        assert other.post("/api/v1/auth/demo").status_code == 200
        assert other.get(path).json()["items"] == []
        assert other.delete(path + "/" + body["request_id"]).status_code == 404
    assert c.get(path).json()["items"] == [saved]
    assert c.delete(path + "/" + body["request_id"]).status_code == 200
    assert c.get(path).json()["items"] == []


def test_saved_scenario_rejects_unbounded_moves_and_respects_capacity(authenticated, monkeypatch):
    monkeypatch.setattr(pr, "SCENARIO_LIMIT", 1)
    path = "/api/v1/portfolio-review/scenarios"
    body = {"request_id": str(uuid4()), "name": "Wide market move", "market_shock_pct": -10}
    for changes in ({"market_shock_pct": -101}, {"name": "  "}, {"sector_shocks": {"Unknown": 0}}, {"projected_value": 100}):
        assert authenticated.post(path, json={**body, **changes}).status_code == 422
    assert authenticated.post(path, json=body).status_code == 201
    assert authenticated.post(path, json=body).status_code == 201
    another = {**body, "request_id": str(uuid4()), "name": "Another move"}
    assert authenticated.post(path, json=another).status_code == 429
    assert authenticated.delete(path + "/" + body["request_id"]).status_code == 200
    assert authenticated.post(path, json=another).status_code == 201


def test_holdings_change_rejects_stale_scenario(authenticated):
    value = report(authenticated)
    r = authenticated.post(
        "/api/v1/portfolios/transactions",
        json={
            "symbol": "TCS",
            "side": "BUY",
            "date": "2026-11-10",
            "quantity": 1,
            "price": 100,
            "fees": 0,
        },
    )
    assert r.status_code == 200
    assert preview(authenticated, value, market_shock_pct=-10).status_code == 409


def test_limits_are_user_choices_and_concurrent_edits_do_not_overwrite(authenticated):
    with ThreadPoolExecutor(max_workers=2) as pool:
        values = list(
            pool.map(lambda cap: limits(authenticated, position_limit_pct=cap), [1, 2])
        )
    assert sorted(r.status_code for r in values) == [200, 409]
    value = report(authenticated)
    assert value["limits"]["revision"] == 1
    assert value["breaches"]
    for breach in value["breaches"]:
        assert breach["observed_pct"] > breach["limit_pct"]
    assert limits(authenticated, revision=0, position_limit_pct=50).status_code == 409
    assert limits(authenticated, revision=1).status_code == 200
    assert report(authenticated)["breaches"] == []


def test_accounts_cannot_replay_snapshots_or_read_other_limits(authenticated):
    limits(authenticated, position_limit_pct=1)
    owned = report(authenticated)
    create_note(authenticated, "Private due thesis", "2020-01-01")
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert report(other)["limits"]["revision"] == 0
        assert other.get("/api/v1/review-centre").json()["due_notes"] == []
        assert preview(other, owned, market_shock_pct=-10).status_code == 409
    exported = authenticated.get("/api/v1/account/export").json()["records"]
    assert any(row["kind"] == "portfolio_limits" for row in exported)


def test_due_notes_use_india_day_and_exclude_archived(authenticated, monkeypatch):
    create_note(authenticated, "Due on 20th", "2026-11-20")
    create_note(authenticated, "Due on 21st", "2026-11-21")
    create_note(authenticated, "Archived", "2020-01-01", "archived")
    monkeypatch.setattr(pr, "now", lambda: "2026-11-20T18:29:59+00:00")
    first = authenticated.get("/api/v1/review-centre").json()
    assert first["today"] == "2026-11-20" and len(first["due_notes"]) == 1
    monkeypatch.setattr(pr, "now", lambda: "2026-11-20T18:30:00+00:00")
    second = authenticated.get("/api/v1/review-centre").json()
    assert second["today"] == "2026-11-21" and len(second["due_notes"]) == 2
    assert [row["overdue_days"] for row in second["due_notes"]] == [1, 0]


def test_internal_quotes_are_not_exposed_to_regular_users(authenticated, monkeypatch):
    create_note(authenticated, "My own note", "2020-01-01")
    monkeypatch.setattr(
        pr.market,
        "state",
        lambda: {
            "mode": "upstox_internal",
            "version": "internal-test",
            "status": "internal",
        },
    )
    assert authenticated.get("/api/v1/portfolio-review").status_code == 403
    r = authenticated.get("/api/v1/review-centre")
    assert r.status_code == 200, r.text
    assert (
        len(r.json()["due_notes"]) == 1 and r.json()["portfolio_error"]["status"] == 403
    )
    assert r.json()["portfolio_breaches"] == []


def test_empty_portfolio_does_not_fabricate_risk(authenticated):
    user = authenticated.get("/api/v1/auth/me").json()
    with db() as session:
        session.execute(
            delete(Resource).where(
                Resource.user_id == user["id"], Resource.kind == "transaction"
            )
        )
    value = report(authenticated)
    assert (
        value["nav"] == 0
        and value["positions"] == []
        and value["effective_positions"] is None
    )
    assert preview(authenticated, value, market_shock_pct=-10).status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"position_limit_pct": 101},
        {"sector_limit_pct": -1},
        {"top_three_limit_pct": float("nan")},
        {"revision": -1},
    ],
)
def test_limits_reject_invalid_values(body):
    with pytest.raises(ValidationError):
        pr.LimitsBody.model_validate({"revision": 0, **body})


@pytest.mark.parametrize("shock", [-100.1, 500.1, float("inf"), float("nan")])
def test_stress_rejects_unbounded_moves(shock):
    with pytest.raises(ValidationError):
        pr.StressBody.model_validate(
            {"portfolio_fingerprint": "a" * 64, "market_shock_pct": shock}
        )


def test_source_activation_during_calculation_requires_refresh(
    authenticated, monkeypatch
):
    current = dict(pr.market.state())
    original = pr.universe
    monkeypatch.setattr(pr.market, "state", lambda: current.copy())

    def changed(*args):
        value = original(*args)
        current["version"] = "changed-after-snapshot"
        return value

    monkeypatch.setattr(pr, "universe", changed)
    assert authenticated.get("/api/v1/portfolio-review").status_code == 409
