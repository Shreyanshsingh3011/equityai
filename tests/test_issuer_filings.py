from copy import deepcopy

from fastapi.testclient import TestClient

from alpha.issuer_filing_data import FILINGS
from alpha.main import app

ROOT = "/api/v1/issuer-filings"


def _tcs(client):
    response = client.get(ROOT)
    assert response.status_code == 200
    items = response.json()["items"]
    assert {item["symbol"] for item in items} == {
        "TCS",
        "INFY",
        "HDFCBANK",
        "ICICIBANK",
    }
    return next(item for item in items if item["symbol"] == "TCS")


def _follow_body(version, **extra):
    return {
        "symbol": "TCS",
        "version": version,
        "rule": "profit_trails_income",
        **extra,
    }


def _theses(client):
    result = client.get("/api/v1/briefing")
    assert result.status_code == 200
    return result.json()["filing_theses"]


def test_public_filing_answers_pin_figures_and_scope(client):
    filing = _tcs(client)
    response = client.post(
        ROOT + "/TCS/ask",
        json={
            "question": "Did profit keep pace with income?",
            "version": filing["version"],
        },
    )
    assert response.status_code == 200
    answer = response.json()
    evidence = answer["evidence"]
    assert evidence["periodEnd"] == "2026-03-31"
    assert evidence["priorPeriodEnd"] == "2025-03-31"
    assert evidence["source"]["page"] == 167
    assert evidence["source"]["figures"]["profit"] == {"current": 49210, "prior": 48553}
    assert evidence["incomeGrowth"] == 4.58
    assert evidence["profitGrowth"] == 1.35
    assert "trailed" in answer["answer"]
    assert "subject to market risk" in answer["disclaimer"]
    uncertain = client.post(
        ROOT + "/TCS/ask",
        json={"question": "Why did profit grow?", "version": filing["version"]},
    ).json()
    assert "explanatory notes" in uncertain["answer"]
    assert (
        client.post(
            ROOT + "/TCS/ask",
            json={"question": "What changed?", "version": "f" * 64},
        ).status_code
        == 409
    )
    assert (
        client.post(ROOT + "/follows", json=_follow_body(filing["version"])).status_code
        == 401
    )


def test_filing_follow_keeps_baseline_and_reviews_later_correction(
    authenticated, monkeypatch
):
    filing = _tcs(authenticated)
    original = authenticated.post(
        ROOT + "/follows", json=_follow_body(filing["version"])
    )
    assert original.status_code == 201
    saved = original.json()
    assert saved["status"] == "waiting_for_update"
    repeated = authenticated.post(
        ROOT + "/follows", json=_follow_body(filing["version"])
    )
    assert repeated.json()["id"] == saved["id"]
    assert len(_theses(authenticated)) == 1
    export = authenticated.get("/api/v1/account/export")
    assert export.status_code == 200
    assert "issuer_filing_follow" in export.text

    # A test-only correction exercises version transitions and leaves the reviewed catalog intact.
    revised = deepcopy(FILINGS["TCS"])
    correction = deepcopy(revised["periods"][-1]["versions"][0])
    correction["publishedOn"] = "2026-05-20"
    correction["reason"] = "Test correction"
    correction["figures"]["profit"]["current"] = 48553
    revised["periods"][-1]["versions"].append(correction)
    monkeypatch.setitem(FILINGS, "TCS", revised)

    updated = _theses(authenticated)[0]
    assert updated["status"] == "review"
    assert updated["baseline"] == saved["baseline"]
    assert updated["baseline"]["profitGrowth"] == 1.35
    assert updated["current"]["profitGrowth"] == 0
    assert updated["current"]["source"]["reason"] == "Test correction"
    assert updated["current"]["version"] != updated["baseline"]["version"]
    assert (
        authenticated.post(
            ROOT + "/follows", json=_follow_body(filing["version"])
        ).status_code
        == 409
    )

    with TestClient(app) as other:
        assert other.post("/api/v1/auth/demo").status_code == 200
        assert _theses(other) == []
        assert other.delete(ROOT + "/follows/" + saved["id"]).status_code == 404
    assert authenticated.delete(ROOT + "/follows/" + saved["id"]).status_code == 200
    assert _theses(authenticated) == []


def test_new_period_checks_only_the_saved_threshold(authenticated, monkeypatch):
    baseline = _tcs(authenticated)
    body = _follow_body(
        baseline["version"], rule="profit_growth_below", threshold="1.50"
    )
    original = authenticated.post(ROOT + "/follows", json=body)
    assert original.status_code == 201
    assert original.json()["status"] == "waiting_for_update"
    invalid = authenticated.post(ROOT + "/follows", json={**body, "threshold": None})
    assert invalid.status_code == 422

    updated = deepcopy(FILINGS["TCS"])
    next_period = deepcopy(updated["periods"][0])
    next_period["periodEnd"] = "2027-03-31"
    next_period["priorPeriodEnd"] = "2026-03-31"
    next_period["versions"][0]["publishedOn"] = "2027-05-15"
    next_period["versions"][0]["figures"]["profit"] = {"current": 54000, "prior": 49210}
    updated["periods"].append(next_period)
    monkeypatch.setitem(FILINGS, "TCS", updated)
    thesis = _theses(authenticated)[0]
    assert thesis["status"] == "updated_no_match"
    assert thesis["current"]["periodEnd"] == "2027-03-31"
    assert thesis["threshold"] == 1.5


def test_peer_filings_match_periods_and_original_sources(client, monkeypatch):
    default = client.get(ROOT + "/compare/it").json()
    assert default["status"] == "comparable"
    assert default["incomeLabel"] == "Revenue from operations"
    assert [item["symbol"] for item in default["items"]] == ["TCS", "INFY"]
    tcs, infosys = [item["evidence"] for item in default["items"]]
    assert tcs["periodEnd"] == infosys["periodEnd"] == "2026-03-31"
    assert tcs["priorPeriodEnd"] == infosys["priorPeriodEnd"] == "2025-03-31"
    assert [tcs["source"]["page"], infosys["source"]["page"]] == [167, 3]
    assert [tcs["incomeGrowth"], infosys["incomeGrowth"]] == [4.58, 9.61]
    banks = client.get(ROOT + "/compare/banks").json()
    assert banks["incomeLabel"] == "Total income"
    assert [item["evidence"]["source"]["page"] for item in banks["items"]] == [14, 11]
    assert client.get(ROOT + "/compare/cross-sector").status_code == 404

    revised = deepcopy(FILINGS["TCS"])
    next_year = deepcopy(revised["periods"][0])
    next_year["periodEnd"] = "2027-03-31"
    next_year["priorPeriodEnd"] = "2026-03-31"
    revised["periods"].append(next_year)
    monkeypatch.setitem(FILINGS, "TCS", revised)
    latest_common = client.get(ROOT + "/compare/it").json()
    assert latest_common["items"] == default["items"]
    assert latest_common["latestPeriods"][0]["periodEnd"] == "2027-03-31"

    revised["periods"].pop(0)
    unmatched = client.get(ROOT + "/compare/it").json()
    assert unmatched["status"] == "unavailable"
    assert unmatched["items"] == []
