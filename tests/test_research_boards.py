"""Private qualitative evidence workflows. Fixtures are not real company facts."""

import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from alpha.main import app
from alpha.store import Resource, db
from alpha import research_boards as boards
from alpha.research_library import digest
from alpha.portfolio_review import today_india
from cryptography.fernet import Fernet

BASE = "/api/v1/research-boards"
QUOTE = "Synthetic workflow only: switching providers requires customer migration. Competition could reduce this advantage."


def source(c, symbol="TCS"):
    r = c.post(
        "/api/v1/documents",
        json={
            "symbol": symbol,
            "title": "Synthetic board source",
            "kind": "other",
            "source_url": "https://example.com/research-board-fixture",
            "published_on": "2026-10-15",
            "excerpts": [{"page": 1, "text": QUOTE}],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def board(c, **changes):
    body = {
        "request_id": str(uuid4()),
        "title": "Workflow research grid",
        "template": "company_grid",
        "symbols": ["TCS", "INFY"],
        "questions": [
            {
                "key": "switching",
                "label": "Switching costs",
                "prompt": "What supports or challenges switching costs?",
            }
        ],
        **changes,
    }
    return c.post(BASE, json=body)


def note(c, b, doc=None, **changes):
    doc = doc or source(c)
    return c.post(
        BASE + "/" + b["id"] + "/notes",
        json={
            "request_id": str(uuid4()),
            "symbol": "TCS",
            "question_key": "switching",
            "stance": "support",
            "interpretation": "This synthetic quote suggests migration effort; duration remains untested.",
            "as_of": "2026-11-01",
            "confirmed": True,
            "document_id": doc["id"],
            "document_kind": "research_document",
            "page": 1,
            "excerpt": QUOTE,
            **changes,
        },
    )


def view(c, b):
    r = c.get(BASE + "/" + b["id"])
    assert r.status_code == 200, r.text
    return r.json()


def review(c, b, **changes):
    return c.post(
        BASE + "/" + b["id"] + "/review",
        json={
            "expected_version": view(c, b)["version"],
            "conclusion": "Workflow conclusion: more independent evidence is required before forming a view.",
            "confirmed": True,
            **changes,
        },
    )


@pytest.mark.parametrize(
    "path", ["", "/templates", "/" + str(uuid4()), "/" + str(uuid4()) + "/export"]
)
def test_board_private_reads_require_session(client, path):
    assert client.get(BASE + path).status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"symbols": ["TCS"]},
        {"symbols": ["TCS", "TCS"]},
        {"symbols": []},
        {"symbols": ["TCS", "INFY", "ITC", "RELIANCE", "HDFCBANK"]},
        {"title": "x"},
        {"template": "rating"},
        {"questions": []},
        {
            "questions": [
                {"key": "a", "label": "OK", "prompt": "A sufficiently long prompt"}
            ]
        },
        {"review_on": "2000-01-01"},
        {"review_on": "2100-01-01"},
        {"invented": True},
    ],
)
def test_board_validation(authenticated, changes):
    assert board(authenticated, **changes).status_code == 422


def test_templates_unknown_symbol_and_question_identity(authenticated):
    c = authenticated
    values = c.get(BASE + "/templates").json()["items"]
    assert [v["id"] for v in values] == ["company_grid", "moat"]
    assert len(values[1]["questions"]) == 6
    assert board(c, symbols=["TCS", "UNKNOWN"]).status_code == 404
    q = {
        "key": "switching",
        "label": "Switching",
        "prompt": "What supports the advantage?",
    }
    assert board(c, questions=[q, q]).status_code == 422
    assert board(c, template="moat", symbols=["TCS"]).status_code == 201


def test_board_idempotency_export_and_no_shared_scores(authenticated):
    c = authenticated
    before = c.get("/api/v1/instruments/TCS/brief").json()
    request_id = str(uuid4())
    b = board(c, request_id=request_id).json()
    assert board(c, request_id=request_id).json()["id"] == b["id"]
    assert board(c, request_id=request_id, title="Changed request").status_code == 409
    doc = source(c)
    request_note = str(uuid4())
    n = note(c, b, doc, request_id=request_note).json()
    assert note(c, b, doc, request_id=request_note).json()["id"] == n["id"]
    assert (
        note(c, b, doc, request_id=request_note, stance="challenge").status_code == 409
    )
    v = view(c, b)
    assert v["coverage"] == {
        "cells": 2,
        "with_current_evidence": 1,
        "missing": 1,
        "changed": 0,
    }
    assert v["cells"][0]["notes"][0]["source"]["illustrative"]
    assert not v["independently_validated"]
    assert review(c, b).status_code == 200
    exported = c.get(BASE + "/" + b["id"] + "/export").json()
    listed = c.get(BASE).json()["items"]
    assert listed[0]["title"] == b["title"] and "reviews" not in listed[0]
    h = exported.pop("export_hash")
    assert h == digest(exported)
    assert exported["board"]["latest_review_current"]
    assert "market risk" in exported["disclaimer"]
    assert "encrypted_file" not in json.dumps(exported)
    records = c.get("/api/v1/account/export").json()["records"]
    assert any(r["id"] == b["id"] for r in records)
    after = c.get("/api/v1/instruments/TCS/brief").json()
    assert before["facts"] == after["facts"] and before["score"] == after["score"]


@pytest.mark.parametrize(
    "changes",
    [
        {"symbol": "INFY"},
        {"question_key": "other"},
        {"page": 2},
        {"excerpt": "An invented quote not in the source"},
        {"as_of": "2025-01-01"},
        {"as_of": "2100-01-01"},
        {"confirmed": False},
        {"stance": "buy"},
        {"interpretation": "x"},
        {"document_kind": "arbitrary"},
    ],
)
def test_exact_source_cell_and_date_guards(authenticated, changes):
    c = authenticated
    b = board(c).json()
    assert note(c, b, **changes).status_code == 422
    assert not view(c, b)["note_history"]


def test_cross_account_reads_and_mutations_are_hidden(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    n = note(c, b, doc).json()
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        for path in ["/" + b["id"], "/" + b["id"] + "/export"]:
            assert other.get(BASE + path).status_code == 404
        assert other.get(BASE).json()["items"] == []
        assert note(other, b, doc).status_code == 404
        own = board(other).json()
        assert note(other, own, doc).status_code == 404
        assert (
            other.post(
                BASE + "/notes/" + n["id"] + "/withdraw",
                json={
                    "expected_hash": n["content_hash"],
                    "reason": "Foreign account recheck",
                },
            ).status_code
            == 404
        )
        assert other.delete(BASE + "/notes/" + n["id"]).status_code == 404
        assert other.delete(BASE + "/" + b["id"]).status_code == 404


def test_correct_withdraw_delete_and_stale_conclusion(authenticated):
    c = authenticated
    b = board(c, review_on=today_india()).json()
    doc = source(c)
    n = note(c, b, doc).json()
    assert review(c, b).status_code == 200
    version = view(c, b)["version"]
    corrected = note(
        c,
        b,
        doc,
        supersedes_id=n["id"],
        stance="challenge",
        interpretation="Counter-evidence suggests competitive pressure could erode this claimed advantage.",
    ).json()
    v = view(c, b)
    assert [n["status"] for n in v["note_history"]].count("superseded") == 1
    assert v["needs_review"] and not v["latest_review_current"]
    assert (
        c.post(
            BASE + "/" + b["id"] + "/review",
            json={
                "expected_version": version,
                "conclusion": "Stale view must not overwrite the current conclusion.",
                "confirmed": True,
            },
        ).status_code
        == 409
    )
    assert note(c, b, doc, supersedes_id=n["id"]).status_code == 409
    assert (
        c.post(
            BASE + "/notes/" + corrected["id"] + "/withdraw",
            json={"expected_hash": "0" * 64, "reason": "Recheck stale revision"},
        ).status_code
        == 409
    )
    r = c.post(
        BASE + "/notes/" + corrected["id"] + "/withdraw",
        json={
            "expected_hash": corrected["content_hash"],
            "reason": "Insufficient context in this source.",
        },
    )
    assert r.status_code == 200
    assert not view(c, b)["cells"][0]["notes"]
    assert review(c, b).status_code == 200
    assert c.delete(BASE + "/notes/" + corrected["id"]).status_code == 200
    assert view(c, b)["needs_review"]
    assert any(
        v["id"] == b["id"] for v in c.get("/api/v1/briefing").json()["board_reviews"]
    )
    assert c.delete(BASE + "/" + b["id"]).status_code == 200
    assert c.get(BASE + "/" + b["id"]).status_code == 404
    with db() as s:
        assert s.get(Resource, n["id"]) is None


def test_reference_deletion_removes_quotes_but_preserves_stale_conclusion(
    authenticated,
):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    n = note(c, b, doc).json()
    review(c, b)
    assert c.delete("/api/v1/documents/" + doc["id"]).status_code == 200
    v = view(c, b)
    assert v["note_history"] == [] and len(v["reviews"]) == 1 and v["needs_review"]
    assert v["coverage"]["missing"] == 2
    assert QUOTE not in json.dumps(v)
    with db() as s:
        assert s.get(Resource, n["id"]) is None


def test_linked_observation_withdrawal_invalidates_evidence(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    obs = c.post(
        "/api/v1/financial-evidence/observations",
        json={
            "symbol": "TCS",
            "metric": "revenue",
            "value": "100",
            "scale": "millions",
            "currency": "INR",
            "scope": "consolidated",
            "frequency": "quarterly",
            "period_start": "2026-07-01",
            "period_end": "2026-09-30",
            "document_id": doc["id"],
            "document_kind": "research_document",
            "page": 1,
            "excerpt": QUOTE,
        },
    ).json()
    assert note(c, b, doc, observation_id=obs["id"]).status_code == 422
    obs = c.post(
        "/api/v1/financial-evidence/observations/" + obs["id"] + "/review",
        json={
            "expected_hash": obs["content_hash"],
            "decision": "reviewed",
            "confirmed": True,
            "note": "Workflow review only; not independently validated.",
        },
    ).json()
    assert note(c, b, doc, observation_id=obs["id"]).status_code == 201
    review(c, b)
    c.post(
        "/api/v1/financial-evidence/observations/" + obs["id"] + "/review",
        json={
            "expected_hash": obs["content_hash"],
            "decision": "withdrawn",
            "confirmed": True,
            "note": "Withdrawal invalidates the linked personal interpretation.",
        },
    )
    v = view(c, b)
    assert v["coverage"]["changed"] == 1 and v["needs_review"]
    assert not v["cells"][0]["notes"][0]["evidence_current"]


def test_active_cell_limit_and_correction_capacity(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    notes = [note(c, b, doc).json() for _ in range(4)]
    assert note(c, b, doc).status_code == 429
    assert note(c, b, doc, supersedes_id=notes[0]["id"]).status_code == 201
    assert len(view(c, b)["cells"][0]["notes"]) == 4


def test_simultaneous_corrections_have_one_winner(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    n = note(c, b, doc).json()
    cookie = c.cookies.get("alpha_session")

    def correct(_):
        with TestClient(app) as request:
            request.cookies.set("alpha_session", cookie)
            return note(request, b, doc, supersedes_id=n["id"]).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(correct, range(2))) == [201, 409]
    assert len(view(c, b)["cells"][0]["notes"]) == 1


def test_board_integrity_guard_and_account_delete(authenticated):
    c = authenticated
    b = board(c).json()
    n = note(c, b).json()
    with db() as s:
        row = s.get(Resource, n["id"])
        value = json.loads(row.payload)
        value["interpretation"] = "Tampered personal interpretation."
        row.payload = json.dumps(value)
    assert c.get(BASE + "/" + b["id"]).status_code == 409
    assert c.get(BASE + "/" + b["id"] + "/export").status_code == 409
    assert c.delete("/api/v1/account").status_code == 200
    with db() as s:
        assert s.get(Resource, n["id"]) is None and s.get(Resource, b["id"]) is None


def test_board_and_review_capacity_and_date_guards(authenticated):
    c = authenticated
    b = board(c).json()
    assert review(c, b, confirmed=False).status_code == 422
    assert review(c, b, next_review_on=today_india()).status_code == 422
    tomorrow = (date.fromisoformat(today_india()) + timedelta(days=1)).isoformat()
    assert review(c, b, next_review_on=tomorrow).status_code == 200
    assert not view(c, b)["needs_review"]
    for _ in range(19):
        assert review(c, b).status_code == 200
    assert review(c, b).status_code == 429
    for _ in range(19):
        assert board(c).status_code == 201
    assert board(c).status_code == 429


def test_pdf_quotes_and_deletion_cascade(authenticated, monkeypatch):
    monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    c = authenticated
    raw = (Path(__file__).parent / "fixtures/pilot-source.pdf").read_bytes()
    r = c.post(
        "/api/v1/pdf-documents/upload",
        params={
            "symbol": "TCS",
            "title": "Synthetic PDF board fixture",
            "published_on": "2026-10-15",
            "period_end": "2026-09-30",
        },
        content=raw,
        headers={"Content-Type": "application/pdf"},
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    b = board(c).json()
    quote = doc["pages"][0]["text"][:500]
    assert (
        note(c, b, doc, document_kind="pdf_document", excerpt=quote).status_code == 201
    )
    review(c, b)
    export = c.get(BASE + "/" + b["id"] + "/export").json()
    assert export["board"]["cells"][0]["notes"][0]["source"]["reader_path"].startswith(
        "/pdf-reader"
    )
    assert "ciphertext" not in json.dumps(
        export
    ) and "encrypted_file" not in json.dumps(export)
    assert c.delete("/api/v1/pdf-documents/" + doc["id"]).status_code == 200
    value = view(c, b)
    assert not value["note_history"] and value["needs_review"]


def test_failed_correction_is_atomic_and_due_reviews_are_bounded(authenticated):
    c = authenticated
    b = board(c, review_on=today_india()).json()
    doc = source(c)
    original = note(c, b, doc).json()
    assert (
        note(
            c,
            b,
            doc,
            supersedes_id=original["id"],
            observation_id="missing-observation",
        ).status_code
        == 404
    )
    value = view(c, b)
    assert (
        len(value["note_history"]) == 1
        and value["cells"][0]["notes"][0]["id"] == original["id"]
    )
    assert any(
        v["id"] == b["id"] and v["reason"] == "Scheduled review is due"
        for v in c.get("/api/v1/briefing").json()["board_reviews"]
    )
