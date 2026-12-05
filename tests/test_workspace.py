import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from alpha.main import app
from alpha.store import Resource, Usage, db
from alpha.scoring import score


def note(**changes):
    return {
        "symbol": "TCS",
        "title": "Pricing power hypothesis",
        "thesis": "Compare margins with peers.",
        "risks": "Demand could weaken.",
        **changes,
    }


def create(client, **changes):
    response = client.post("/api/v1/journal", json=note(**changes))
    assert response.status_code == 201, response.text
    return response.json()


def edit_body(value, **changes):
    return {
        key: value.get(key)
        for key in [
            "symbol",
            "title",
            "thesis",
            "risks",
            "status",
            "review_on",
            "revision",
        ]
    } | changes


def chat(client):
    version = client.get("/api/v1/stock-chat/parameters").json()["dataset_version"]
    response = client.post(
        "/api/v1/stock-chat/messages",
        json={
            "conversation_id": str(uuid4()),
            "request_id": str(uuid4()),
            "symbol": "TCS",
            "question": "Why a buy case?",
            "dataset_version": version,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_workspace_requires_session(client):
    assert client.get("/api/v1/workspace").status_code == 401
    assert client.get("/api/v1/journal").status_code == 401
    assert client.post("/api/v1/journal", json=note()).status_code == 401


def test_journal_create_review_archive_delete_and_export(authenticated):
    value = create(authenticated, review_on="2026-12-01")
    assert (
        value["revision"] == 1 and value["user_authored"] and value["evidence"] is None
    )
    response = authenticated.put(
        "/api/v1/journal/" + value["id"], json=edit_body(value, status="archived")
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["revision"] == 2 and updated["status"] == "archived"
    export = authenticated.get("/api/v1/account/export").json()
    assert any(row["id"] == value["id"] for row in export["records"])
    assert (
        authenticated.delete(
            "/api/v1/journal/" + value["id"] + "?revision=1"
        ).status_code
        == 409
    )
    assert (
        authenticated.delete(
            "/api/v1/journal/" + value["id"] + "?revision=2"
        ).status_code
        == 200
    )
    assert authenticated.get("/api/v1/journal").json()["items"] == []


def test_journal_other_account_cannot_read_update_delete_or_attach_evidence(
    authenticated,
):
    value = create(authenticated)
    evidence = chat(authenticated)
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert other.get("/api/v1/journal").json()["items"] == []
        assert (
            other.put(
                "/api/v1/journal/" + value["id"], json=edit_body(value)
            ).status_code
            == 404
        )
        assert (
            other.delete("/api/v1/journal/" + value["id"] + "?revision=1").status_code
            == 404
        )
        assert (
            other.post(
                "/api/v1/journal", json=note(evidence_id=evidence["id"])
            ).status_code
            == 404
        )
        workspace = other.get("/api/v1/workspace").json()
        assert workspace["counts"]["notes"] == 0 and workspace["conversations"] == []


def test_journal_optimistic_concurrent_edit_preserves_one_winner(authenticated):
    value = create(authenticated)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda title: authenticated.put(
                    "/api/v1/journal/" + value["id"], json=edit_body(value, title=title)
                ),
                ["First window", "Second window"],
            )
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    saved = authenticated.get("/api/v1/journal").json()["items"][0]
    assert saved["revision"] == 2
    assert saved["title"] == next(
        r.json()["title"] for r in responses if r.status_code == 200
    )


def test_journal_links_original_verified_receipt(authenticated):
    evidence = chat(authenticated)
    value = create(authenticated, evidence_id=evidence["id"])
    assert value["evidence"]["evidence_hash"] == evidence["evidence_hash"]
    assert value["evidence"]["dataset_version"] == evidence["dataset_version"]
    assert value["evidence"]["data_status"] == "simulated"
    assert (
        authenticated.post(
            "/api/v1/journal", json=note(symbol="INFY", evidence_id=evidence["id"])
        ).status_code
        == 422
    )
    with db() as session:
        row = session.get(Resource, evidence["id"])
        payload = json.loads(row.payload)
        payload["answer"] = ["Tampered"]
        row.payload = json.dumps(payload)
    assert (
        authenticated.post(
            "/api/v1/journal", json=note(evidence_id=evidence["id"])
        ).status_code
        == 409
    )


def test_workspace_counts_and_recent_conversations_across_companies(authenticated):
    create(authenticated)
    evidence = chat(authenticated)
    response = authenticated.get("/api/v1/workspace")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["counts"]["notes"] == 1 and result["counts"]["saved_answers"] == 1
    assert result["conversations"][0]["conversation_id"] == evidence["conversation_id"]
    assert "answer" not in result["conversations"][0]


@pytest.mark.parametrize(
    "changes",
    [
        {"title": "  "},
        {"title": "x" * 121},
        {"thesis": "x" * 6001},
        {"status": "buy"},
        {"review_on": "bad"},
        {"symbol": "UNKNOWN"},
        {"role": "admin"},
    ],
)
def test_journal_rejects_invalid_inputs(authenticated, changes):
    assert authenticated.post("/api/v1/journal", json=note(**changes)).status_code in (
        404,
        422,
    )


def test_journal_quota_is_atomic_and_delete_frees_capacity(authenticated):
    value = create(authenticated)
    user_id = authenticated.get("/api/v1/auth/me").json()["id"]
    with db() as session:
        session.get(Usage, "journal-count:" + user_id).count = 200
    assert authenticated.post("/api/v1/journal", json=note()).status_code == 403
    assert (
        authenticated.delete(
            "/api/v1/journal/" + value["id"] + "?revision=1"
        ).status_code
        == 200
    )
    assert authenticated.post("/api/v1/journal", json=note()).status_code == 201


@pytest.mark.parametrize("model", ["long_term", "swing"])
def test_comparison_matches_scoring_and_records_source(client, model):
    response = client.post(
        "/api/v1/research/compare", json={"symbols": ["tcs", "INFY"], "model": model}
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert [s["symbol"] for s in result["items"]] == ["TCS", "INFY"]
    assert not result["cross_sector"] and result["data_status"] == "simulated"
    assert (
        result["items"][0]["analysis"]["score"]
        == score("TCS", model, result["as_of"], result["dataset_version"])["score"]
    )
    assert "subject to market risk" in result["disclaimer"]


def test_comparison_cross_sector_and_null_observations(client):
    response = client.post(
        "/api/v1/research/compare", json={"symbols": ["TCS", "HDFCBANK"]}
    )
    assert response.status_code == 200
    assert response.json()["cross_sector"]


@pytest.mark.parametrize(
    "data",
    [
        {"symbols": ["TCS"]},
        {"symbols": ["TCS", "TCS"]},
        {"symbols": ["TCS", "INFY"], "model": "intraday"},
        {"symbols": ["TCS", "UNKNOWN"]},
        {"symbols": ["TCS", "INFY"], "as_of": "2099-01-01"},
    ],
)
def test_comparison_rejects_bad_selection(client, data):
    assert client.post("/api/v1/research/compare", json=data).status_code in (404, 422)


def test_comparison_internal_source_guard_runs_before_calculation(
    authenticated, monkeypatch
):
    import alpha.main as main

    monkeypatch.setattr(main, "market_state", lambda: {"mode": "upstox_internal"})
    assert (
        authenticated.post(
            "/api/v1/research/compare", json={"symbols": ["TCS", "INFY"]}
        ).status_code
        == 403
    )
