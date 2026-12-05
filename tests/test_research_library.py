import json
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from alpha.main import app
from alpha.store import Resource, db
from alpha import research_library as library


def source(**changes):
    return {
        "symbol": "TCS",
        "title": "Workflow reference, not a real filing",
        "kind": "annual_report",
        "source_url": "https://example.com/test-report.pdf",
        "published_on": "2026-05-10",
        "period_end": "2026-03-31",
        "excerpts": [
            {
                "page": 12,
                "text": "Operating margin is discussed in this user-authored workflow fixture.",
            }
        ],
        **changes,
    }


def create(client, **changes):
    r = client.post("/api/v1/documents", json=source(**changes))
    assert r.status_code == 201, r.text
    return r.json()


def answer(client, **changes):
    version = client.get("/api/v1/stock-chat/parameters").json()["dataset_version"]
    r = client.post(
        "/api/v1/stock-chat/messages",
        json={
            "conversation_id": str(uuid4()),
            "symbol": "TCS",
            "question": "Why a buy case?",
            "dataset_version": version,
            **changes,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def compare(client, a, b):
    return client.post(
        "/api/v1/research-changes/compare",
        json={"before_id": a["id"], "after_id": b["id"]},
    )


def test_private_routes(client):
    for route in [
        "/documents?symbol=TCS",
        "/documents/search?symbol=TCS&q=margin",
        "/research-changes/answers?symbol=TCS",
    ]:
        assert client.get("/api/v1" + route).status_code == 401
    assert client.post("/api/v1/documents", json=source()).status_code == 401
    assert (
        client.post(
            "/api/v1/research-changes/compare", json={"before_id": "x", "after_id": "y"}
        ).status_code
        == 401
    )


def test_source_provenance_search_export_and_delete(authenticated):
    value = create(authenticated)
    assert value["verification_status"] == "investor_added_unverified"
    assert value["user_authored"] and len(value["content_hash"]) == 64
    docs = authenticated.get("/api/v1/documents?symbol=TCS").json()
    assert docs["items"] == [value]
    assert authenticated.get("/api/v1/documents?symbol=INFY").json()["items"] == []
    matches = authenticated.get(
        "/api/v1/documents/search?symbol=TCS&q=OPERATING%20margin"
    ).json()
    assert matches["total_matches"] == 1
    assert matches["items"][0]["text"] == value["excerpts"][0]["text"]
    assert matches["items"][0]["page"] == 12
    assert matches["items"][0]["content_hash"] == value["content_hash"]
    assert (
        authenticated.get("/api/v1/documents/search?symbol=TCS&q=doesnotexist").json()[
            "items"
        ]
        == []
    )
    exported = authenticated.get("/api/v1/account/export").json()["records"]
    assert any(
        row["id"] == value["id"] and row["kind"] == library.KIND for row in exported
    )
    assert authenticated.delete("/api/v1/documents/" + value["id"]).status_code == 200
    assert authenticated.get("/api/v1/documents?symbol=TCS").json()["items"] == []


def test_private_sources_and_receipts_cannot_cross_accounts(authenticated):
    value = create(authenticated)
    a, b = answer(authenticated), answer(authenticated, bullish_above=75)
    with TestClient(app) as other:
        assert other.post("/api/v1/auth/demo").status_code == 200
        assert other.get("/api/v1/documents?symbol=TCS").json()["items"] == []
        assert (
            other.get("/api/v1/documents/search?symbol=TCS&q=margin").json()["items"]
            == []
        )
        assert other.delete("/api/v1/documents/" + value["id"]).status_code == 404
        assert (
            other.get("/api/v1/research-changes/answers?symbol=TCS").json()["items"]
            == []
        )
        assert compare(other, a, b).status_code == 404


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://example.com/a",
        "https://user:password@example.com/a",
        "https://127.0.0.1/a",
        "https://10.0.0.1/a",
        "https://localhost/a",
        "https://test.internal/a",
        "https://example.com:123/a",
        "https://example.com\\@localhost/a",
        "https://%zz.example.com/a",
        "https://127.1/a",
        "https://2130706433/a",
    ],
)
def test_unsafe_links_rejected(url):
    with pytest.raises(ValidationError):
        library.DocumentBody.model_validate(source(source_url=url))


@pytest.mark.parametrize(
    "changes",
    [
        {"period_end": "2026-06-01"},
        {"excerpts": [{"page": 0, "text": "no page"}]},
        {"excerpts": [{"page": 1, "text": "x" * 2001}]},
        {"excerpts": [{"page": 1, "text": "x" * 2000}] * 11},
    ],
)
def test_document_bounds(changes):
    with pytest.raises(ValidationError):
        library.DocumentBody.model_validate(source(**changes))


def test_limit_serializes_concurrent_document_creates(authenticated, monkeypatch):
    monkeypatch.setattr(library, "LIMIT", 1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: authenticated.post("/api/v1/documents", json=source()),
                range(2),
            )
        )
    assert sorted(row.status_code for row in results) == [201, 429]


def test_document_integrity_failure_and_unknown_company(authenticated):
    assert (
        authenticated.post(
            "/api/v1/documents", json=source(symbol="UNKNOWN")
        ).status_code
        == 404
    )
    value = create(authenticated)
    with db() as s:
        row = s.get(Resource, value["id"])
        body = json.loads(row.payload)
        body["title"] = "Tampered title"
        row.payload = json.dumps(body)
    assert authenticated.get("/api/v1/documents?symbol=TCS").status_code == 409


def test_saved_comparison_separates_parameters_and_observations(authenticated):
    a = answer(authenticated)
    b = answer(authenticated, bullish_above=80, bearish_below=25, as_of="2026-11-09")
    # A backwards valuation cutoff is not an earlier-to-later comparison.
    assert compare(authenticated, a, b).status_code == 422
    c = answer(authenticated, bullish_above=80, bearish_below=25)
    r = compare(authenticated, a, c)
    assert r.status_code == 200, r.text
    value = r.json()
    assert value["before"]["evidence_hash"] == a["evidence_hash"]
    assert value["changed_observations"] == 0
    assert {row["parameter"] for row in value["parameter_changes"]} == {
        "bullish_above",
        "bearish_below",
    }
    assert all(row["delta"] == 0 for row in value["observations"] if row["comparable"])
    assert "subject to market risk" in value["disclaimer"]
    listed = authenticated.get("/api/v1/research-changes/answers?symbol=TCS").json()[
        "items"
    ]
    assert {row["id"] for row in listed} == {a["id"], b["id"], c["id"]}
    assert all("evidence" not in row for row in listed)


def test_numeric_period_unit_formula_and_missing_differences(authenticated):
    a = answer(authenticated)
    b = deepcopy(a)
    b["id"] += "b"
    first = b["evidence"][0]
    first.update(value=12.5, validity_status="valid", period_end="2026-09-30")
    a["evidence"][0].update(value=10, validity_status="valid", period_end="2026-03-31")
    result = library.compare_receipts(a, b)["observations"][0]
    assert result["delta"] == 2.5 and result["period_changed"] and result["changed"]
    first["unit"] = "different unit"
    assert library.compare_receipts(a, b)["observations"][0]["delta"] is None
    first["unit"] = a["evidence"][0]["unit"]
    first["formula"] = "different formula"
    assert not library.compare_receipts(a, b)["observations"][0]["comparable"]
    first["formula"] = a["evidence"][0]["formula"]
    first["value"] = None
    assert library.compare_receipts(a, b)["observations"][0]["delta"] is None
    b["evidence"].pop(0)
    assert library.compare_receipts(a, b)["observations"][0]["after"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"symbol": "INFY"},
        {"policy_version": "another-policy"},
        {"illustrative": False},
        {"data_status": "internal"},
        {"status": "unsupported_question"},
    ],
)
def test_incompatible_saved_answers_rejected(authenticated, change):
    a = answer(authenticated)
    b = deepcopy(a)
    b["id"] += "b"
    b.update(change)
    with pytest.raises(HTTPException) as error:
        library.compare_receipts(a, b)
    assert error.value.status_code == 422


def test_horizon_duplicate_and_receipt_tampering(authenticated):
    a = answer(authenticated)
    b = answer(authenticated, horizon="swing")
    assert compare(authenticated, a, b).status_code == 422
    assert compare(authenticated, a, a).status_code == 422
    with db() as s:
        row = s.get(Resource, a["id"])
        value = json.loads(row.payload)
        value["view"] = "bullish"
        value["question"] = "Tampered"
        row.payload = json.dumps(value)
    assert compare(authenticated, a, b).status_code == 409


def test_source_creation_never_fetches_remote_content(authenticated, monkeypatch):
    import httpx

    monkeypatch.setattr(
        httpx.HTTPTransport,
        "handle_request",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("No remote fetching")),
    )
    assert create(authenticated)["excerpts"][0]["page"] == 12
