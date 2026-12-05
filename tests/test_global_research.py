import json
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from alpha.main import app
from alpha.store import Resource, db
from alpha import commitments as cm, valuation_lab as vl
from alpha.research_library import digest


def source(
    c,
    title="Original statement fixture",
    published="2026-04-15",
    quote="Workflow fixture: we intend to grow revenue next quarter.",
    symbol="TCS",
):
    r = c.post(
        "/api/v1/documents",
        json={
            "symbol": symbol,
            "title": title,
            "kind": "other",
            "source_url": "https://www.tcs.com/investor-relations/workflow-only-fixture",
            "published_on": published,
            "excerpts": [{"page": 1, "text": quote}],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def statement(c, doc=None, **changes):
    doc = doc or source(c)
    body = {
        "request_id": str(uuid4()),
        "symbol": "TCS",
        "label": "Workflow guidance",
        "speaker": "Fixture management",
        "category": "guidance",
        "statement_on": "2026-04-10",
        "due_on": "2026-10-31",
        "document_id": doc["id"],
        "document_kind": "research_document",
        "page": 1,
        "excerpt": doc["excerpts"][0]["text"],
        "target": None,
        **changes,
    }
    return c.post("/api/v1/commitments", json=body)


def items(c):
    r = c.get("/api/v1/commitments?symbol=TCS")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def view(c, id):
    return next(v for v in items(c) if v["id"] == id)


def target(**changes):
    return {
        "metric": "revenue",
        "operator": "gte",
        "value": "110",
        "scale": "crores",
        "currency": "INR",
        "scope": "consolidated",
        "frequency": "quarterly",
        "period_start": "2026-07-01",
        "period_end": "2026-09-30",
        **changes,
    }


def actual(c, doc=None, **changes):
    doc = doc or source(
        c,
        "Reported outcome fixture",
        "2026-10-15",
        "Workflow fixture: revenue was 1200 INR millions, consolidated.",
    )
    body = {
        "symbol": "TCS",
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
    r = c.post("/api/v1/financial-evidence/observations", json=body)
    assert r.status_code == 201, r.text
    v = r.json()
    r = c.post(
        "/api/v1/financial-evidence/observations/" + v["id"] + "/review",
        json={
            "expected_hash": v["content_hash"],
            "decision": "reviewed",
            "confirmed": True,
            "note": "Workflow fixture review of period, value, unit and source.",
        },
    )
    assert r.status_code == 200, r.text
    return r.json(), doc


def assess(c, v, doc, **changes):
    body = {
        "request_id": str(uuid4()),
        "expected_version": v["version"],
        "document_id": doc["id"],
        "document_kind": "research_document",
        "page": 1,
        "excerpt": doc["excerpts"][0]["text"],
        "decision": "not_assessable",
        "note": "Personal workflow assessment with exact subsequent evidence.",
        "confirmed": True,
        "actual_observation_id": None,
        **changes,
    }
    return c.post("/api/v1/commitments/" + v["id"] + "/assess", json=body)


def model(**changes):
    return {
        "symbol": "TCS",
        "title": "Illustrative equity model",
        "valuation_on": "2026-11-01",
        "currency": "INR",
        "annual_fcfe_millions": "100",
        "diluted_shares_millions": "20",
        "growth_pct": "0",
        "cost_of_equity_pct": "10",
        "terminal_growth_pct": "0",
        "years": 5,
        "reference_price": "50",
        "basis_note": "Invented equity cash-flow exercise, not company financial data.",
        "acknowledged": True,
        **changes,
    }


def test_new_routes_are_private(client):
    for route in ["/commitments?symbol=TCS", "/valuation-lab/models?symbol=TCS"]:
        assert client.get("/api/v1" + route).status_code == 401
    assert (
        client.post("/api/v1/valuation-lab/calculate", json=model()).status_code == 401
    )


def test_statement_quotes_idempotency_and_private_briefing(authenticated):
    c = authenticated
    doc = source(c)
    request_id = str(uuid4())
    r = statement(c, doc, request_id=request_id)
    assert r.status_code == 201, r.text
    assert statement(c, doc, request_id=request_id).json()["id"] == r.json()["id"]
    assert (
        statement(c, doc, request_id=request_id, label="Changed label").status_code
        == 409
    )
    v = view(c, r.json()["id"])
    assert v["source"]["excerpt"] == doc["excerpts"][0]["text"] and v["needs_review"]
    assert any(
        x["id"] == v["id"]
        for x in c.get("/api/v1/briefing").json()["commitment_reviews"]
    )
    assert statement(c, doc, excerpt="Unmatched quotation").status_code == 422
    assert statement(c, doc, statement_on="2026-04-20").status_code == 422
    assert statement(c, doc, due_on="2025-01-01").status_code == 422


def test_numeric_target_compares_period_scope_and_units(authenticated):
    c = authenticated
    root = statement(c, target=target())
    assert root.status_code == 201, root.text
    id = root.json()["id"]
    assert view(c, id)["actual"] is None
    a, doc = actual(c)
    v = view(c, id)
    assert v["target_condition"] is True and v["actual"]["id"] == a["id"]
    assert (
        assess(c, v, doc, decision="met", actual_observation_id=a["id"]).status_code
        == 201
    )
    v = view(c, id)
    assert v["current_decision"] == "met" and v["assessments"][0]["evidence_current"]
    assert (
        assess(c, v, doc, decision="not_met", actual_observation_id=a["id"]).status_code
        == 422
    )
    assert assess(c, v, doc, decision="met").status_code == 422
    assert v["independently_validated"] is False


def test_numeric_scope_mismatch_cannot_be_declared_met(authenticated):
    c = authenticated
    root = statement(c, target=target()).json()
    a, doc = actual(c, scope="standalone")
    v = view(c, root["id"])
    assert v["actual"] is None and v["target_condition"] is None
    assert (
        assess(c, v, doc, decision="met", actual_observation_id=a["id"]).status_code
        == 422
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"period_start": "2026-01-01"},
        {"period_end": "2026-03-31", "period_start": "2026-01-01"},
        {"value": "NaN"},
        {"metric": "unknown"},
        {"value": "-1"},
    ],
)
def test_invalid_or_retrospective_targets_are_rejected(authenticated, changes):
    assert statement(authenticated, target=target(**changes)).status_code == 422


def test_outcome_dates_quotes_and_confirmation(authenticated):
    c = authenticated
    root = statement(c).json()
    v = view(c, root["id"])
    early = source(c, published="2026-04-01")
    assert assess(c, v, early).status_code == 422
    original = {"id": root["document_id"], "excerpts": [{"text": root["excerpt"]}]}
    assert assess(c, v, original).status_code == 422
    late_guidance = source(c, "Retrospective guidance fixture", "2026-10-15")
    assert statement(c, late_guidance, target=target()).status_code == 422
    later = source(
        c, "Outcome fixture", "2026-10-15", "Workflow fixture: plans were revised."
    )
    assert assess(c, v, later, confirmed=False).status_code == 422
    assert assess(c, v, later, excerpt="Missing quote").status_code == 422
    assert assess(c, v, later, expected_version="0" * 64).status_code == 409
    assert assess(c, v, later, decision="changed").status_code == 201
    assert len(view(c, root["id"])["assessments"]) == 1


def test_outcome_idempotency_and_archive_preserve_history(authenticated):
    c = authenticated
    root = statement(c).json()
    v = view(c, root["id"])
    doc = source(c, "Outcome fixture", "2026-10-15")
    request_id = str(uuid4())
    first = assess(c, v, doc, decision="changed", request_id=request_id)
    assert first.status_code == 201
    assert (
        assess(c, v, doc, decision="changed", request_id=request_id).json()["id"]
        == first.json()["id"]
    )
    assert assess(c, v, doc, decision="met", request_id=request_id).status_code == 409
    current = view(c, root["id"])
    r = c.post(
        "/api/v1/commitments/" + root["id"] + "/archive",
        json={
            "expected_version": current["version"],
            "reason": "This personal workflow review is complete.",
        },
    )
    assert r.status_code == 200
    archived = view(c, root["id"])
    assert archived["status"] == "archived" and len(archived["assessments"]) == 1
    assert assess(c, archived, doc).status_code == 409
    assert not any(
        v["id"] == root["id"]
        for v in c.get("/api/v1/briefing").json()["commitment_reviews"]
    )


def test_changed_financial_evidence_invalidates_prior_assessment(authenticated):
    c = authenticated
    root = statement(c, target=target()).json()
    a, doc = actual(c)
    v = view(c, root["id"])
    assert (
        assess(c, v, doc, decision="met", actual_observation_id=a["id"]).status_code
        == 201
    )
    assert (
        c.post(
            "/api/v1/financial-evidence/observations/" + a["id"] + "/review",
            json={
                "expected_hash": a["content_hash"],
                "decision": "withdrawn",
                "confirmed": True,
                "note": "Outcome source requires another review.",
            },
        ).status_code
        == 200
    )
    changed = view(c, root["id"])
    assert changed["needs_review"] and changed["current_decision"] == "needs_review"
    assert (
        changed["assessments"][0]["decision"] == "met"
        and not changed["assessments"][0]["evidence_current"]
    )


def test_source_deletion_removes_dependent_outcome_reviews(authenticated):
    c = authenticated
    original = source(c)
    root = statement(c, original, target=target()).json()
    a, outcome = actual(c)
    assert (
        assess(
            c,
            view(c, root["id"]),
            outcome,
            decision="met",
            actual_observation_id=a["id"],
        ).status_code
        == 201
    )
    assert c.delete("/api/v1/documents/" + outcome["id"]).status_code == 200
    v = view(c, root["id"])
    assert v["assessments"] == [] and v["actual"] is None
    outcome = source(c, "Subsequent source", "2026-10-15")
    assert assess(c, v, outcome, decision="changed").status_code == 201
    assert c.delete("/api/v1/documents/" + original["id"]).status_code == 200
    assert items(c) == []
    with db() as s:
        assert not s.scalar(
            select(Resource).where(
                Resource.kind == cm.ASSESSMENT, Resource.id.like(outcome["id"] + ":%")
            )
        )


def test_commitment_ownership_integrity_and_export(authenticated):
    c = authenticated
    doc = source(c)
    root = statement(c, doc).json()
    v = view(c, root["id"])
    outcome = source(c, "Outcome", "2026-10-15")
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert statement(other, doc).status_code == 404
        assert assess(other, v, outcome).status_code == 404
        assert other.delete("/api/v1/commitments/" + root["id"]).status_code == 404
        assert items(other) == []
    assert any(
        r["id"] == root["id"] for r in c.get("/api/v1/account/export").json()["records"]
    )
    with db() as s:
        row = s.get(Resource, root["id"])
        p = json.loads(row.payload)
        p["speaker"] = "Tampered"
        row.payload = json.dumps(p)
    assert c.get("/api/v1/commitments?symbol=TCS").status_code == 409


def test_constant_cashflow_analytic_value_and_reverse():
    result = vl.calculate(vl.Assumptions(**model()))
    assert float(result["base"]["value_per_share"]) == pytest.approx(50, abs=1e-12)
    assert float(result["base"]["equity_value_millions"]) == pytest.approx(1000)
    assert float(result["reverse_dcf"]["implied_growth_pct"]) == pytest.approx(
        0, abs=1e-20
    )
    assert float(result["reverse_dcf"]["absolute_price_residual"]) < 1e-20
    assert len(result["base"]["schedule"]) == 5 and len(result["sensitivity"]) == 3
    assert result["evidence_hash"] == digest(
        {k: v for k, v in result.items() if k != "evidence_hash"}
    )


def test_stable_growth_is_invariant_to_forecast_horizon():
    values = [
        vl.calculate(
            vl.Assumptions(**model(growth_pct="2", terminal_growth_pct="2", years=y))
        )
        for y in (5, 10)
    ]
    assert all(
        float(v["base"]["value_per_share"]) == pytest.approx(63.75) for v in values
    )


def test_valuation_monotonicity_share_units_and_growth_solution():
    base = vl.calculate(vl.Assumptions(**model(growth_pct="8", reference_price=None)))
    higher_discount = vl.calculate(
        vl.Assumptions(**model(growth_pct="8", cost_of_equity_pct="12"))
    )
    assert Decimal(higher_discount["base"]["value_per_share"]) < Decimal(
        base["base"]["value_per_share"]
    )
    doubled = vl.calculate(
        vl.Assumptions(**model(growth_pct="8", diluted_shares_millions="40"))
    )
    assert float(doubled["base"]["value_per_share"]) * 2 == pytest.approx(
        float(base["base"]["value_per_share"])
    )
    price = str(Decimal(base["base"]["value_per_share"]).quantize(Decimal(".000001")))
    solved = vl.calculate(
        vl.Assumptions(**model(growth_pct="0", reference_price=price))
    )
    assert float(solved["reverse_dcf"]["implied_growth_pct"]) == pytest.approx(
        8, abs=1e-5
    )
    assert float(solved["reverse_dcf"]["absolute_price_residual"]) < 1e-15


@pytest.mark.parametrize(
    "changes",
    [
        {"annual_fcfe_millions": "0"},
        {"annual_fcfe_millions": "-1"},
        {"annual_fcfe_millions": "NaN"},
        {"diluted_shares_millions": "0"},
        {"cost_of_equity_pct": "0"},
        {"cost_of_equity_pct": "5", "terminal_growth_pct": "5"},
        {"terminal_growth_pct": "9"},
        {"growth_pct": "101"},
        {"years": 7},
        {"reference_price": "-1"},
        {"acknowledged": False},
        {"valuation_on": "2030-01-01"},
    ],
)
def test_valuation_rejects_invalid_or_unacknowledged_inputs(authenticated, changes):
    assert (
        authenticated.post(
            "/api/v1/valuation-lab/calculate", json=model(**changes)
        ).status_code
        == 422
    )


def test_reverse_range_and_sensitivity_guards():
    result = vl.calculate(
        vl.Assumptions(
            **model(
                reference_price="0.000001",
                cost_of_equity_pct="1",
                terminal_growth_pct="0",
            )
        )
    )
    assert result["reverse_dcf"]["status"] == "outside_model_range"
    assert all(c["value_per_share"] is None for c in result["sensitivity"][0]["cells"])


def test_saved_model_privacy_idempotency_integrity_and_no_shared_change(authenticated):
    c = authenticated
    before = c.get("/api/v1/instruments/TCS/brief").json()
    body = {**model(), "request_id": str(uuid4())}
    r = c.post("/api/v1/valuation-lab/models", json=body)
    assert r.status_code == 201, r.text
    assert (
        c.post("/api/v1/valuation-lab/models", json=body).json()["id"] == r.json()["id"]
    )
    assert (
        c.post(
            "/api/v1/valuation-lab/models", json={**body, "growth_pct": "4"}
        ).status_code
        == 409
    )
    values = c.get("/api/v1/valuation-lab/models?symbol=TCS").json()["items"]
    assert len(values) == 1 and not values[0]["independently_validated"]
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert (
            other.get("/api/v1/valuation-lab/models?symbol=TCS").json()["items"] == []
        )
        assert (
            other.delete("/api/v1/valuation-lab/models/" + r.json()["id"]).status_code
            == 404
        )
    after = c.get("/api/v1/instruments/TCS/brief").json()
    assert before["facts"] == after["facts"] and before["score"] == after["score"]
    assert c.delete("/api/v1/valuation-lab/models/" + r.json()["id"]).status_code == 200
    assert c.get("/api/v1/valuation-lab/models?symbol=TCS").json()["items"] == []


def test_bounded_model_inventory_and_concurrent_idempotency(authenticated):
    c = authenticated
    body = {**model(), "request_id": str(uuid4())}
    cookies = dict(c.cookies)

    def save(_):
        with TestClient(app) as other:
            other.cookies.update(cookies)
            return other.post("/api/v1/valuation-lab/models", json=body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(save, range(2)))
    assert (
        all(r.status_code == 201 for r in responses)
        and responses[0].json()["id"] == responses[1].json()["id"]
    )
    for _ in range(19):
        assert (
            c.post(
                "/api/v1/valuation-lab/models",
                json={**model(), "request_id": str(uuid4())},
            ).status_code
            == 201
        )
    assert (
        c.post(
            "/api/v1/valuation-lab/models", json={**model(), "request_id": str(uuid4())}
        ).status_code
        == 429
    )


def test_statement_inventory_cap(authenticated):
    c = authenticated
    doc = source(c)
    user = c.get("/api/v1/auth/me").json()
    with db() as s:
        for _ in range(100):
            s.add(
                Resource(
                    id=str(uuid4()), user_id=user["id"], kind=cm.KIND, payload="{}"
                )
            )
    assert statement(c, doc).status_code == 429


def test_outcome_budget_and_digest_guard(authenticated):
    c = authenticated
    root = statement(c).json()
    doc = source(c, "Later source", "2026-10-15")
    for _ in range(20):
        assert (
            assess(c, view(c, root["id"]), doc, decision="changed").status_code == 201
        )
    assert assess(c, view(c, root["id"]), doc, decision="changed").status_code == 429
    event = view(c, root["id"])["assessments"][0]
    with db() as s:
        row = s.get(Resource, event["id"])
        payload = json.loads(row.payload)
        payload["decision"] = "met"
        row.payload = json.dumps(payload)
    assert c.get("/api/v1/commitments?symbol=TCS").status_code == 409


def test_valuation_snapshot_nested_integrity_guard(authenticated):
    c = authenticated
    r = c.post(
        "/api/v1/valuation-lab/models", json={**model(), "request_id": str(uuid4())}
    )
    assert r.status_code == 201
    with db() as s:
        row = s.get(Resource, r.json()["id"])
        payload = json.loads(row.payload)
        payload["result"]["base"]["value_per_share"] = "9000"
        payload.pop("content_hash")
        payload["content_hash"] = digest(payload)
        row.payload = json.dumps(payload)
    assert c.get("/api/v1/valuation-lab/models?symbol=TCS").status_code == 409
