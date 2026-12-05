from dataclasses import replace

from fastapi.testclient import TestClient

from alpha import issuer_results_calendar as calendar
from alpha.main import app

ROOT = "/api/v1/issuer-filings"
RESULTS = ROOT + "/calendar"


def test_public_calendar_distinguishes_dates_windows_and_pending(client, monkeypatch):
    monkeypatch.setattr(calendar, "today_india", lambda: "2026-12-03")
    response = client.get(RESULTS)
    assert response.status_code == 200
    catalog = response.json()
    assert catalog["checkedOn"] == "2026-12-03"
    assert catalog["periodEnd"] == "2026-12-31"
    assert catalog["today"] == "2026-12-03"
    tcs, infy, hdfc, icici = catalog["items"]
    assert (tcs["symbol"], tcs["scheduledOn"], tcs["status"]) == (
        "TCS",
        "2027-01-12",
        "tentative",
    )
    assert tcs["sourceUrl"].endswith("#page=93")
    assert (infy["scheduledOn"], infy["status"]) == ("2027-01-13", "tentative")
    assert (hdfc["status"], hdfc["scheduledOn"]) == ("window", None)
    assert hdfc["windowLabel"] == "Third week of January 2027"
    assert (icici["status"], icici["scheduledOn"]) == ("pending", None)
    assert client.get(RESULTS + "/followed").status_code == 401


def test_passed_dates_are_recheck_cues(client, monkeypatch):
    schedule = replace(calendar.SCHEDULES["TCS"], status="confirmed")
    monkeypatch.setitem(calendar.SCHEDULES, "TCS", schedule)
    monkeypatch.setattr(calendar, "today_india", lambda: "2027-01-12")
    same_day = {item["symbol"]: item for item in client.get(RESULTS).json()["items"]}
    assert same_day["TCS"]["status"] == "confirmed"
    monkeypatch.setattr(calendar, "today_india", lambda: "2027-02-01")
    past = {item["symbol"]: item for item in client.get(RESULTS).json()["items"]}
    assert past["TCS"]["status"] == past["INFY"]["status"] == "review_due"
    assert past["HDFCBANK"]["status"] == "review_due"
    assert past["ICICIBANK"]["status"] == "pending"
    assert past["TCS"]["scheduledOn"] == "2027-01-12"


def test_my_calendar_combines_watchlist_and_private_filing_follows(authenticated):
    private_route = RESULTS + "/followed"
    initial = ["HDFCBANK", "INFY", "TCS"]
    assert authenticated.get(private_route).json()["symbols"] == initial
    icici = next(
        item for item in authenticated.get(ROOT).json()["items"] if item["symbol"] == "ICICIBANK"
    )
    follow = authenticated.post(
        ROOT + "/follows",
        json={
            "symbol": "ICICIBANK",
            "version": icici["version"],
            "rule": "profit_trails_income",
        },
    )
    assert follow.status_code == 201
    assert authenticated.get(private_route).json()["symbols"] == ["HDFCBANK", "ICICIBANK", "INFY", "TCS"]
    with TestClient(app) as another:
        assert another.post("/api/v1/auth/demo").status_code == 200
        assert another.get(private_route).json()["symbols"] == initial
        assert "symbols" not in another.get(RESULTS).json()
    assert authenticated.delete(ROOT + "/follows/" + follow.json()["id"]).status_code == 200
    assert authenticated.get(private_route).json()["symbols"] == initial
