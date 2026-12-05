"""Private, reviewed statement observations. Never publishes to the market universe."""

import json
from datetime import date
from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from .data import CATALOG
from .pdf_documents import verified as pdf_verified
from .portfolio_review import today_india
from .research_library import document_json, digest, owned, NOTICE as DOCUMENT_NOTICE
from .stock_chat import DISCLAIMER
from .store import Resource, audit, db, now

KIND = "financial_observation"
LIMIT = 400
METRICS = {
    "revenue": "Revenue",
    "operating_profit": "Operating profit",
    "net_income": "Net income",
    "cfo": "Operating cash flow",
    "receivables": "Closing trade receivables",
    "inventory": "Closing inventory",
}
SCALES = {
    "units": 1,
    "thousands": 1000,
    "lakhs": 100000,
    "millions": 1000000,
    "crores": 10000000,
}
NOTICE = "Private statement research reviewed by this account, not independent financial validation. It does not change shared scores, market data or buy/sell views."


class Candidate(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )
    symbol: str = Field(pattern=r"^[A-Z0-9&.\-]{1,32}$")
    metric: Literal[
        "revenue", "operating_profit", "net_income", "cfo", "receivables", "inventory"
    ]
    value: Decimal = Field(
        max_digits=18,
        decimal_places=6,
        ge=Decimal("-999999999999"),
        le=Decimal("999999999999"),
    )
    scale: Literal["units", "thousands", "lakhs", "millions", "crores"]
    currency: Literal["INR", "USD"]
    scope: Literal["consolidated", "standalone"]
    frequency: Literal["quarterly", "annual", "ytd"]
    period_start: date
    period_end: date
    document_id: UUID
    document_kind: Literal["research_document", "pdf_document"]
    page: int = Field(ge=1, le=10000)
    excerpt: str = Field(min_length=2, max_length=2000)
    supersedes_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def period(self):
        days = (self.period_end - self.period_start).days + 1
        low, high = {"quarterly": (70, 105), "annual": (350, 380), "ytd": (140, 310)}[
            self.frequency
        ]
        if not low <= days <= high:
            raise ValueError(
                "Period length does not match quarterly, annual or year-to-date reporting"
            )
        if self.period_end.isoformat() > today_india():
            raise ValueError("Use an already ended reporting period")
        if self.metric in {"revenue", "receivables", "inventory"} and self.value < 0:
            raise ValueError("This observation cannot be negative")
        return self


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["reviewed", "rejected", "withdrawn"]
    confirmed: Literal[True]
    note: str = Field(min_length=8, max_length=1000)


class EvidenceQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(min_length=1, max_length=32)
    scope: Literal["consolidated", "standalone"] = "consolidated"
    currency: Literal["INR", "USD"] = "INR"
    frequency: Literal["quarterly", "annual"] = "quarterly"
    source_family: Literal["account_supplied", "illustrative"] = "account_supplied"
    source_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    question: str = Field(min_length=3, max_length=500)


def checked(row):
    value = json.loads(row.payload)
    content = {k: v for k, v in value.items() if k != "content_hash"}
    if value.get("content_hash") != digest(content):
        raise HTTPException(409, "Financial observation integrity check failed")
    return {"id": row.id, **value}


def store_value(row, value):
    clean = {
        k: v for k, v in value.items() if k not in {"id", "content_hash", "source"}
    }
    clean["content_hash"] = digest(clean)
    row.payload = json.dumps(clean, allow_nan=False)


def identity(value):
    return tuple(
        value[k]
        for k in (
            "symbol",
            "metric",
            "currency",
            "scope",
            "frequency",
            "period_start",
            "period_end",
            "source_family",
        )
    )


def source_value(row):
    return pdf_verified(row) if row.kind == "pdf_document" else document_json(row)


def source_hash(value):
    return value.get("content_hash") or value["file_hash"]


def source_excerpt(source, kind, page, excerpt):
    if kind == "pdf_document":
        return any(p["page"] == page and excerpt in p["text"] for p in source["pages"])
    return any(p["page"] == page and excerpt in p["text"] for p in source["excerpts"])


def provenance(value, sources):
    row = sources.get(value["document_id"])
    if not row or row.kind != value["document_kind"]:
        return {"available": False, "reason": "Source deleted or unavailable"}
    source = source_value(row)
    if source_hash(source) != value["source_hash"] or not source_excerpt(
        source, row.kind, value["page"], value["excerpt"]
    ):
        raise HTTPException(409, "The source no longer matches this observation")
    host = urlsplit(source.get("source_url", "")).hostname or ""
    illustrative = host in {
        "example.com",
        "example.org",
        "example.net",
    } or host.endswith((".example", ".invalid"))
    return {
        "available": True,
        "title": source["title"],
        "published_on": source["published_on"],
        "url": source.get("source_url"),
        "page": value["page"],
        "excerpt": value["excerpt"],
        "document_id": value["document_id"],
        "document_kind": row.kind,
        "illustrative": illustrative,
        "classification": (
            "illustrative_example"
            if illustrative
            else "account_supplied_unverified_publisher"
        ),
        "reader_path": ("/pdf-reader" if row.kind == "pdf_document" else "/documents")
        + "?symbol="
        + value["symbol"],
    }


def inventory(s, user, symbol=None):
    query = (
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == KIND)
        .order_by(Resource.created_at, Resource.id)
        .limit(LIMIT + 1)
    )
    rows = s.scalars(query).all()
    if len(rows) > LIMIT:
        raise HTTPException(409, "Observation allowance exceeded")
    values = [checked(row) for row in rows]
    if symbol:
        values = [v for v in values if v["symbol"] == symbol]
    ids = list({v["document_id"] for v in values})
    sources = (
        {
            r.id: r
            for r in s.scalars(
                select(Resource).where(
                    Resource.user_id == user.id,
                    Resource.id.in_(ids),
                    Resource.kind.in_(["pdf_document", "research_document"]),
                )
            )
        }
        if ids
        else {}
    )
    return [{**v, "source": provenance(v, sources)} for v in values]


def source_for_candidate(s, user, body):
    row = owned(s, user, body.document_id, body.document_kind)
    value = source_value(row)
    if value["symbol"] != body.symbol:
        raise HTTPException(422, "The document must belong to the selected company")
    if (
        value["published_on"] > today_india()
        or body.period_end.isoformat() > value["published_on"]
    ):
        raise HTTPException(422, "Use a published source after the reporting period")
    if not source_excerpt(value, body.document_kind, body.page, body.excerpt):
        raise HTTPException(
            422, "The excerpt must exactly match the selected source page"
        )
    return value


def candidate_value(body, source, **extra):
    value = body.model_dump(mode="json")
    host = urlsplit(source.get("source_url", "")).hostname or ""
    example = host in {"example.com", "example.org", "example.net"} or host.endswith(
        (".example", ".invalid")
    )
    value.update(
        status="candidate",
        source_hash=source_hash(source),
        normalized_value=str(body.value * SCALES[body.scale]),
        source_family="illustrative" if example else "account_supplied",
        created_at=now(),
        review_history=[],
        independently_validated=False,
        shared_market_calculations=False,
        **extra,
    )
    return value


def amount(row):
    return Decimal(row["normalized_value"]) if row else None


def change(before, after):
    if before is None or after is None:
        return {
            "absolute": None,
            "percent": None,
            "reason": "Comparable reviewed observations are missing",
        }
    delta = after - before
    return {
        "absolute": float(delta),
        "percent": float(delta / before * 100) if before > 0 else None,
        "reason": (
            None
            if before > 0
            else "Percentage growth is unavailable for a zero or negative baseline"
        ),
    }


def financial_workspace(
    values, symbol, scope, currency, frequency, source_family="account_supplied"
):
    usable = [
        v
        for v in values
        if v["status"] == "reviewed"
        and v["source"]["available"]
        and v["scope"] == scope
        and v["currency"] == currency
        and v["frequency"] == frequency
        and v["source_family"] == source_family
    ]
    groups = {}
    for v in usable:
        key = (v["period_start"], v["period_end"])
        if v["metric"] in groups.setdefault(key, {}):
            raise HTTPException(
                409, "Conflicting reviewed observations require correction"
            )
        groups[key][v["metric"]] = v
    ordered = sorted(groups, key=lambda p: (p[1], p[0]))
    latest = ordered[-1] if ordered else None
    previous = year_ago = None
    if latest:
        latest_start, latest_end = map(date.fromisoformat, latest)
        duration = (latest_end - latest_start).days
        for key in reversed(ordered[:-1]):
            start, end = map(date.fromisoformat, key)
            gap = (latest_start - end).days
            year_gap = (latest_end - end).days
            similar_length = abs((end - start).days - duration) <= 7
            if previous is None and similar_length and gap == 1:
                previous = key
            if year_ago is None and similar_length and 350 <= year_gap <= 380:
                year_ago = key
    current = groups.get(latest, {})
    prior = groups.get(previous, {})
    annual_prior = groups.get(year_ago, {})
    rows = []
    for metric, label in METRICS.items():
        a, b, c = (
            amount(current.get(metric)),
            amount(prior.get(metric)),
            amount(annual_prior.get(metric)),
        )
        rows.append(
            {
                "metric": metric,
                "label": label,
                "current": float(a) if a is not None else None,
                "previous": float(b) if b is not None else None,
                "year_ago": float(c) if c is not None else None,
                "sequential": change(b, a),
                "yearly": change(c, a),
                "observations": {
                    key: group.get(metric)
                    for key, group in [
                        ("current", current),
                        ("previous", prior),
                        ("year_ago", annual_prior),
                    ]
                },
            }
        )
    cues = []

    def cue(id, label, state, detail, formula, observation_rows):
        cues.append(
            {
                "id": id,
                "label": label,
                "status": state,
                "detail": detail,
                "formula": formula,
                "observation_ids": [r["id"] for r in observation_rows if r],
                "sources": [r["source"] for r in observation_rows if r],
            }
        )

    profit, cash = amount(current.get("net_income")), amount(current.get("cfo"))
    if profit is not None and profit > 0 and cash is not None:
        ratio = cash / profit
        cue(
            "cash_conversion",
            "Profit backed by operating cash",
            "review" if ratio < Decimal("0.8") else "within_rule",
            f"Operating cash flow / net income is {ratio:.2f}×. Review cue below 0.80×; inspect seasonality and cash-flow classification.",
            "Operating cash flow ÷ net income, same reviewed period and scope",
            [current.get("cfo"), current.get("net_income")],
        )
    else:
        cue(
            "cash_conversion",
            "Profit backed by operating cash",
            "unavailable",
            "A matching cash-flow observation and positive net income are required. Annual cash flow is never assigned to a quarter.",
            "Operating cash flow ÷ positive net income",
            [],
        )
    by_metric = {r["metric"]: r for r in rows}
    for metric in ("receivables", "inventory"):
        growth = by_metric[metric]["yearly"]["percent"]
        sales_growth = by_metric["revenue"]["yearly"]["percent"]
        if growth is not None and sales_growth is not None:
            spread = growth - sales_growth
            cue(
                metric + "_growth",
                METRICS[metric] + " versus sales",
                "review" if spread > 10 else "within_rule",
                f"Year-on-year growth exceeds revenue growth by {spread:.2f} percentage points. Review cue above 10 points; closing balances and seasonality need interpretation.",
                "Balance YoY growth % − revenue YoY growth %",
                [
                    current.get(metric),
                    annual_prior.get(metric),
                    current.get("revenue"),
                    annual_prior.get("revenue"),
                ],
            )
        else:
            cue(
                metric + "_growth",
                METRICS[metric] + " versus sales",
                "unavailable",
                "Matching year-ago balances and revenue with positive baselines are required.",
                "Balance YoY growth % − revenue YoY growth %",
                [],
            )

    def margin(group):
        sales, operating = amount(group.get("revenue")), amount(
            group.get("operating_profit")
        )
        return (
            operating / sales * 100
            if sales is not None and sales > 0 and operating is not None
            else None
        )

    m, p = margin(current), margin(annual_prior)
    if m is not None and p is not None:
        cue(
            "margin",
            "Operating margin change",
            "review" if m - p <= -2 else "within_rule",
            f"Operating margin is {m:.2f}%, changing {m-p:+.2f} percentage points year on year. Review cue at a decline of 2 points or more.",
            "Operating profit ÷ revenue × 100; current margin − year-ago margin",
            [
                current.get("operating_profit"),
                current.get("revenue"),
                annual_prior.get("operating_profit"),
                annual_prior.get("revenue"),
            ],
        )
    else:
        cue(
            "margin",
            "Operating margin change",
            "unavailable",
            "Matching operating profit and positive revenue in current and year-ago periods are required.",
            "Current operating margin % − year-ago margin %",
            [],
        )
    sector = next((row[2] for row in CATALOG if row[0] == symbol), "")
    if any(term in sector.casefold() for term in ("financial", "bank", "insurance")):
        cues = [
            {
                **c,
                "status": "not_applicable",
                "detail": "These non-financial-company cash-flow, working-capital and operating-margin rules are not applied to this sector. Sector-specific checks are not implemented.",
                "observation_ids": [],
                "sources": [],
            }
            for c in cues
        ]
    return {
        "symbol": symbol,
        "scope": scope,
        "currency": currency,
        "frequency": frequency,
        "source_family": source_family,
        "status": "available" if latest else "insufficient_evidence",
        "period": latest,
        "previous_period": previous,
        "year_ago_period": year_ago,
        "available_periods": ordered,
        "rows": rows,
        "quality_checks": cues,
        "illustrative": any(v["source"]["illustrative"] for v in usable),
        "notice": NOTICE,
        "quality_notice": "Illustrative review thresholds, not validated fraud indicators or trading signals. These checks require sector and seasonal interpretation. Financial-company cash-flow and working-capital checks may be unsuitable.",
        "source_version": digest([(v["id"], v["content_hash"]) for v in usable]),
        "disclaimer": DISCLAIMER,
    }


def router(current_user, lock_account):
    r = APIRouter(
        prefix="/api/v1/financial-evidence", tags=["Private financial evidence"]
    )

    @r.get("/catalog")
    def catalog(user=Depends(current_user)):
        return {
            "metrics": [{"id": k, "label": v} for k, v in METRICS.items()],
            "scales": SCALES,
            "limit": LIMIT,
            "notice": NOTICE,
        }

    @r.get("/observations")
    def observations(
        symbol: str = Query(min_length=1, max_length=32), user=Depends(current_user)
    ):
        with db() as s:
            return {"items": inventory(s, user, symbol), "notice": NOTICE}

    @r.post("/observations", status_code=201)
    def create(body: Candidate, user=Depends(current_user)):
        if body.symbol not in {row[0] for row in CATALOG}:
            raise HTTPException(404, "Unknown company")
        with db() as s:
            lock_account(s, user)
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.user_id == user.id, Resource.kind == KIND)
            )
            if count >= LIMIT:
                raise HTTPException(
                    429, "Private observation allowance reached: 400 per account"
                )
            source = source_for_candidate(s, user, body)
            value = candidate_value(body, source)
            if body.supersedes_id:
                predecessor = checked(owned(s, user, body.supersedes_id, KIND))
                if (
                    identity(value) != identity(predecessor)
                    or predecessor["status"] != "reviewed"
                ):
                    raise HTTPException(
                        422,
                        "A correction must replace a reviewed observation with the same metric, scope, currency and period",
                    )
                value["predecessor_hash"] = predecessor["content_hash"]
            row = Resource(
                id=str(body.document_id) + ":fin:" + uuid4().hex,
                user_id=user.id,
                kind=KIND,
            )
            store_value(row, value)
            s.add(row)
            audit(s, user.id, "financial.candidate_created", {"id": row.id})
            return checked(row)

    @r.post("/observations/{id}/review")
    def review(id: str, body: Review, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, id, KIND)
            value = checked(row)
            if value["content_hash"] != body.expected_hash:
                raise HTTPException(
                    409, "Observation changed. Refresh before reviewing."
                )
            allowed = {"candidate": {"reviewed", "rejected"}, "reviewed": {"withdrawn"}}
            if body.decision not in allowed.get(value["status"], set()):
                raise HTTPException(
                    409, "This review transition is no longer available"
                )
            if body.decision == "reviewed":
                source_for_candidate(
                    s,
                    user,
                    Candidate.model_validate(
                        {k: value[k] for k in Candidate.model_fields}
                    ),
                )
                for existing in inventory(s, user, value["symbol"]):
                    if (
                        existing["status"] == "reviewed"
                        and existing["source"]["available"]
                        and identity(existing) == identity(value)
                    ):
                        if (
                            value["supersedes_id"] != existing["id"]
                            or value.get("predecessor_hash") != existing["content_hash"]
                        ):
                            raise HTTPException(
                                409,
                                "A reviewed observation already exists. Create an explicit correction.",
                            )
                        predecessor = owned(s, user, existing["id"], KIND)
                        existing["status"] = "superseded"
                        existing["review_history"].append(
                            {
                                "decision": "superseded",
                                "at": now(),
                                "replacement_id": id,
                            }
                        )
                        store_value(predecessor, existing)
                if value["supersedes_id"]:
                    previous = checked(owned(s, user, value["supersedes_id"], KIND))
                    if (
                        previous["status"] != "superseded"
                        or previous["review_history"][-1].get("replacement_id") != id
                    ):
                        raise HTTPException(
                            409, "The observation being corrected is no longer current"
                        )
            value["status"] = body.decision
            value["review_history"].append(
                {
                    "decision": body.decision,
                    "at": now(),
                    "reviewer_id": user.id,
                    "method": "personal_source_review",
                    "note": body.note,
                }
            )
            store_value(row, value)
            audit(s, user.id, "financial." + body.decision, {"id": id})
            return checked(row)

    @r.get("/workspace")
    def workspace(
        symbol: str = Query(min_length=1, max_length=32),
        scope: Literal["consolidated", "standalone"] = "consolidated",
        currency: Literal["INR", "USD"] = "INR",
        frequency: Literal["quarterly", "annual"] = "quarterly",
        source_family: Literal["account_supplied", "illustrative"] = "account_supplied",
        user=Depends(current_user),
    ):
        with db() as s:
            return financial_workspace(
                inventory(s, user, symbol),
                symbol,
                scope,
                currency,
                frequency,
                source_family,
            )

    @r.delete("/observations/{id}")
    def remove(id: str, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, id, KIND)
            s.delete(row)
            audit(s, user.id, "financial.deleted", {"id": id})
        return {"ok": True}

    @r.post("/explain")
    def explain(body: EvidenceQuestion, user=Depends(current_user)):
        with db() as s:
            value = financial_workspace(
                inventory(s, user, body.symbol),
                body.symbol,
                body.scope,
                body.currency,
                body.frequency,
                body.source_family,
            )
        if value["source_version"] != body.source_version:
            raise HTTPException(
                409,
                "Reviewed evidence changed. Refresh this workspace before asking again.",
            )
        question = body.question.casefold()
        sources, lines, status = [], [], "answered"
        if value["status"] != "available":
            lines, status = [
                "There are no reviewed observations matching this collection, currency, period basis and scope."
            ], "insufficient_evidence"
        elif any(
            word in question
            for word in (
                "buy",
                "sell",
                "target",
                "forecast",
                "recommend",
                "allocate",
                "guarantee",
            )
        ):
            lines, status = [
                "This workspace explains private statement evidence. It cannot establish a buy/sell recommendation, price target or forecast, and does not modify the shared model score."
            ], "unsupported"
        else:
            cue = next(
                (
                    c
                    for c in value["quality_checks"]
                    if (
                        c["id"] == "cash_conversion"
                        and any(
                            t in question for t in ("cash", "conversion", "convert")
                        )
                    )
                    or (c["id"] == "margin" and "margin" in question)
                ),
                None,
            )
            metric = next(
                (
                    m
                    for m, terms in [
                        ("receivables", ("receivable",)),
                        ("inventory", ("inventory",)),
                        ("revenue", ("revenue", "sales")),
                        ("net_income", ("profit", "income", "earnings")),
                    ]
                    if any(t in question for t in terms)
                ),
                None,
            )
            if cue:
                lines, sources = [cue["detail"], "Formula: " + cue["formula"]], cue[
                    "sources"
                ]
                if cue["status"] in {"unavailable", "not_applicable"}:
                    status = "insufficient_evidence"
            elif metric:
                row = next(r for r in value["rows"] if r["metric"] == metric)
                observation = row["observations"]["current"]
                if observation:
                    lines = [
                        f"{row['label']}: {Decimal(observation['normalized_value']) / 1000000:,.6f} {body.currency} millions for {observation['period_start']} to {observation['period_end']} ({body.scope})."
                    ]
                    for label, key, basis in [
                        ("Year-on-year", "yearly", "year_ago"),
                        ("Sequential", "sequential", "previous"),
                    ]:
                        change = row[key]
                        lines.append(
                            f"{label} change: {change['percent']:.2f}%."
                            if change["percent"] is not None
                            else f"{label} change unavailable: {change['reason']}."
                        )
                        if row["observations"][basis]:
                            sources.append(row["observations"][basis]["source"])
                    sources.append(observation["source"])
                else:
                    lines, status = [
                        "A reviewed observation for this metric is unavailable in the latest reviewed period."
                    ], "insufficient_evidence"
            elif any(t in question for t in ("review", "risk", "weaken", "changed")):
                cues = [c for c in value["quality_checks"] if c["status"] == "review"]
                lines = [c["label"] + ": " + c["detail"] for c in cues] or [
                    "No configured review condition is met. This does not establish the absence of financial or market risk; inspect missing evidence and source limitations."
                ]
                sources = [source for c in cues for source in c["sources"]]
            else:
                lines, status = [
                    "Ask about revenue, net income, cash conversion, margins, receivables, inventory or current review conditions. Only the reviewed observations in this workspace are available."
                ], "unsupported"
        sources = list({digest(source): source for source in sources}.values())
        result = {
            "symbol": body.symbol,
            "question": body.question,
            "status": status,
            "answer": lines,
            "sources": sources,
            "source_version": body.source_version,
            "scope": body.scope,
            "currency": body.currency,
            "frequency": body.frequency,
            "source_family": body.source_family,
            "policy_version": "private-statements-v1",
            "illustrative": value["illustrative"],
            "notice": NOTICE,
            "disclaimer": DISCLAIMER,
        }
        result["evidence_hash"] = digest(result)
        return result

    @r.post("/worked-example", status_code=201)
    def example(user=Depends(current_user)):
        # Explicit opt-in, private synthetic records; never impersonates a real filing.
        with db() as s:
            lock_account(s, user)
            marker = user.id + ":financial-example-v1"
            if s.get(Resource, marker):
                return {"symbol": "TCS", "already_created": True, "illustrative": True}
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.user_id == user.id, Resource.kind == KIND)
            )
            docs = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(
                    Resource.user_id == user.id, Resource.kind == "research_document"
                )
            )
            if count + 30 > LIMIT or docs + 5 > 100:
                raise HTTPException(
                    429, "Not enough private capacity for this worked example"
                )
            periods = [
                (
                    "2025-07-01",
                    "2025-09-30",
                    "quarterly",
                    [1000, 200, 150, 130, 200, 50],
                ),
                (
                    "2026-04-01",
                    "2026-06-30",
                    "quarterly",
                    [1100, 220, 160, 120, 220, 70],
                ),
                (
                    "2026-07-01",
                    "2026-09-30",
                    "quarterly",
                    [1200, 180, 140, 60, 340, 80],
                ),
                ("2024-04-01", "2025-03-31", "annual", [4000, 800, 600, 550, 200, 50]),
                ("2025-04-01", "2026-03-31", "annual", [4400, 820, 620, 400, 280, 75]),
            ]
            for start, end, frequency, numbers in periods:
                id = str(uuid4())
                excerpts = [
                    {
                        "page": 1,
                        "text": f"Synthetic workflow example only. {METRICS[m]}: {v} INR millions; {start} to {end}; consolidated.",
                    }
                    for m, v in zip(METRICS, numbers)
                ]
                doc = {
                    "symbol": "TCS",
                    "title": "Synthetic statement example · " + end,
                    "kind": (
                        "quarterly_results"
                        if frequency == "quarterly"
                        else "annual_report"
                    ),
                    "source_url": "https://example.com/equityai-workflow",
                    "published_on": "2026-10-15",
                    "period_end": end,
                    "excerpts": excerpts,
                    "created_at": now(),
                    "user_authored": False,
                    "verification_status": "synthetic_worked_example",
                    "notice": DOCUMENT_NOTICE,
                }
                doc["content_hash"] = digest(doc)
                s.add(
                    Resource(
                        id=id,
                        user_id=user.id,
                        kind="research_document",
                        payload=json.dumps(doc),
                    )
                )
                for metric, number, excerpt in zip(METRICS, numbers, excerpts):
                    body = Candidate(
                        symbol="TCS",
                        metric=metric,
                        value=number,
                        scale="millions",
                        currency="INR",
                        scope="consolidated",
                        frequency=frequency,
                        period_start=start,
                        period_end=end,
                        document_id=id,
                        document_kind="research_document",
                        page=1,
                        excerpt=excerpt["text"],
                    )
                    value = candidate_value(body, doc)
                    value["status"] = "reviewed"
                    value["review_history"] = [
                        {
                            "decision": "reviewed",
                            "at": now(),
                            "method": "synthetic_worked_example",
                            "note": "Preset synthetic exercise. No human or independent validation is asserted.",
                        }
                    ]
                    row = Resource(
                        id=id + ":fin:" + uuid4().hex, user_id=user.id, kind=KIND
                    )
                    store_value(row, value)
                    s.add(row)
            s.add(
                Resource(
                    id=marker,
                    user_id=user.id,
                    kind="financial_example",
                    payload='{"illustrative":true}',
                )
            )
            audit(
                s,
                user.id,
                "financial.example_created",
                {"observations": 30, "illustrative": True},
            )
            return {"symbol": "TCS", "illustrative": True, "observations": 30}

    return r
