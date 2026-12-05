"""Cited filing answers and private, source-versioned thesis follows."""

import hashlib
import json
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from .issuer_filing_data import FILINGS
from .issuer_quarterly_evidence import quarterly_catalog
from .issuer_results_calendar import calendar_catalog, followed_symbols
from .stock_chat import DISCLAIMER
from .store import Resource, audit, db, uid

FOLLOW_KIND = "issuer_filing_follow"
FOLLOW_LIMIT = 20
PEER_GROUPS = {
    "it": ("IT services", ("TCS", "INFY")),
    "banks": ("Banks", ("HDFCBANK", "ICICIBANK")),
}
RULE_LABELS = {
    "profit_trails_income": "Profit growth trails income growth",
    "profit_growth_below": "Profit growth below threshold",
    "income_growth_below": "Income growth below threshold",
}


def _filing(symbol, period=None):
    company = FILINGS.get(symbol)
    if company is None:
        raise HTTPException(
            404, "This company has no reviewed issuer filing in the pilot"
        )
    if period is None:
        period = company["periods"][-1]
    original, *corrections = period["versions"]
    source = corrections[-1] if corrections else original
    identity = {
        "symbol": symbol,
        "periodEnd": period["periodEnd"],
        "priorPeriodEnd": period["priorPeriodEnd"],
        "source": source,
    }
    return {
        "symbol": symbol,
        "company": company["company"],
        "incomeLabel": company["incomeLabel"],
        "precision": company["precision"],
        "peerGroup": next(
            (group for group, (_, symbols) in PEER_GROUPS.items() if symbol in symbols),
            None,
        ),
        "periodEnd": period["periodEnd"],
        "priorPeriodEnd": period["priorPeriodEnd"],
        "original": original,
        "corrections": corrections,
        "revision": len(corrections),
        "version": hashlib.sha256(
            json.dumps(identity, sort_keys=True).encode()
        ).hexdigest(),
    }


def _growth(pair):
    previous = Decimal(str(pair["prior"]))
    if previous <= 0:
        return None
    current = Decimal(str(pair["current"]))
    delta = (current - previous) / previous * 100
    return float(delta.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _snapshot(filing):
    source = (filing["corrections"] or [filing["original"]])[-1]
    return {
        "periodEnd": filing["periodEnd"],
        "priorPeriodEnd": filing["priorPeriodEnd"],
        "version": filing["version"],
        "revision": filing["revision"],
        "source": source,
        "incomeGrowth": _growth(source["figures"]["income"]),
        "profitGrowth": _growth(source["figures"]["profit"]),
    }


def _compare_filings(group):
    if group not in PEER_GROUPS:
        raise HTTPException(404, "This filing comparison is unavailable")
    label, symbols = PEER_GROUPS[group]
    latest = [_filing(symbol) for symbol in symbols]
    period_maps = [
        {
            (period["periodEnd"], period["priorPeriodEnd"]): period
            for period in FILINGS[symbol]["periods"]
        }
        for symbol in symbols
    ]
    shared_periods = period_maps[0].keys() & period_maps[1].keys()
    same_income_definition = latest[0]["incomeLabel"] == latest[1]["incomeLabel"]
    result = {
        "group": group,
        "label": label,
        "status": "unavailable",
        "incomeLabel": latest[0]["incomeLabel"] if same_income_definition else None,
        "disclaimer": DISCLAIMER,
        "items": [],
        "latestPeriods": [
            {"symbol": item["symbol"], "periodEnd": item["periodEnd"]}
            for item in latest
        ],
        "disclaimer": DISCLAIMER,
    }
    if not shared_periods or not same_income_definition:
        return result
    period = max(shared_periods)
    result["items"] = [
        {
            "symbol": item["symbol"],
            "company": item["company"],
            "precision": item["precision"],
            "evidence": _snapshot(_filing(item["symbol"], periods[period])),
        }
        for item, periods in zip(latest, period_maps, strict=True)
    ]
    result["status"] = "comparable"
    return result


def _answer(question, filing, facts):
    text = question.casefold()
    income = facts["incomeGrowth"]
    profit = facts["profitGrowth"]
    if re.search(
        r"\b(buy|sell|hold|target|forecast|predict|recommend|allocate|upside)\b", text
    ):
        return "The filing reports historical results. Use its figures to examine growth and profitability."
    if re.search(r"\b(why|cause|driver|drove|because)\b", text) and not re.search(
        r"\b(keep pace|compare|year over year)\b", text
    ):
        return "These figures show how income and profit changed. For the factors behind the change, open the issuer’s report and read its explanatory notes."
    if re.search(
        r"\b(source|page|report|filing|published|where|cite|reported)\b", text
    ):
        source = facts["source"]
        return f"The issuer published these audited consolidated figures on {source['publishedOn']}. Open PDF page {source['page']} to check both annual columns."
    if not re.search(
        r"\b(what changed|year over year|year-over-year|compare|profit|income|revenue|growth|grew|earnings)\b",
        text,
    ):
        return "Ask about income, profit, growth compared with the prior year, or the source of the figures."
    if income is None or profit is None:
        return "A growth rate is unavailable for a figure with a zero or negative prior-year value. The reported amounts are shown below."
    stance = (
        "matched" if profit == income else "trailed" if profit < income else "exceeded"
    )
    return (
        f"Profit growth {stance} growth in {filing['incomeLabel'].lower()} for the year ended "
        f"{facts['periodEnd']}. The year-over-year changes were {profit:+.2f}% for profit "
        f"and {income:+.2f}% for {filing['incomeLabel'].lower()}."
    )


class FilingQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=240)
    version: str = Field(pattern=r"^[a-f0-9]{64}$")


class FilingFollow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(min_length=1, max_length=20)
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    rule: Literal["profit_trails_income", "profit_growth_below", "income_growth_below"]
    threshold: Decimal | None = Field(default=None, ge=-1000, le=1000, decimal_places=2)

    @model_validator(mode="after")
    def validate_threshold(self):
        if (self.rule == "profit_trails_income") != (self.threshold is None):
            raise ValueError("Enter a growth threshold for a threshold rule")
        return self


def _check_version(filing, version):
    if filing["version"] != version:
        raise HTTPException(
            409, "A newer filing version is available. Refresh the stock brief."
        )


def _follow_rows(session, user):
    return session.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == FOLLOW_KIND)
        .order_by(Resource.created_at.desc(), Resource.id.desc())
    ).all()


def _evaluate_follow(row):
    saved = json.loads(row.payload)
    baseline = saved["baseline"]
    current = (
        _snapshot(_filing(saved["symbol"])) if saved["symbol"] in FILINGS else None
    )
    status = "unavailable"
    if current:
        order = (current["periodEnd"], current["revision"])
        saved_order = (baseline["periodEnd"], baseline["revision"])
        if current["version"] == baseline["version"]:
            status = "waiting_for_update"
        elif (
            order > saved_order
            and current["source"]["publishedOn"] >= baseline["source"]["publishedOn"]
        ):
            income, profit = current["incomeGrowth"], current["profitGrowth"]
            if saved["rule"] == "profit_trails_income":
                match = None if income is None or profit is None else profit < income
            else:
                value = profit if saved["rule"] == "profit_growth_below" else income
                match = None if value is None else value < saved["threshold"]
            status = {
                True: "review",
                False: "updated_no_match",
                None: "insufficient_data",
            }[match]
    return {
        "id": row.id,
        **saved,
        "label": RULE_LABELS[saved["rule"]],
        "current": current,
        "status": status,
    }


def followed_theses(session, user):
    return [_evaluate_follow(row) for row in _follow_rows(session, user)]


def router(current_user, lock_account):
    routes = APIRouter(prefix="/api/v1/issuer-filings")

    @routes.get("")
    def catalog():
        return {"items": [_filing(symbol) for symbol in FILINGS]}

    @routes.get("/compare/{group}")
    def compare(group: str):
        return _compare_filings(group)

    @routes.get("/quarterly/{symbol}")
    def quarterly(symbol: str, as_of: date | None = None):
        return quarterly_catalog(symbol, as_of)

    @routes.get("/calendar")
    def calendar():
        return calendar_catalog()

    @routes.get("/calendar/followed")
    def calendar_followed(user=Depends(current_user)):
        with db() as session:
            return {"symbols": followed_symbols(session, user, FOLLOW_KIND)}

    @routes.post("/{symbol}/ask")
    def ask(symbol: str, body: FilingQuestion):
        filing = _filing(symbol)
        _check_version(filing, body.version)
        facts = _snapshot(filing)
        return {
            "symbol": symbol,
            "question": body.question,
            "answer": _answer(body.question, filing, facts),
            "evidence": facts,
            "disclaimer": DISCLAIMER,
        }

    @routes.post("/follows", status_code=201)
    def follow(body: FilingFollow, user=Depends(current_user)):
        filing = _filing(body.symbol.upper())
        _check_version(filing, body.version)
        conditions = {
            "symbol": filing["symbol"],
            "rule": body.rule,
            "threshold": float(body.threshold) if body.threshold is not None else None,
        }
        with db() as session:
            lock_account(session, user)
            rows = _follow_rows(session, user)
            for row in rows:
                saved = json.loads(row.payload)
                if all(saved[key] == value for key, value in conditions.items()):
                    return _evaluate_follow(row)
            if len(rows) >= FOLLOW_LIMIT:
                raise HTTPException(409, "Remove a filing thesis before adding another")
            row = Resource(
                id=uid(),
                user_id=user.id,
                kind=FOLLOW_KIND,
                payload=json.dumps(
                    {
                        **conditions,
                        "incomeLabel": filing["incomeLabel"],
                        "precision": filing["precision"],
                        "baseline": _snapshot(filing),
                    },
                    allow_nan=False,
                ),
            )
            session.add(row)
            audit(
                session,
                user.id,
                "issuer_filing_follow.created",
                {"resource_id": row.id},
            )
            return _evaluate_follow(row)

    @routes.delete("/follows/{resource_id}")
    def unfollow(resource_id: str, user=Depends(current_user)):
        with db() as session:
            lock_account(session, user)
            row = session.get(Resource, resource_id)
            if row is None or row.user_id != user.id or row.kind != FOLLOW_KIND:
                raise HTTPException(404, "Filing thesis not found")
            session.delete(row)
            audit(
                session,
                user.id,
                "issuer_filing_follow.deleted",
                {"resource_id": row.id},
            )
            return {"ok": True}

    return routes
