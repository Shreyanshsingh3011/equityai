"""Content fidelity, privacy, snapshot consistency and safe report rendering."""

import json
from html.parser import HTMLParser
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from alpha.main import app
from alpha import research_memo as memo
from alpha.research_library import digest
from test_research_boards import BASE, QUOTE, source, board, note, view, review


def report(c, b, **changes):
    return c.post(
        BASE + "/" + b["id"] + "/memo",
        json={"expected_version": view(c, b)["version"], **changes},
    )


def test_memo_requires_authentication(client):
    assert (
        client.post(
            BASE + "/" + str(uuid4()) + "/memo", json={"expected_version": "0" * 64}
        ).status_code
        == 401
    )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"expected_version": "x"},
        {"expected_version": "0" * 64, "symbols": []},
        {"expected_version": "0" * 64, "symbols": ["TCS", "TCS"]},
        {"expected_version": "0" * 64, "symbols": ["TCS"] * 5},
        {"expected_version": "0" * 64, "extra": True},
    ],
)
def test_memo_request_contract(authenticated, body):
    b = board(authenticated).json()
    assert (
        authenticated.post(BASE + "/" + b["id"] + "/memo", json=body).status_code == 422
    )


def test_memo_exact_content_deduplication_and_private_scope(authenticated):
    c = authenticated
    b = board(c).json()
    tcs = source(c)
    infy = source(c, "INFY")
    note(
        c,
        b,
        tcs,
        interpretation="TCS-only private interpretation: synthetic switching effort.",
    )
    note(
        c,
        b,
        tcs,
        stance="challenge",
        interpretation="TCS-only counter-evidence: unproven durability of this effort.",
    )
    note(
        c,
        b,
        infy,
        symbol="INFY",
        interpretation="INFY-only private interpretation: independent source context.",
    )
    review(c, b)
    records = c.get("/api/v1/account/export").json()["records"]
    r = report(c, b)
    assert r.status_code == 200, r.text
    assert "no-store" in r.headers["cache-control"]
    result = r.json()
    m = result["memo"]
    assert m["symbols"] == ["TCS", "INFY"] and len(m["citations"]) == 2
    assert [n["citation"] for n in m["sections"][0]["companies"][0]["notes"]] == [1, 1]
    assert m["positions"] == {"support": 2, "challenge": 1, "context": 0}
    assert m["citations"][0]["excerpt"] == QUOTE and m["citations"][0]["illustrative"]
    assert m["coverage"] == {
        "cells": 2,
        "with_current_evidence": 2,
        "missing": 0,
        "changed": 0,
    }
    assert m["content_hash"] == digest(
        {k: v for k, v in m.items() if k != "content_hash"}
    )
    assert (
        not m["independently_validated"]
        and "market risk" in result["html"]
        and "market risk" in result["markdown"]
    )
    assert c.get("/api/v1/account/export").json()["records"] == records
    single = report(c, b, symbols=["INFY"]).json()
    assert (
        single["memo"]["symbols"] == ["INFY"] and len(single["memo"]["citations"]) == 1
    )
    assert "TCS-only private interpretation" not in json.dumps(single)
    assert single["memo"]["conclusion"]["applies_to"] == ["TCS", "INFY"]
    assert "Board-wide personal conclusion" in single["html"]
    assert report(c, b, symbols=["RELIANCE"]).status_code == 422


def test_empty_memo_keeps_gaps_and_never_generates_a_conclusion(authenticated):
    c = authenticated
    b = board(c).json()
    result = report(c, b).json()
    m = result["memo"]
    assert (
        m["coverage"]["missing"] == 2
        and m["conclusion"] is None
        and m["citations"] == []
    )
    assert "No personal conclusion recorded." in result["html"]
    assert "This research gap has not been filled." in result["markdown"]
    assert not m["needs_review"]


def test_stale_versions_and_deleted_sources_do_not_revive_research(authenticated):
    c = authenticated
    b = board(c).json()
    doc = source(c)
    n = note(c, b, doc).json()
    review(c, b)
    original = report(c, b).json()
    replacement = note(
        c,
        b,
        doc,
        supersedes_id=n["id"],
        interpretation="A corrected active interpretation with different evidence reasoning.",
    ).json()
    assert (
        c.post(
            BASE + "/" + b["id"] + "/memo",
            json={"expected_version": original["memo"]["board_version"]},
        ).status_code
        == 409
    )
    changed = report(c, b).json()
    assert (
        changed["memo"]["needs_review"]
        and not changed["memo"]["conclusion"]["evidence_current"]
    )
    assert (
        n["interpretation"] not in changed["html"]
        and replacement["interpretation"] in changed["html"]
    )
    c.post(
        BASE + "/notes/" + replacement["id"] + "/withdraw",
        json={
            "expected_hash": replacement["content_hash"],
            "reason": "Recheck synthetic source context.",
        },
    )
    withdrawn = report(c, b).json()
    assert (
        withdrawn["memo"]["citations"] == []
        and replacement["interpretation"] not in withdrawn["html"]
    )
    c.delete("/api/v1/documents/" + doc["id"])
    after = report(c, b).json()
    assert QUOTE not in json.dumps(after) and after["memo"]["conclusion"]["text"]
    assert after["memo"]["needs_review"]
    c.delete(BASE + "/" + b["id"])
    assert (
        c.post(
            BASE + "/" + b["id"] + "/memo", json={"expected_version": "0" * 64}
        ).status_code
        == 404
    )


def test_foreign_board_is_hidden(authenticated):
    b = board(authenticated).json()
    version = view(authenticated, b)["version"]
    with TestClient(app) as other:
        other.post("/api/v1/auth/demo")
        assert (
            other.post(
                BASE + "/" + b["id"] + "/memo", json={"expected_version": version}
            ).status_code
            == 404
        )


def test_deterministic_rendering_has_no_external_assets_or_active_content(
    authenticated,
):
    c = authenticated
    b = board(c, title='Literal <script>alert("memo")</script> & report').json()
    doc = source(c)
    value = (
        "<img src=x onerror=alert(1)> [unsafe](javascript:alert(1))\n# Injected heading"
    )
    note(c, b, doc, interpretation=value)
    v = view(c, b)
    a = memo.build(v, ["INFY", "TCS"], "2026-12-02T12:00:00+00:00")
    assert a == memo.build(v, ["TCS", "INFY"], "2026-12-02T12:00:00+00:00")
    assert "&lt;img" in a["html"] and "&lt;script&gt;" in a["html"]
    assert "\\# Injected heading" in a["markdown"]

    class Inspector(HTMLParser):
        def __init__(self):
            super().__init__()
            self.tags = []
            self.attributes = []

        def handle_starttag(self, tag, attrs):
            self.tags.append(tag)
            self.attributes += attrs

    parsed = Inspector()
    parsed.feed(a["html"])
    assert not set(parsed.tags) & {
        "script",
        "img",
        "iframe",
        "object",
        "embed",
        "form",
        "link",
    }
    assert not any(k.lower().startswith("on") for k, _ in parsed.attributes)
    assert all(
        value.startswith(("https://", "#source-"))
        for key, value in parsed.attributes
        if key == "href"
    )
    assert "Content-Security-Policy" in a["html"] and "@media print" in a["html"]
    assert "reviewer_id" not in json.dumps(a) and "user_id" not in json.dumps(a)


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "javascript:alert(1)",
        "data:text/html,hi",
        "http://example.com",
        "https://user:password@example.com",
        "https://example.com/\nunsafe",
        "https://[invalid",
    ],
)
def test_source_links_reject_unsafe_or_credential_urls(url):
    assert memo.source_url(url) is None


def test_source_links_encode_markup():
    assert (
        memo.source_url('https://example.com/a?q=<value>"(x)')
        == "https://example.com/a?q=%3Cvalue%3E%22%28x%29"
    )
