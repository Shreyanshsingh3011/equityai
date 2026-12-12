import importlib.util, io, json, math, subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pypdf import PdfWriter
import pytest
from sqlalchemy import select, create_engine, func
from alpha.main import app
from alpha.store import Resource, db, engine, Base, AuthState, User, Job
from alpha import pdf_documents as pdf, research_pilot as pilot
from alpha.security import decrypt
from alpha.scoring import universe

RAW = (Path(__file__).parent / "fixtures/pilot-source.pdf").read_bytes()


@pytest.fixture(autouse=True)
def encryption_key(monkeypatch):
    monkeypatch.setenv("APP_ENCRYPTION_KEY", Fernet.generate_key().decode())


def upload(client, raw=RAW, **changes):
    values = {
        "symbol": "TCS",
        "title": "Workflow PDF, not a real filing",
        "published_on": "2026-05-10",
        "period_end": "2026-03-31",
        **changes,
    }
    return client.post(
        "/api/v1/pdf-documents/upload",
        params=values,
        content=raw,
        headers={"Content-Type": "application/pdf"},
    )


def saved_pdf(client):
    r = upload(client)
    assert r.status_code == 201, r.text
    return r.json()


def chat(client, question="Why a buy case?", **changes):
    version = client.get("/api/v1/stock-chat/parameters").json()["dataset_version"]
    r = client.post(
        "/api/v1/stock-chat/messages",
        json={
            "conversation_id": str(uuid4()),
            "symbol": "TCS",
            "question": question,
            "dataset_version": version,
            **changes,
        },
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_pdf_auth_and_private_pilot_routes(client):
    for path in ["/pdf-documents?symbol=TCS", "/briefing", "/admin/pilot-operations"]:
        assert client.get("/api/v1" + path).status_code == 401
    assert upload(client).status_code == 401
    assert (
        client.post(
            "/api/v1/pilot-feedback",
            json={"task": "general", "completed": False, "rating": 3},
        ).status_code
        == 401
    )


def test_real_pdf_extraction_quotes_tables_cipher_and_export(authenticated):
    value = saved_pdf(authenticated)
    id = value["id"]
    assert value["page_count"] == 2 and value["text_pages"] == 2
    assert "1,200" in value["pages"][0]["text"]
    assert any("Revenue" in row["text"] for row in value["pages"][0]["table_rows"])
    assert authenticated.get("/api/v1/pdf-documents/" + id + "/file").content == RAW
    answer = authenticated.post(
        "/api/v1/pdf-documents/" + id + "/ask",
        json={"question": "What about customer concentration?"},
    ).json()
    assert answer["status"] == "passages_found" and answer["citations"][0]["page"] == 2
    assert answer["citations"][0]["text"] in value["pages"][1]["text"]
    assert (
        authenticated.post(
            "/api/v1/pdf-documents/" + id + "/ask", json={"question": "nonexistentterm"}
        ).json()["status"]
        == "insufficient_evidence"
    )
    with db() as s:
        blob = json.loads(s.get(Resource, id + ":file").payload)["encrypted_file"]
        assert "%PDF-" not in blob
        import base64

        assert base64.b64decode(decrypt(blob)) == RAW
    exported = authenticated.get("/api/v1/account/export").json()["records"]
    file = next(row for row in exported if row["id"] == id + ":file")
    assert "encrypted_file" not in file["data"] and file["data"][
        "original_file_download"
    ].endswith("/file")


def test_pdf_isolation_and_delete_cascades_figure(authenticated):
    value = saved_pdf(authenticated)
    id = value["id"]
    excerpt = value["pages"][0]["table_rows"][0]["text"]
    body = {
        "page": 1,
        "excerpt": excerpt,
        "label": "Revenue",
        "value": 1200,
        "unit": "INR millions",
        "period_end": "2026-03-31",
        "confirmed": True,
    }
    r = authenticated.post("/api/v1/pdf-documents/" + id + "/figures", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["feeds_calculations"] is False
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert other.get("/api/v1/pdf-documents?symbol=TCS").json()["items"] == []
        for suffix in ["", "/file", "/figures"]:
            assert other.get("/api/v1/pdf-documents/" + id + suffix).status_code == 404
        assert (
            other.post(
                "/api/v1/pdf-documents/" + id + "/ask", json={"question": "revenue"}
            ).status_code
            == 404
        )
        assert other.delete("/api/v1/pdf-documents/" + id).status_code == 404
    assert authenticated.delete("/api/v1/pdf-documents/" + id).status_code == 200
    with db() as s:
        assert not s.scalars(select(Resource).where(Resource.id.like(id + "%"))).all()


def test_scanned_encrypted_corrupt_and_large_pdfs(authenticated):
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=400)
    stream = io.BytesIO()
    writer.write(stream)
    value = upload(authenticated, stream.getvalue()).json()
    assert value["text_pages"] == 0 and not value["pages"][0]["text_available"]
    writer.encrypt("secret")
    stream = io.BytesIO()
    writer.write(stream)
    assert upload(authenticated, stream.getvalue()).status_code == 422
    assert upload(authenticated, b"%PDF-corrupt").status_code == 422
    assert upload(authenticated, b"not-pdf").status_code == 422
    assert upload(authenticated, b"%PDF-" + b"x" * pdf.MAX_BYTES).status_code == 413
    assert (
        authenticated.post(
            "/api/v1/pdf-documents/upload",
            params={"symbol": "TCS", "title": "test", "published_on": "2026-01-01"},
            content=RAW,
            headers={"Content-Type": "text/plain"},
        ).status_code
        == 415
    )


def test_figure_requires_exact_page_confirmation_and_bounds(authenticated):
    value = saved_pdf(authenticated)
    id = value["id"]
    body = {
        "page": 1,
        "excerpt": "This text was invented",
        "label": "Revenue",
        "value": 1200,
        "unit": "INR millions",
        "period_end": "2026-03-31",
        "confirmed": True,
    }
    assert (
        authenticated.post(
            "/api/v1/pdf-documents/" + id + "/figures", json=body
        ).status_code
        == 422
    )
    body.update(excerpt=value["pages"][0]["table_rows"][0]["text"], confirmed=False)
    assert (
        authenticated.post(
            "/api/v1/pdf-documents/" + id + "/figures", json=body
        ).status_code
        == 422
    )


def test_pdf_quota_serializes_and_releases_on_delete(authenticated, monkeypatch):
    monkeypatch.setattr(pdf, "ACCOUNT_BYTES", len(RAW))
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: upload(authenticated), range(2)))
    assert sorted(r.status_code for r in responses) == [201, 429]
    id = next(r.json()["id"] for r in responses if r.status_code == 201)
    assert authenticated.delete("/api/v1/pdf-documents/" + id).status_code == 200
    assert upload(authenticated).status_code == 201


def test_pdf_tampering_timeout_and_page_limit(authenticated, monkeypatch):
    value = saved_pdf(authenticated)
    with db() as s:
        row = s.get(Resource, value["id"])
        payload = json.loads(row.payload)
        payload["pages"][0]["text"] = "tampered"
        row.payload = json.dumps(payload)
    assert authenticated.get("/api/v1/pdf-documents/" + value["id"]).status_code == 409
    writer = PdfWriter()
    for _ in range(151):
        writer.add_blank_page(width=100, height=100)
    stream = io.BytesIO()
    writer.write(stream)
    assert upload(authenticated, stream.getvalue()).status_code == 422

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("pdf-worker", 18)

    monkeypatch.setattr(pdf.subprocess, "run", timeout)
    assert upload(authenticated).status_code == 422


def test_stock_brief_cites_actual_facts_and_counter_case(client):
    r = client.get("/api/v1/instruments/TCS/brief")
    assert r.status_code == 200, r.text
    value = r.json()
    stock = universe(value["as_of"], value["dataset_version"])["TCS"]
    assert value["illustrative"] and value["strengths"] and value["concerns"]
    for fact in value["facts"]:
        assert fact["value"] == stock["metrics"][fact["id"]]["value"]
        assert fact["source_refs"] and fact["formula"]
    assert "subject to market risk" in value["disclaimer"]
    assert client.get("/api/v1/instruments/UNKNOWN/brief").status_code == 404


@pytest.mark.parametrize("move", [-100, -2, 0, 25, 100])
def test_margin_scenarios_match_analytic_fixed_revenue(client, move):
    version = client.get("/api/v1/health").json()["dataset"]
    r = client.post(
        "/api/v1/instruments/TCS/margin-scenario",
        json={"dataset_version": version, "margin_change_pp": move},
    )
    assert r.status_code == 200, r.text
    v = r.json()
    assert math.isclose(
        v["hypothetical_net_income"],
        v["reported_net_income"] + v["revenue"] * move / 100,
        rel_tol=1e-12,
        abs_tol=1e-9,
    )
    assert v["unit"] == "INR millions" and v["source_refs"]
    assert (
        client.post(
            "/api/v1/instruments/TCS/margin-scenario",
            json={"dataset_version": "old", "margin_change_pp": move},
        ).status_code
        == 409
    )


def test_quarters_are_not_invented_and_simple_chat_defines_terms(authenticated):
    v = authenticated.get("/api/v1/instruments/TCS/quarter-comparison").json()
    assert v["status"] == "insufficient_evidence" and v["items"] == []
    answer = chat(authenticated, "Compare with the previous quarter")
    assert answer["status"] == "insufficient_evidence" and any(
        "not comparable quarterly" in line for line in answer["answer"]
    )
    simple = chat(authenticated, "Explain simply")
    assert any("In plain language" in line for line in simple["answer"])


def test_briefing_due_research_changes_rules_and_account_isolation(authenticated):
    chat(authenticated)
    chat(authenticated, bullish_above=80)
    authenticated.post(
        "/api/v1/journal",
        json={
            "symbol": "TCS",
            "title": "Review pricing power",
            "review_on": "2000-01-01",
        },
    )
    r = authenticated.post(
        "/api/v1/briefing/thesis-rules",
        json={
            "symbol": "TCS",
            "label": "Check borrowing",
            "criterion": {"metric_id": "04-01", "operator": "lte", "threshold": 0},
        },
    )
    assert r.status_code == 201
    b = authenticated.get("/api/v1/briefing").json()
    assert (
        b["due_notes"]
        and b["research_changes"]
        and b["thesis_checks"][0]["status"] == "review_condition_breached"
    )
    assert not b["email_enabled"] and not b["email_eligible"]
    assert (
        authenticated.put(
            "/api/v1/briefing/preferences", json={"daily_email_enabled": True}
        ).status_code
        == 422
    )
    assert (
        authenticated.put(
            "/api/v1/briefing/preferences", json={"daily_email_enabled": False}
        ).status_code
        == 200
    )
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        value = other.get("/api/v1/briefing").json()
        assert (
            not value["due_notes"]
            and not value["research_changes"]
            and not value["thesis_checks"]
        )
        assert (
            other.delete("/api/v1/briefing/thesis-rules/" + r.json()["id"]).status_code
            == 404
        )
    assert (
        authenticated.delete(
            "/api/v1/briefing/thesis-rules/" + r.json()["id"]
        ).status_code
        == 200
    )


def test_feedback_and_owner_only_operations(authenticated):
    r = authenticated.post(
        "/api/v1/pilot-feedback",
        json={
            "task": "find_evidence",
            "completed": True,
            "rating": 4,
            "comment": "The reporting period was easy to inspect.",
        },
    )
    assert r.status_code == 201
    assert authenticated.get("/api/v1/admin/pilot-operations").status_code == 403
    user = authenticated.get("/api/v1/auth/me").json()
    with db() as s:
        s.get(User, user["id"]).role = "admin"
    v = authenticated.get("/api/v1/admin/pilot-operations").json()
    assert (
        v["database"] == "reachable"
        and not v["commercial_ready"]
        and v["feedback_count"] >= 1
    )


def test_no_smtp_means_no_daily_mail(monkeypatch):
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert pilot.daily_emails() == {"status": "unconfigured", "sent": 0}


def test_thesis_write_with_database_request_limits(authenticated, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "database")
    monkeypatch.setenv("RATE_LIMIT_SECRET", "free-pilot-request-counter-test-secret")
    r = authenticated.post(
        "/api/v1/briefing/thesis-rules",
        json={
            "symbol": "TCS",
            "label": "Check borrowing levels",
            "criterion": {"metric_id": "04-01", "operator": "lte", "threshold": 0},
        },
    )
    assert r.status_code == 201, r.text
    assert (
        authenticated.get("/api/v1/briefing").json()["thesis_checks"][0]["status"]
        == "review_condition_breached"
    )


def test_pdf_original_page_preview_matches_image_dimensions(authenticated):
    import struct

    value = saved_pdf(authenticated)
    r = authenticated.get("/api/v1/pdf-documents/" + value["id"] + "/pages/1/preview")
    assert r.status_code == 200, r.text
    assert r.content.startswith(b"\x89PNG\r\n\x1a\n")
    width, height = struct.unpack(">II", r.content[16:24])
    assert 600 <= width <= 1000 and height > width
    assert (
        authenticated.get(
            "/api/v1/pdf-documents/" + value["id"] + "/pages/999/preview"
        ).status_code
        == 422
    )


def test_parser_daily_budget_and_expiring_slots(authenticated, monkeypatch):
    user = authenticated.get("/api/v1/auth/me").json()
    with db() as s:
        owner = s.get(User, user["id"])
    a = pdf.claim_parser(owner)
    b = pdf.claim_parser(owner)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        pdf.claim_parser(owner)
    assert error.value.status_code == 429
    pdf.release_parser(*a)
    pdf.release_parser(*b)
    monkeypatch.setattr(pdf, "ACCOUNT_DAILY_ATTEMPTS", 2)
    with pytest.raises(HTTPException):
        pdf.claim_parser(owner)


def test_source_restrictions_and_stale_brief_fail_closed(
    client, authenticated, monkeypatch
):
    current = dict(pilot.market.state())
    current["mode"] = "upstox_internal"
    monkeypatch.setattr(pilot.market, "state", lambda: current)
    assert client.get("/api/v1/instruments/TCS/brief").status_code in [401, 403]
    assert (
        authenticated.get("/api/v1/instruments/TCS/quarter-comparison").status_code
        == 403
    )


def test_quarter_comparison_requires_explicit_frequency(monkeypatch):
    from types import SimpleNamespace

    rows = [
        {"period_end": "2026-03-31", "revenue": 100, "net_income": 10, "cfo": 12},
        {"period_end": "2026-06-30", "revenue": 120, "net_income": 15, "cfo": 18},
    ]
    monkeypatch.setattr(pilot, "dataset", lambda *a, **kw: SimpleNamespace(financials=rows))
    assert pilot.quarter_comparison("TCS", "test")["status"] == "insufficient_evidence"
    for row in rows:
        row["period_type"] = "quarterly"
    result = pilot.quarter_comparison("TCS", "test")
    assert result["status"] == "available" and result["items"][0]["delta"] == 20


def test_opted_in_verified_mail_is_sent_once_without_external_service(
    authenticated, monkeypatch
):
    monkeypatch.setenv("SMTP_HOST", "localhost")
    monkeypatch.setenv("MAIL_FROM", "test@example.com")
    user = authenticated.get("/api/v1/auth/me").json()
    with db() as s:
        s.get(User, user["id"]).demo = 0
        state = s.get(AuthState, user["id"])
        if state:
            state.email_verified = 1
        else:
            s.add(AuthState(user_id=user["id"], email_verified=1))
    assert (
        authenticated.put(
            "/api/v1/briefing/preferences", json={"daily_email_enabled": True}
        ).status_code
        == 200
    )
    sent = []

    class LocalSMTP:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def starttls(self, **kw):
            pass

        def login(self, *a):
            pass

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(pilot.smtplib, "SMTP", LocalSMTP)
    assert pilot.daily_emails()["sent"] == 1
    assert pilot.daily_emails()["sent"] == 0
    assert len(sent) == 1 and "/briefing" in sent[0].get_content()
    assert (
        authenticated.put(
            "/api/v1/briefing/preferences", json={"daily_email_enabled": False}
        ).status_code
        == 200
    )


def test_backup_encryption_restore_and_session_revocation(
    authenticated, tmp_path, monkeypatch
):
    script = Path(__file__).resolve().parents[1] / "scripts/backup_restore.py"
    spec = importlib.util.spec_from_file_location("pilot_backup", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    key = Fernet.generate_key()
    with engine.connect() as connection:
        raw = module.create_backup(connection, key)
    assert authenticated.get("/api/v1/auth/me").json()["email"].encode() not in raw
    result = module.restore_backup(raw, key, tmp_path / "restored.db")
    assert (
        result["status"] == "verified_local_restore"
        and result["tables"]["sessions"] == result["tables"]["auth_actions"] == 0
    )
    assert (
        result["tables"]["resources"] > 0
        and result["sessions_and_account_actions_revoked"]
    )
    with pytest.raises(ValueError):
        module.restore_backup(raw, key, tmp_path / "restored.db")
    with pytest.raises(Exception):
        module.restore_backup(raw, Fernet.generate_key(), tmp_path / "wrong-key.db")
