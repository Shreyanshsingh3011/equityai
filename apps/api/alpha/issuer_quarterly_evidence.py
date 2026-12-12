"""Reviewed, point-in-time earnings comparisons for stock research."""

import re
from datetime import date, datetime, timedelta, timezone

from .issuer_quarterly_data import QUARTERS


TOPIC = "earnings_expectations"
EXCHANGE_TIME = timezone(timedelta(hours=5, minutes=30))
PERIOD_IN_QUESTION = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
METRIC_NAMES = {"revenue": "Revenue from operations", "profit": "Profit attributable to shareholders"}


def quarterly_catalog(symbol, as_of=None):
    today = datetime.now(EXCHANGE_TIME).date()
    cutoff = min(as_of, today) if as_of is not None else today
    symbol = symbol.upper()
    # The pilot keeps the original release dates. Same-day visibility is
    # conservative because the evidence does not store release times.
    quarters = [row for row in QUARTERS.get(symbol, ()) if row["reportedOn"] < cutoff.isoformat()]
    return {"symbol": symbol, "asOf": cutoff.isoformat(), "quarters": quarters}


def quarterly_answer(symbol, question, *, as_of=None):
    catalog = quarterly_catalog(symbol, as_of)
    selected = PERIOD_IN_QUESTION.search(question)
    quarters = catalog["quarters"]
    quarter = (
        next((item for item in quarters if item["periodEnd"] == selected[0]), None)
        if selected else (quarters[0] if quarters else None)
    )
    evidence = {"asOf": catalog["asOf"], "quarter": quarter}
    if quarter is None:
        period = f" for the quarter ended {selected[0]}" if selected else ""
        return evidence, [f"No reviewed earnings comparison is available for {catalog['symbol']}{period}."]
    lines = [f"{catalog['symbol']} reported its results for the quarter ended {quarter['periodEnd']} on {quarter['reportedOn']}."]
    for metric in quarter["metrics"]:
        preview = metric["preview"]
        gap = metric["differencePct"]
        difference = "in line with the estimate" if gap == 0 else f"{abs(gap):.2f}% {'above' if gap > 0 else 'below'} the estimate"
        lines.append(
            f"{METRIC_NAMES[metric['kind']]}: reported ₹{metric['reportedCr']:,.2f} crore, {difference}. "
            f"{preview['publisher']} estimated ₹{metric['expectedCr']:,.2f} crore on {preview['publishedOn']}."
        )
    if len(quarter["metrics"]) == 1:
        lines.append("This quarter has a reviewed revenue comparison. A comparable profit estimate is unavailable.")
    return evidence, lines
