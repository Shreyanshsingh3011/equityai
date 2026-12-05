"""Operating KPI provenance, review, comparison and isolation contracts."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from alpha.main import app
from alpha.research_library import digest

BASE = "/api/v1/operating-metrics"
DEFINITION = "Consolidated IFRS; reported operating profit divided by revenue; no changed exclusions."
QUOTE = "Synthetic workflow only: operating margin 25.1%, headcount 1000 people, attrition 12.5%, NIM 3.2%; check the stated basis."


def source(c, symbol="TCS", url="https://example.com/operating-fixture"):
    r = c.post(
        "/api/v1/documents",
        json={
            "symbol": symbol,
            "title": "Synthetic operating source",
            "kind": "other",
            "source_url": url,
            "published_on": "2026-10-15",
            "excerpts": [{"page": 1, "text": QUOTE}],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def candidate(c, doc=None, **changes):
    doc = doc or source(c)
    body = {
        "request_id": str(uuid4()),
        "symbol": doc["symbol"],
        "metric": "operating_margin",
        "value": "25.1",
        "basis": "reported",
        "definition_note": DEFINITION,
        "scope": "consolidated",
        "frequency": "quarterly",
        "period_start": "2026-07-01",
        "period_end": "2026-09-30",
        "document_id": doc["id"],
        "document_kind": "research_document",
        "page": 1,
        "excerpt": QUOTE,
        **changes,
    }
    return c.post(BASE + "/observations", json=body)


def review(c, item, decision="reviewed"):
    return c.post(
        BASE + "/observations/" + item["id"] + "/review",
        json={
            "expected_hash": item["content_hash"],
            "decision": decision,
            "confirmed": True,
            "note": "Synthetic workflow source review only, not independent financial validation.",
        },
    )


def reviewed(c, doc=None, **changes):
    r = candidate(c, doc, **changes)
    assert r.status_code == 201, r.text
    r = review(c, r.json())
    assert r.status_code == 200, r.text
    return r.json()


def workspace(c, **changes):
    selection = {
        "symbol": "TCS",
        "scope": "consolidated",
        "frequency": "quarterly",
        "source_family": "illustrative",
        **changes,
    }
    r = c.get(BASE + "/workspace", params=selection)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("path", ["/catalog", "/workspace?symbol=TCS"])
def test_private_operating_reads(client, path):
    assert client.get(BASE + path).status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"value": "NaN"},
        {"value": "Infinity"},
        {"value": "100.1"},
        {"value": "-100.1"},
        {"value": "1.1234567"},
        {"basis": "unknown"},
        {"definition_note": "short"},
        {"period_start": "2026-09-01"},
        {"period_end": "2100-01-01"},
        {"metric": "arbitrary"},
        {"document_kind": "other"},
        {"page": 2},
        {"excerpt": "Invented source words not present in the document"},
    ],
)
def test_candidate_contract_and_exact_source(authenticated, changes):
    assert candidate(authenticated, **changes).status_code == 422


def test_catalog_sector_and_metric_guards(authenticated):
    c = authenticated
    catalog = c.get(BASE + "/catalog").json()
    assert len(catalog["metrics"]) == 8 and len(catalog["companies"]) == 6
    doc = source(c, "HDFCBANK")
    assert candidate(c, doc).status_code == 422
    assert (
        candidate(c, metric="headcount", basis="employees", value="1000.5").status_code
        == 422
    )
    assert c.get(BASE + "/workspace?symbol=LT").status_code == 422
    assert c.get(BASE + "/workspace?symbol=UNKNOWN").status_code == 404
    r = candidate(c, doc, metric="nim", basis="average_total_assets", value="3.2")
    assert r.status_code == 201
    assert review(c, r.json()).status_code == 200


def test_candidates_excluded_exact_decimal_deltas_and_next_period(authenticated):
    c = authenticated
    doc = source(c)
    before = c.get("/api/v1/instruments/TCS/brief").json()
    old = reviewed(
        c, doc, value="24.9", period_start="2026-04-01", period_end="2026-06-30"
    )
    new = candidate(c, doc).json()
    w = workspace(c)
    card = next(v for v in w["rows"] if v["metric"] == "operating_margin")
    assert card["current"]["id"] == old["id"] and card["previous"] is None
    new = review(c, new).json()
    w = workspace(c)
    card = next(v for v in w["rows"] if v["metric"] == "operating_margin")
    assert card["current"]["id"] == new["id"] and card["previous"]["id"] == old["id"]
    assert card["delta"] == "0.2" and card["delta_unit"] == "percentage points"
    assert (
        card["current"]["source"]["excerpt"] == QUOTE
        and card["current"]["source"]["illustrative"]
    )
    after = c.get("/api/v1/instruments/TCS/brief").json()
    assert before["facts"] == after["facts"] and before["score"] == after["score"]


@pytest.mark.parametrize(
    "changes",
    [
        {
            "definition_note": "Different IFRS exclusions and treatment of exceptional items."
        },
        {"period_start": "2026-01-01", "period_end": "2026-03-31"},
        {"basis": "adjusted"},
        {"scope": "standalone"},
    ],
)
def test_noncomparable_periods_never_bridged(authenticated, changes):
    c = authenticated
    doc = source(c)
    reviewed(
        c,
        doc,
        **{
            "value": "24.9",
            "period_start": "2026-04-01",
            "period_end": "2026-06-30",
            **changes,
        }
    )
    reviewed(c, doc)
    card = next(
        v
        for v in workspace(c)["rows"]
        if v["metric"] == "operating_margin" and v["basis"] == "reported"
    )
    assert (
        card["previous"] is None and card["delta"] is None and card["comparison_reason"]
    )


def test_nim_denominators_and_collections_remain_separate(authenticated):
    c = authenticated
    doc = source(c, "HDFCBANK")
    reviewed(c, doc, metric="nim", basis="average_total_assets", value="3.2")
    reviewed(
        c,
        doc,
        metric="nim",
        basis="average_earning_assets",
        value="3.5",
        period_start="2026-04-01",
        period_end="2026-06-30",
    )
    rows = [r for r in workspace(c, symbol="HDFCBANK")["rows"] if r["metric"] == "nim"]
    assert len(rows) == 2 and all(r["previous"] is None for r in rows)
    real = source(c, url="https://www.tcs.com/investor-relations/workflow-fixture-only")
    reviewed(c, real, value="24.9", period_start="2026-04-01", period_end="2026-06-30")
    reviewed(c, source(c))
    assert (
        next(r for r in workspace(c)["rows"] if r["metric"] == "operating_margin")[
            "delta"
        ]
        is None
    )
    assert (
        workspace(c, source_family="account_supplied")["items"][0]["source"][
            "illustrative"
        ]
        is False
    )


def test_headcount_zero_and_negative_delta_are_not_growth_rates(authenticated):
    c = authenticated
    doc = source(c)
    reviewed(
        c,
        doc,
        metric="headcount",
        basis="employees",
        value="1000",
        period_start="2026-04-01",
        period_end="2026-06-30",
    )
    reviewed(c, doc, metric="headcount", basis="employees", value="0")
    row = next(r for r in workspace(c)["rows"] if r["metric"] == "headcount")
    assert row["delta"] == "-1000" and row["delta_unit"] == "people"


def test_review_correction_conflicts_withdrawal_and_no_revival(authenticated):
    c = authenticated
    doc = source(c)
    a = reviewed(c, doc)
    duplicate = candidate(c, doc).json()
    assert review(c, duplicate).status_code == 409
    second = candidate(c, doc, value="26", supersedes_id=a["id"]).json()
    third = candidate(c, doc, value="27", supersedes_id=a["id"]).json()
    second = review(c, second).json()
    assert review(c, third).status_code == 409
    assert review(c, a, "withdrawn").status_code == 409
    assert review(c, second, "withdrawn").status_code == 200
    assert all(r["current"] is None for r in workspace(c)["rows"])
    c.delete(BASE + "/observations/" + second["id"])
    assert all(r["current"] is None for r in workspace(c)["rows"])
    assert (
        c.post(
            BASE + "/observations/" + duplicate["id"] + "/review",
            json={
                "expected_hash": duplicate["content_hash"],
                "decision": "reviewed",
                "confirmed": False,
                "note": "Missing confirmation must fail.",
            },
        ).status_code
        == 422
    )


def test_idempotent_creation_export_conflict_and_private_isolation(authenticated):
    c = authenticated
    doc = source(c)
    request = str(uuid4())
    a = candidate(c, doc, request_id=request).json()
    assert candidate(c, doc, request_id=request).json()["id"] == a["id"]
    assert candidate(c, doc, request_id=request, value="26").status_code == 409
    review(c, a)
    w = workspace(c)
    body = {
        "symbol": "TCS",
        "scope": "consolidated",
        "frequency": "quarterly",
        "source_family": "illustrative",
        "expected_version": w["version"],
    }
    result = c.post(BASE + "/export", json=body)
    assert result.status_code == 200, result.text
    receipt = result.json()
    assert receipt["content_hash"] == digest(
        {k: v for k, v in receipt.items() if k != "content_hash"}
    )
    assert any(
        r["id"] == a["id"] for r in c.get("/api/v1/account/export").json()["records"]
    )
    candidate(c, doc, metric="headcount", basis="employees", value="1000")
    assert c.post(BASE + "/export", json=body).status_code == 409
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert workspace(other)["items"] == []
        assert candidate(other, doc).status_code == 404
        assert review(other, a).status_code == 404
        assert other.delete(BASE + "/observations/" + a["id"]).status_code == 404
    c.delete("/api/v1/documents/" + doc["id"])
    assert workspace(c)["items"] == []


def test_parallel_reviews_have_one_winner(authenticated):
    c = authenticated
    doc = source(c)
    a = candidate(c, doc).json()
    b = candidate(c, doc, value="26").json()
    cookie = c.cookies.get("alpha_session")

    def accept(value):
        with TestClient(app) as client:
            client.cookies.set("alpha_session", cookie)
            return review(client, value).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(accept, [a, b])) == [200, 409]


def test_pdf_citations_and_delete_are_private(authenticated, monkeypatch):
    monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    c = authenticated
    raw = (Path(__file__).parent / "fixtures/pilot-source.pdf").read_bytes()
    r = c.post(
        "/api/v1/pdf-documents/upload",
        params={
            "symbol": "TCS",
            "title": "Synthetic operating PDF",
            "published_on": "2026-10-15",
            "period_end": "2026-09-30",
        },
        content=raw,
        headers={"Content-Type": "application/pdf"},
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    doc["symbol"] = "TCS"
    value = reviewed(
        c, doc, document_kind="pdf_document", excerpt=doc["pages"][0]["text"][:500]
    )
    assert workspace(c, source_family="account_supplied")["items"][0]["source"][
        "reader_path"
    ].startswith("/pdf-reader")
    c.delete("/api/v1/pdf-documents/" + doc["id"])
    assert workspace(c, source_family="account_supplied")["items"] == []


def test_annual_comparisons_do_not_mix_quarters(authenticated):
    c = authenticated
    doc = source(c)
    reviewed(
        c,
        doc,
        frequency="annual",
        period_start="2024-04-01",
        period_end="2025-03-31",
        value="24.9",
    )
    reviewed(
        c, doc, frequency="annual", period_start="2025-04-01", period_end="2026-03-31"
    )
    reviewed(c, doc)
    w = workspace(c, frequency="annual")
    row = next(r for r in w["rows"] if r["metric"] == "operating_margin")
    assert row["delta"] == "0.2" and len(w["items"]) == 2


def test_capacity_idempotent_retry_and_account_deletion(authenticated, monkeypatch):
    from alpha import operating_metrics
    from alpha.store import Resource, db

    monkeypatch.setattr(operating_metrics, "LIMIT", 1)
    c = authenticated
    doc = source(c)
    request = str(uuid4())
    value = candidate(c, doc, request_id=request).json()
    assert candidate(c, doc).status_code == 429
    assert candidate(c, doc, request_id=request).json()["id"] == value["id"]
    assert c.delete("/api/v1/account").status_code == 200
    with db() as s:
        assert s.get(Resource, value["id"]) is None
