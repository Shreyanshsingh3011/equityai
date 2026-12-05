"""Point-in-time earnings features and a matched price-model comparison."""

import csv
from bisect import bisect_left, bisect_right
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from math import isfinite
from statistics import fmean
from urllib.parse import urlsplit

import numpy as np

from .signal_outcomes import action_accuracy, percentage
from .signal_parameter_model import (
    MIN_INPUT_COVERAGE, RIDGE_PENALTY, design, predictions, ridge, training_design, transform,
)


POLICY = "as-reported-earnings-ablation-v1"
PREFIX = "filing_"
EVENT_PREFIX = "event_"
# Fixed research peers, with the issuer excluded from each comparison.
PILOT_PEER_GROUPS = (
    ("HCLTECH", "INFY", "TCS", "TECHM"),
    ("AXISBANK", "HDFCBANK", "ICICIBANK", "SBIN"),
)
MAX_ANNOUNCEMENT_AGE = 120
MAX_PERIOD_AGE = 210
FRESH_DAYS = 30
EARNINGS_PENALTY = 0.20


@dataclass(frozen=True)
class EarningsFiling:
    period_end: date
    announced: date
    total_income: float | None
    profit: float | None
    source_url: str = ""
    source_locator: str = ""
    revenue: float | None = None
    owner_profit: float | None = None


def optional_number(raw):
    if not raw.strip():
        return None
    value = float(raw)
    if not isfinite(value):
        raise ValueError("Nonfinite amount in filing input")
    return value


def read_earnings(path, *, verified=None):
    filings = defaultdict(list)
    seen = {}
    required = {"symbol", "period_end", "announce_date", "consolidated", "total_income_cr", "pat_cr"}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Earnings CSV lacks publication dates, reporting basis or required fields")
        for row in reader:
            if row["consolidated"] != "Consolidated":
                continue
            symbol = row["symbol"].strip().upper()
            period = date.fromisoformat(row["period_end"])
            announced = date.fromisoformat(row["announce_date"])
            filing = EarningsFiling(
                period, announced, optional_number(row["total_income_cr"]), optional_number(row["pat_cr"]),
                row.get("source_url", "").strip(), row.get("source_locator", "").strip(),
                optional_number(row.get("revenue_cr") or ""),
                optional_number(row.get("owner_pat_cr") or ""),
            )
            if not symbol or announced < period:
                raise ValueError("Invalid issuer or filing publication date")
            key = (symbol, period, announced)
            if key in seen:
                if seen[key] != filing:
                    raise ValueError(f"Conflicting same-day earnings filings for {symbol} on {announced}")
                continue
            seen[key] = filing
            filings[symbol].append(filing)
    if verified is not None:
        approved = read_earnings(verified)
        for symbol, official in approved.items():
            for filing in official:
                if (urlsplit(filing.source_url).scheme != "https" or not urlsplit(filing.source_url).hostname
                        or not filing.source_locator or filing.total_income is None or filing.profit is None):
                    raise ValueError(f"Verified filing lacks complete source evidence for {symbol}")
            official_keys = {(filing.period_end, filing.announced) for filing in official}
            filings[symbol] = [filing for filing in filings[symbol]
                               if (filing.period_end, filing.announced) not in official_keys] + official
    return {symbol: sorted(rows, key=lambda row: row.announced) for symbol, rows in filings.items()}


def earnings_snapshot(filings, available_through):
    available = {}
    for filing in filings:
        # A date-only source cannot establish publication before the cutoff close.
        if filing.announced >= available_through:
            break
        available[filing.period_end] = filing
    if not available:
        return None, {}
    latest = available[max(available)]
    age = (available_through - latest.announced).days
    if age > MAX_ANNOUNCEMENT_AGE or (available_through - latest.period_end).days > MAX_PERIOD_AGE:
        return None, {}
    period = latest.period_end
    year = period.year - 1
    prior = available.get(date(year, period.month, min(period.day, monthrange(year, period.month)[1])))
    if prior is None or prior.profit is None or latest.profit is None:
        return None, {}
    if not prior.total_income or not latest.total_income or min(prior.total_income, latest.total_income) <= 0:
        return None, {}
    margin = latest.profit / latest.total_income
    return latest, {
        "filing_income_growth_yoy": latest.total_income / prior.total_income - 1,
        "filing_profit_change_to_prior_income": (latest.profit - prior.profit) / prior.total_income,
        "filing_profit_margin": margin,
        "filing_margin_change_yoy": margin - prior.profit / prior.total_income,
        "filing_age_days": float(age),
    }


def earnings_event_inputs(filing, symbol, prices, benchmark, sessions, cutoff):
    """Use a close before the publication date and completed closes after it."""
    before = bisect_left(sessions, filing.announced) - 1
    after = bisect_right(sessions, filing.announced)
    if before < 0 or after >= len(sessions) or sessions[after] > cutoff:
        return {}
    first, reaction = sessions[before], sessions[after]
    closes = prices[symbol]
    if first not in closes or reaction not in closes:
        return {}
    move = closes[reaction] / closes[first]
    inputs = {"event_market_relative_reaction": move - benchmark[reaction] / benchmark[first]}
    group = next((peers for peers in PILOT_PEER_GROUPS if symbol in peers), ())
    if group:
        peer_moves = [
            prices[peer][reaction] / prices[peer][first] for peer in group
            if peer != symbol and peer in prices and first in prices[peer] and reaction in prices[peer]
        ]
        if len(peer_moves) >= 2:
            inputs["event_sector_peer_relative_reaction"] = move - fmean(peer_moves)
    follow = after + 2
    if follow < len(sessions):
        day = sessions[follow]
        if day <= cutoff and day in closes:
            inputs["event_market_relative_follow_through"] = (
                closes[day] / closes[reaction] - benchmark[day] / benchmark[reaction]
            )
    return inputs


def walk_forward_earnings(calls, archive, hold_band_pct, *, observe=None, events=False):
    prefix = EVENT_PREFIX if events else PREFIX
    candidate_name, control_name = ("with_reaction", "filing_only") if events else ("with_earnings", "price_only")
    required_feature = "event_market_relative_reaction" if events else "filing_age_days"
    groups = defaultdict(list)
    eligible = 0
    for call in calls:
        if required_feature in call.context:
            eligible += 1
            groups[call.issued_on.replace(day=1)].append(call)
    available = sorted(
        (call for call in [*archive, *calls] if required_feature in call.context),
        key=lambda call: call.settled_on,
    )
    index = 0
    matches = []
    active = set()
    for month, sample in sorted(groups.items()):
        while index < len(available) and available[index].settled_on < month:
            index += 1
        training = available[:index]
        hold_band = hold_band_pct / 100
        data = training_design(training, [call.inputs | call.context for call in training], hold_band)
        if data is None:
            continue
        keys, medians, scales, matrix, _, targets, labels = data
        earnings = np.array([key.startswith(prefix) for key in keys])
        if not earnings.any():
            continue
        core = np.r_[True, ~earnings]
        raw = design([call.inputs | call.context for call in sample], keys)
        coverage = np.isfinite(raw[:, ~earnings]).mean(axis=1)
        features = transform(raw, medians, scales)
        weights = np.ones(len(labels))
        penalty = np.r_[0, [EARNINGS_PENALTY if key.startswith((PREFIX, prefix)) else RIDGE_PENALTY for key in keys]]
        with_scores = features @ ridge(matrix, weights, targets, penalty)
        without_scores = features[:, core] @ ridge(matrix[:, core], weights, targets, penalty[core])
        active.update(keys[earnings].tolist())
        for call, ready, (with_view, _), (without_view, _) in zip(
            sample, coverage >= MIN_INPUT_COVERAGE, predictions(with_scores), predictions(without_scores)
        ):
            if not ready:
                continue
            matches.append((call, with_view, without_view))
            if observe is not None:
                observe(call, with_view, without_view)

    def summarize(group):
        return {
            "calls": len(group),
            "signal_dates": len({call.issued_on for call, _, _ in group}),
            "changed_calls": sum(candidate != control for _, candidate, control in group),
            candidate_name: action_accuracy([(candidate, call.stock_return) for call, candidate, _ in group], hold_band_pct),
            control_name: action_accuracy([(control, call.stock_return) for call, _, control in group], hold_band_pct),
        }

    return {
        "policy": "dated-earnings-reaction-ablation-v1" if events else POLICY,
        "all_calls": len(calls),
        ("calls_with_reaction" if events else "calls_with_comparable_earnings"): eligible,
        "coverage_pct": percentage(len(matches), len(calls)),
        ("active_event_inputs" if events else "active_filing_inputs"): sorted(active),
        "matched": summarize(matches),
        "announced_in_prior_30_calendar_days": summarize([
            row for row in matches if row[0].context["filing_age_days"] <= FRESH_DAYS
        ]),
    }
