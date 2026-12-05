"""Forward-only, ownership-checked evidence comparisons and privacy retention."""

import copy
import json
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from alpha.main import app
from alpha.store import Resource, db
from alpha import financial_evidence as financial, evidence_changes as changes
from alpha.research_library import digest
from test_research_boards import BASE, QUOTE, source, board, note, view, review


def compared(c, b, **body):
    return c.post(
        BASE + "/" + b["id"] + "/changes",
        json={"expected_version": view(c, b)["version"], **body},
    )


def test_changes_require_authentication(client):
    assert (
        client.post(
            BASE + "/" + str(uuid4()) + "/changes", json={"expected_version": "0" * 64}
        ).status_code
        == 401
    )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"expected_version": "short"},
        {"expected_version": "0" * 64, "symbols": ["TCS"]},
        {"expected_version": "0" * 64, "extra": True},
    ],
)
def test_change_request_contract(authenticated, body):
    b = board(authenticated).json()
    assert (
        authenticated.post(BASE + "/" + b["id"] + "/changes", json=body).status_code
        == 422
    )


def test_future_baseline_only_and_readonly_comparison(authenticated):
    c = authenticated
    b = board(c).json()
    assert compared(c, b).json()["status"] == "no_conclusion"
    doc = source(c)
    n = note(c, b, doc).json()
    review(c, b)
    baseline = view(c, b)["reviews"][-1]["evidence_baseline"]
    assert baseline["content_hash"] == digest(
        {k: v for k, v in baseline.items() if k != "content_hash"}
    )
    text = json.dumps(baseline)
    assert (
        QUOTE not in text
        and n["interpretation"] not in text
        and n["id"] not in text
        and doc["id"] not in text
    )
    assert list(baseline["cells"][0]["notes"][0]) == ["key", "hash", "current"]
    records = c.get("/api/v1/account/export").json()["records"]
    r = compared(c, b)
    assert r.status_code == 200, r.text
    value = r.json()
    assert value["status"] == "unchanged" and value["baseline_available"]
    assert value["cells"] == [] and not value["history_changed"]
    assert value["content_hash"] == digest(
        {k: v for k, v in value.items() if k != "content_hash"}
    )
    assert (
        "market risk" in value["disclaimer"]
        and "no-store" in r.headers["cache-control"]
    )
    assert c.get("/api/v1/account/export").json()["records"] == records


def test_added_withdrawn_and_removed_evidence(authenticated):
    c = authenticated
    b = board(c).json()
    original = note(c, b).json()
    review(c, b)
    added = note(
        c,
        b,
        stance="challenge",
        interpretation="A new counter-case that requires investor review.",
    ).json()
    first = compared(c, b).json()
    assert first["counts"]["added"] == 1 and first["changed_cells"] == 1
    assert first["cells"][0]["before"] == {"active": 1, "current": 1}
    assert first["cells"][0]["after"] == {"active": 2, "current": 2}
    c.post(
        BASE + "/notes/" + original["id"] + "/withdraw",
        json={
            "expected_hash": original["content_hash"],
            "reason": "Source context needs further review.",
        },
    )
    second = compared(c, b).json()
    assert second["counts"]["withdrawn"] == 1 and second["counts"]["added"] == 1
    assert second["history_changed"]
    c.delete(BASE + "/notes/" + original["id"])
    third = compared(c, b).json()
    assert third["counts"]["removed"] == 1
    event = next(e for e in third["cells"][0]["events"] if e["kind"] == "removed")
    assert event["previous"] is None and event["current"] is None
    review(c, b)
    assert compared(c, b).json()["status"] == "unchanged"


def test_correction_chain_is_one_change_and_never_revives_a_note(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    a = note(c, b, doc).json()
    review(c, b)
    v1 = view(c, b)["version"]
    second = note(
        c,
        b,
        doc,
        supersedes_id=a["id"],
        interpretation="Second retained personal interpretation for this cell.",
    ).json()
    third = note(
        c,
        b,
        doc,
        supersedes_id=second["id"],
        interpretation="Third retained interpretation in the same correction chain.",
    ).json()
    assert (
        c.post(
            BASE + "/" + b["id"] + "/changes", json={"expected_version": v1}
        ).status_code
        == 409
    )
    value = compared(c, b).json()
    assert value["counts"]["corrected"] == 1 and value["counts"]["added"] == 0
    event = value["cells"][0]["events"][0]
    assert event["previous"]["id"] == a["id"] and event["current"]["id"] == third["id"]
    c.delete(BASE + "/notes/" + third["id"])
    value = compared(c, b).json()
    assert value["counts"]["corrected"] == 1
    assert value["cells"][0]["events"][0]["current"] is None
    assert value["cells"][0]["after"]["active"] == 0


def test_source_deletion_does_not_retain_original_text(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    n = note(c, b, doc).json()
    review(c, b)
    c.delete("/api/v1/documents/" + doc["id"])
    value = compared(c, b).json()
    assert value["counts"]["removed"] == 1 and value["status"] == "changed"
    assert QUOTE not in json.dumps(value) and n["interpretation"] not in json.dumps(
        value
    )
    baseline = view(c, b)["reviews"][-1]["evidence_baseline"]
    assert QUOTE not in json.dumps(baseline) and doc["id"] not in json.dumps(baseline)


def test_legacy_and_unsupported_baselines_are_not_reconstructed(authenticated):
    c = authenticated
    b = board(c).json()
    note(c, b)
    review(c, b)
    with db() as s:
        row = s.get(Resource, b["id"])
        value = financial.checked(row)
        value["reviews"][-1].pop("evidence_baseline")
        financial.store_value(row, value)
    legacy = compared(c, b).json()
    assert (
        legacy["status"] == "legacy_baseline_unavailable"
        and not legacy["baseline_available"]
    )
    assert not legacy["cells"]
    review(c, b)
    with db() as s:
        row = s.get(Resource, b["id"])
        value = financial.checked(row)
        base = value["reviews"][-1]["evidence_baseline"]
        base["policy_version"] = "unsupported-future-policy"
        base["content_hash"] = digest(
            {k: v for k, v in base.items() if k != "content_hash"}
        )
        financial.store_value(row, value)
    assert compared(c, b).json()["status"] == "unsupported_baseline"


def test_baseline_integrity_and_correction_cycles_fail_closed(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    a = note(c, b, doc).json()
    review(c, b)
    note(c, b, doc, supersedes_id=a["id"])
    current = view(c, b)
    cyclic = copy.deepcopy(current)
    old = next(n for n in cyclic["note_history"] if n["id"] == a["id"])
    old["replacement_id"] = old["id"]
    with pytest.raises(HTTPException) as error:
        changes.compare(cyclic, "2026-12-02T12:00:00Z")
    assert error.value.status_code == 409
    with db() as s:
        row = s.get(Resource, b["id"])
        value = financial.checked(row)
        value["reviews"][-1]["evidence_baseline"]["cells"][0]["notes"][0][
            "current"
        ] = False
        financial.store_value(row, value)
    assert compared(c, b).status_code == 409


def test_inactive_history_changes_are_not_misrepresented_as_new_active_evidence(
    authenticated,
):
    c = authenticated
    b = board(c).json()
    review(c, b)
    n = note(c, b).json()
    c.post(
        BASE + "/notes/" + n["id"] + "/withdraw",
        json={
            "expected_hash": n["content_hash"],
            "reason": "Withdraw the transient research note.",
        },
    )
    result = compared(c, b).json()
    assert result["status"] == "changed" and result["history_changed"]
    assert not result["cells"] and sum(result["counts"].values()) == 0


def test_link_eligibility_comparison_and_ownership(authenticated):
    c = authenticated
    b = board(c).json()
    n = note(c, b).json()
    review(c, b)
    v = view(c, b)
    changed = copy.deepcopy(v)
    changed["note_history"][0]["evidence_current"] = False
    changed["cells"][0]["notes"][0]["evidence_current"] = False
    changed["latest_review_current"] = False
    result = changes.compare(changed, "2026-12-02T12:00:00Z")
    assert result["counts"]["eligibility_lost"] == 1
    changed["reviews"][-1]["evidence_baseline"] = changes.snapshot(changed)
    changed["note_history"][0]["evidence_current"] = True
    changed["cells"][0]["notes"][0]["evidence_current"] = True
    assert (
        changes.compare(changed, "2026-12-02T12:00:00Z")["counts"][
            "eligibility_restored"
        ]
        == 1
    )
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert (
            other.post(
                BASE + "/" + b["id"] + "/changes",
                json={"expected_version": v["version"]},
            ).status_code
            == 404
        )


def test_reviewed_financial_link_withdrawal_is_reported_without_approving_it_again(
    authenticated,
):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    candidate = c.post(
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
    observation = c.post(
        "/api/v1/financial-evidence/observations/" + candidate["id"] + "/review",
        json={
            "expected_hash": candidate["content_hash"],
            "decision": "reviewed",
            "confirmed": True,
            "note": "Synthetic workflow check, not independent financial validation.",
        },
    ).json()
    note(c, b, doc, observation_id=observation["id"])
    review(c, b)
    r = c.post(
        "/api/v1/financial-evidence/observations/" + observation["id"] + "/review",
        json={
            "expected_hash": observation["content_hash"],
            "decision": "withdrawn",
            "confirmed": True,
            "note": "Synthetic observation is no longer eligible for research.",
        },
    )
    assert r.status_code == 200
    result = compared(c, b).json()
    assert result["counts"]["eligibility_lost"] == 1
    event = result["cells"][0]["events"][0]
    assert (
        event["current"]["source"]["available"]
        and not event["current"]["evidence_current"]
    )
    review(c, b)
    assert compared(c, b).json()["status"] == "unchanged"
    assert not view(c, b)["cells"][0]["notes"][0]["evidence_current"]
