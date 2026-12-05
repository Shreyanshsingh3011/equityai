import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from alpha.main import app
from alpha import financial_evidence as fin
from alpha.research_library import digest
from alpha.store import Resource, db

PREFIX = "/api/v1/financial-evidence"


def document(client, symbol="TCS", **changes):
    body = {
        "symbol": symbol,
        "title": "Workflow-only fixture, not a real filing",
        "kind": "quarterly_results",
        "source_url": "https://www.tcs.com/investor-relations/test-fixture-only",
        "published_on": "2026-10-15",
        "period_end": "2026-09-30",
        "excerpts": [
            {
                "page": 1,
                "text": "Workflow fixture: Revenue 1,200 INR millions. Profit 140. Cash flow 60.",
            }
        ],
        **changes,
    }
    response = client.post("/api/v1/documents", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def candidate(client, doc=None, **changes):
    doc = doc or document(client)
    body = {
        "symbol": doc["symbol"],
        "metric": "revenue",
        "value": "1200",
        "scale": "millions",
        "currency": "INR",
        "scope": "consolidated",
        "frequency": "quarterly",
        "period_start": "2026-07-01",
        "period_end": "2026-09-30",
        "document_id": doc["id"],
        "document_kind": "research_document",
        "page": 1,
        "excerpt": doc["excerpts"][0]["text"],
        **changes,
    }
    return client.post(PREFIX + "/observations", json=body)


def reviewed(client, value, decision="reviewed", **changes):
    return client.post(
        PREFIX + "/observations/" + value["id"] + "/review",
        json={
            "expected_hash": value["content_hash"],
            "decision": decision,
            "confirmed": True,
            "note": "Workflow-only test review of units and source.",
            **changes,
        },
    )


def workspace(client, **changes):
    response = client.get(PREFIX + "/workspace", params={"symbol": "TCS", **changes})
    assert response.status_code == 200, response.text
    return response.json()


def example(client):
    r = client.post(PREFIX + "/worked-example")
    assert r.status_code == 201, r.text
    return workspace(client, source_family="illustrative")


def test_authentication(client):
    for path in ["/catalog", "/observations?symbol=TCS", "/workspace?symbol=TCS"]:
        assert client.get(PREFIX + path).status_code == 401
    assert client.post(PREFIX + "/worked-example").status_code == 401


def test_candidate_requires_separate_personal_review(authenticated):
    c = authenticated
    r = candidate(c, value="1.234567", scale="crores")
    assert r.status_code == 201, r.text
    value = r.json()
    assert value["normalized_value"] == "12345670.000000"
    assert value["status"] == "candidate"
    assert workspace(c)["status"] == "insufficient_evidence"
    accepted = reviewed(c, value)
    assert accepted.status_code == 200, accepted.text
    rows = workspace(c)["rows"]
    assert rows[0]["current"] == 12345670
    assert rows[0]["observations"]["current"]["independently_validated"] is False
    assert rows[0]["observations"]["current"]["shared_market_calculations"] is False
    assert reviewed(c, value).status_code == 409
    assert reviewed(c, accepted.json(), confirmed=False).status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"value": "NaN"},
        {"value": "Infinity"},
        {"value": "1e30"},
        {"value": "1.1234567"},
        {"metric": "unknown"},
        {"scale": "billions"},
        {"scope": "mixed"},
        {"currency": "EUR"},
        {"period_start": "2026-01-01"},
        {"frequency": "annual"},
        {"value": "-1"},
        {"period_start": "2030-07-01", "period_end": "2030-09-30"},
        {"page": 2},
        {"excerpt": "Unmatched quote"},
    ],
)
def test_rejects_ambiguous_or_invalid_candidates(authenticated, changes):
    assert candidate(authenticated, **changes).status_code == 422


def test_source_company_and_publication_guards(authenticated):
    doc = document(authenticated, symbol="INFY")
    assert candidate(authenticated, doc, symbol="TCS").status_code == 422
    doc = document(authenticated, published_on="2026-06-30", period_end="2026-06-30")
    assert candidate(authenticated, doc).status_code == 422
    assert candidate(authenticated, symbol="UNKNOWN").status_code == 404


def test_ownership_and_account_export(authenticated):
    c = authenticated
    doc = document(c)
    v = candidate(c, doc).json()
    exported = c.get("/api/v1/account/export").json()
    assert any(row["id"] == v["id"] for row in exported["records"])
    with TestClient(app) as other:
        assert other.post("/api/v1/auth/demo").status_code == 200
        assert candidate(other, doc).status_code == 404
        assert reviewed(other, v).status_code == 404
        assert other.delete(PREFIX + "/observations/" + v["id"]).status_code == 404
        assert other.get(PREFIX + "/observations?symbol=TCS").json()["items"] == []


def test_conflicts_corrections_and_no_automatic_revival(authenticated):
    c = authenticated
    doc = document(c)
    a = reviewed(c, candidate(c, doc).json()).json()
    duplicate = candidate(c, doc, value="1100").json()
    assert reviewed(c, duplicate).status_code == 409
    correction = candidate(c, doc, value="1250", supersedes_id=a["id"]).json()
    second = candidate(c, doc, value="1300", supersedes_id=a["id"]).json()
    corrected = reviewed(c, correction)
    assert corrected.status_code == 200, corrected.text
    assert workspace(c)["rows"][0]["current"] == 1250000000
    assert reviewed(c, second).status_code == 409
    values = c.get(PREFIX + "/observations?symbol=TCS").json()["items"]
    old = next(v for v in values if v["id"] == a["id"])
    assert old["status"] == "superseded" and old["value"] == a["value"]
    assert old["review_history"][-1]["replacement_id"] == correction["id"]
    withdrawn = reviewed(c, corrected.json(), decision="withdrawn")
    assert withdrawn.status_code == 200
    assert workspace(c)["status"] == "insufficient_evidence"
    assert reviewed(c, withdrawn.json()).status_code == 409
    assert c.delete(PREFIX + "/observations/" + correction["id"]).status_code == 200
    assert workspace(c)["status"] == "insufficient_evidence"


def test_correction_identity_and_review_rejection(authenticated):
    c = authenticated
    doc = document(c)
    a = reviewed(c, candidate(c, doc).json()).json()
    assert candidate(c, doc, currency="USD", supersedes_id=a["id"]).status_code == 422
    b = candidate(c, doc, metric="net_income", value="-140").json()
    rejected = reviewed(c, b, decision="rejected")
    assert rejected.status_code == 200
    assert reviewed(c, rejected.json()).status_code == 409


def test_exact_analytic_comparisons_and_quality_cues(authenticated):
    w = example(authenticated)
    rows = {r["metric"]: r for r in w["rows"]}
    assert rows["revenue"]["current"] == 1200000000
    assert rows["revenue"]["previous"] == 1100000000
    assert rows["revenue"]["year_ago"] == 1000000000
    assert rows["revenue"]["sequential"]["percent"] == pytest.approx(100 / 11)
    assert rows["revenue"]["yearly"]["percent"] == 20
    assert w["period"] == ["2026-07-01", "2026-09-30"]
    cues = {c["id"]: c for c in w["quality_checks"]}
    assert (
        cues["cash_conversion"]["status"] == "review"
        and "0.43" in cues["cash_conversion"]["detail"]
    )
    assert (
        cues["receivables_growth"]["status"] == "review"
        and "50.00" in cues["receivables_growth"]["detail"]
    )
    assert cues["margin"]["status"] == "review" and "-5.00" in cues["margin"]["detail"]
    assert all(c["sources"] for c in cues.values())
    assert workspace(authenticated)["status"] == "insufficient_evidence"
    assert (
        workspace(authenticated, source_family="illustrative", scope="standalone")[
            "status"
        ]
        == "insufficient_evidence"
    )
    assert (
        workspace(authenticated, source_family="illustrative", currency="USD")["status"]
        == "insufficient_evidence"
    )
    annual = workspace(authenticated, source_family="illustrative", frequency="annual")
    assert annual["rows"][0]["current"] == 4400000000
    assert annual["rows"][0]["previous"] == 4000000000


def test_worked_example_is_private_idempotent_and_not_independent(authenticated):
    c = authenticated
    before = c.get("/api/v1/instruments/TCS/brief").json()
    example(c)
    assert c.post(PREFIX + "/worked-example").json()["already_created"]
    items = c.get(PREFIX + "/observations?symbol=TCS").json()["items"]
    assert len(items) == 30 and all(v["source"]["illustrative"] for v in items)
    assert all(v["independently_validated"] is False for v in items)
    after = c.get("/api/v1/instruments/TCS/brief").json()
    assert before["facts"] == after["facts"] and before["score"] == after["score"]


def test_cashflow_period_separation_and_nonpositive_baselines(authenticated):
    c = authenticated
    doc = document(c)
    for metric, value in [("net_income", "140"), ("revenue", "1200")]:
        assert (
            reviewed(
                c, candidate(c, doc, metric=metric, value=value).json()
            ).status_code
            == 200
        )
    assert (
        reviewed(
            c,
            candidate(
                c,
                doc,
                metric="cfo",
                value="600",
                frequency="annual",
                period_start="2025-04-01",
                period_end="2026-03-31",
            ).json(),
        ).status_code
        == 200
    )
    w = workspace(c)
    assert w["quality_checks"][0]["status"] == "unavailable"
    assert fin.change(fin.Decimal(-5), fin.Decimal(10))["percent"] is None
    assert fin.change(fin.Decimal(0), fin.Decimal(10))["absolute"] == 10


def test_source_deletion_cascades_private_observations(authenticated):
    c = authenticated
    doc = document(c)
    value = candidate(c, doc).json()
    assert reviewed(c, value).status_code == 200
    assert c.delete("/api/v1/documents/" + doc["id"]).status_code == 200
    assert c.get(PREFIX + "/observations?symbol=TCS").json()["items"] == []
    assert workspace(c)["status"] == "insufficient_evidence"


def test_integrity_and_source_change_fail_closed(authenticated):
    c = authenticated
    doc = document(c)
    value = candidate(c, doc).json()
    with db() as s:
        row = s.get(Resource, doc["id"])
        payload = json.loads(row.payload)
        payload["excerpts"][0]["text"] = "Modified source text"
        payload.pop("content_hash")
        payload["content_hash"] = digest(payload)
        row.payload = json.dumps(payload)
    assert c.get(PREFIX + "/observations?symbol=TCS").status_code == 409
    assert reviewed(c, value).status_code == 422


def test_observation_integrity_guard(authenticated):
    c = authenticated
    value = candidate(c).json()
    with db() as s:
        row = s.get(Resource, value["id"])
        payload = json.loads(row.payload)
        payload["value"] = "9999"
        row.payload = json.dumps(payload)
    assert c.get(PREFIX + "/observations?symbol=TCS").status_code == 409


def test_concurrent_approvals_have_one_winner(authenticated):
    c = authenticated
    doc = document(c)
    values = [candidate(c, doc, value=str(n)).json() for n in (1200, 1300)]
    cookies = dict(c.cookies)

    def run(value):
        with TestClient(app) as other:
            other.cookies.update(cookies)
            return reviewed(other, value).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(run, values)) == [200, 409]


def test_period_matching_does_not_skip_missing_quarter(authenticated):
    c = authenticated
    doc = document(c)
    for start, end, value in [
        ("2026-07-01", "2026-09-30", "1200"),
        ("2026-01-01", "2026-03-31", "1000"),
    ]:
        assert (
            reviewed(
                c,
                candidate(
                    c, doc, value=value, period_start=start, period_end=end
                ).json(),
            ).status_code
            == 200
        )
    assert workspace(c)["previous_period"] is None


def test_financial_sector_quality_checks_are_not_applied(authenticated):
    symbol = next(
        r[0]
        for r in fin.CATALOG
        if "financial" in r[2].casefold() or "bank" in r[2].casefold()
    )
    w = fin.financial_workspace([], symbol, "consolidated", "INR", "quarterly")
    assert all(c["status"] == "not_applicable" for c in w["quality_checks"])


def test_capacity_rejects_before_processing_source(authenticated):
    c = authenticated
    user = c.get("/api/v1/auth/me").json()
    with db() as s:
        for _ in range(fin.LIMIT):
            s.add(
                Resource(
                    id=str(uuid4()), user_id=user["id"], kind=fin.KIND, payload="{}"
                )
            )
    assert candidate(c).status_code == 429


def test_private_statement_answers_are_cited_and_version_checked(authenticated):
    c = authenticated
    w = example(c)
    body = {
        "symbol": "TCS",
        "source_family": "illustrative",
        "source_version": w["source_version"],
        "question": "Is profit backed by cash?",
    }
    response = c.post(PREFIX + "/explain", json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "answered" and "0.43" in result["answer"][0]
    assert len(result["sources"]) == 2 and all(
        s["illustrative"] for s in result["sources"]
    )
    assert result["evidence_hash"] == digest(
        {k: v for k, v in result.items() if k != "evidence_hash"}
    )
    revenue = c.post(
        PREFIX + "/explain", json={**body, "question": "What changed in revenue?"}
    ).json()
    assert "1,200.000000" in revenue["answer"][0] and "20.00%" in revenue["answer"][1]
    assert len(revenue["sources"]) == 3
    assert (
        c.post(
            PREFIX + "/explain", json={**body, "question": "Why buy this stock?"}
        ).json()["status"]
        == "unsupported"
    )
    assert (
        c.post(
            PREFIX + "/explain", json={**body, "question": "Tell me tomorrow's news"}
        ).json()["status"]
        == "unsupported"
    )
    assert c.post(
        PREFIX + "/explain", json={**body, "question": "What needs review?"}
    ).json()["sources"]
    assert (
        c.post(
            PREFIX + "/explain", json={**body, "source_version": "0" * 64}
        ).status_code
        == 409
    )
    empty = workspace(c)
    assert (
        c.post(
            PREFIX + "/explain",
            json={
                **body,
                "source_family": "account_supplied",
                "source_version": empty["source_version"],
            },
        ).json()["status"]
        == "insufficient_evidence"
    )


def test_pdf_observations_delete_with_original(authenticated, monkeypatch):
    from cryptography.fernet import Fernet
    from pathlib import Path

    monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    c = authenticated
    raw = (Path(__file__).parent / "fixtures/pilot-source.pdf").read_bytes()
    uploaded = c.post(
        "/api/v1/pdf-documents/upload",
        params={
            "symbol": "TCS",
            "title": "Workflow-only PDF",
            "published_on": "2026-10-15",
            "period_end": "2026-09-30",
        },
        content=raw,
        headers={"Content-Type": "application/pdf"},
    )
    assert uploaded.status_code == 201, uploaded.text
    pdf = uploaded.json()
    doc = {
        "id": pdf["id"],
        "symbol": "TCS",
        "excerpts": [{"page": 1, "text": pdf["pages"][0]["text"][:500]}],
    }
    result = candidate(c, doc, document_kind="pdf_document")
    assert result.status_code == 201, result.text
    assert reviewed(c, result.json()).status_code == 200
    assert c.delete("/api/v1/pdf-documents/" + pdf["id"]).status_code == 200
    assert c.get(PREFIX + "/observations?symbol=TCS").json()["items"] == []
