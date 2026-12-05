"""Manually checked, public results dates from issuer disclosures."""

import json
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select

from .issuer_filing_data import FILINGS
from .portfolio_review import today_india
from .store import Resource

CHECKED_ON = "2026-12-03"
PERIOD_END = "2026-12-31"


@dataclass(frozen=True)
class Schedule:
    status: Literal["confirmed", "tentative", "window", "pending"]
    source_url: str
    source_label: str
    scheduled_on: str | None = None
    window_label: str | None = None
    review_through: str | None = None


SCHEDULES = {
    "TCS": Schedule(
        status="tentative",
        scheduled_on="2027-01-12",
        source_url="https://www.tcs.com/content/dam/tcs/investor-relations/financial-statements/2025-26/ar/annual-report-2025-2026.pdf#page=93",
        source_label="TCS financial calendar · PDF page 93",
    ),
    "INFY": Schedule(
        status="tentative",
        scheduled_on="2027-01-13",
        source_url="https://www.infosys.com/investors/shareholder-services/faqs.html#:~:text=What%20is%20the%20tentative%20date%20of%20release%20of%20financial%20results%3F",
        source_label="Infosys earnings release FAQ",
    ),
    "HDFCBANK": Schedule(
        status="window",
        window_label="Third week of January 2027",
        review_through="2027-01-31",
        source_url="https://www.hdfc.bank.in/about-us/corporate-governance/financial-calendar",
        source_label="HDFC Bank compliance calendar",
    ),
    "ICICIBANK": Schedule(
        status="pending",
        source_url="https://www.icici.bank.in/about-us/qfr/2027",
        source_label="ICICI Bank quarterly results",
    ),
}


def calendar_catalog():
    today = today_india()
    items = []
    for symbol, schedule in SCHEDULES.items():
        review_through = schedule.scheduled_on or schedule.review_through
        status = (
            "review_due"
            if review_through and review_through < today
            else schedule.status
        )
        items.append(
            {
                "symbol": symbol,
                "company": FILINGS[symbol]["company"],
                "status": status,
                "scheduledOn": schedule.scheduled_on,
                "windowLabel": schedule.window_label,
                "sourceUrl": schedule.source_url,
                "sourceLabel": schedule.source_label,
            }
        )
    items.sort(
        key=lambda item: (
            item["status"] == "review_due",
            item["scheduledOn"] is None,
            item["scheduledOn"] or "",
        )
    )
    return {
        "periodEnd": PERIOD_END,
        "checkedOn": CHECKED_ON,
        "today": today,
        "items": items,
    }


def followed_symbols(session, user, filing_follow_kind):
    payloads = session.scalars(
        select(Resource.payload).where(
            Resource.user_id == user.id,
            Resource.kind.in_(("watchlist", filing_follow_kind)),
        )
    )
    symbols = {json.loads(payload).get("symbol") for payload in payloads}
    return sorted(symbols.intersection(SCHEDULES))
