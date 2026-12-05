"""Account-private, source-linked management statements and outcome reviews."""

import json
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, cast, delete, func, select, type_coerce

from . import financial_evidence as financial
from .data import CATALOG
from .portfolio_review import today_india
from .research_library import digest, owned
from .stock_chat import DISCLAIMER
from .store import Resource, audit, db, now

KIND = "management_commitment"
ASSESSMENT = "commitment_assessment"
NOTICE = "Investor-recorded statements and personal outcome reviews. No management honesty score, publisher authentication or independent validation is asserted."


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    document_id: UUID
    document_kind: Literal["research_document", "pdf_document"]
    page: int = Field(ge=1, le=10000)
    excerpt: str = Field(min_length=2, max_length=2000)


class NumericTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    metric: Literal[
        "revenue", "operating_profit", "net_income", "cfo", "receivables", "inventory"
    ]
    operator: Literal["gte", "lte"]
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

    @model_validator(mode="after")
    def period(self):
        low, high = {"quarterly": (70, 105), "annual": (350, 380), "ytd": (140, 310)}[
            self.frequency
        ]
        if not low <= (self.period_end - self.period_start).days + 1 <= high:
            raise ValueError("Target dates must match its reporting basis")
        if self.metric in {"revenue", "receivables", "inventory"} and self.value < 0:
            raise ValueError("This target metric cannot be negative")
        return self


class Statement(Citation):
    request_id: UUID = Field(default_factory=uuid4)
    symbol: str = Field(pattern=r"^[A-Z0-9&.\-]{1,32}$")
    label: str = Field(min_length=3, max_length=120)
    speaker: str = Field(min_length=2, max_length=100)
    category: Literal["guidance", "aspiration"]
    statement_on: date
    due_on: date
    target: NumericTarget | None = None

    @model_validator(mode="after")
    def dates(self):
        if (
            self.statement_on.isoformat() > today_india()
            or not 0 <= (self.due_on - self.statement_on).days <= 3653
        ):
            raise ValueError(
                "Use a past statement date and a review deadline within ten years"
            )
        if self.target and (
            self.target.period_end <= self.statement_on
            or self.target.period_end > self.due_on
        ):
            raise ValueError(
                "A numeric target must end after the statement and on or before its review deadline"
            )
        return self


class Outcome(Citation):
    request_id: UUID = Field(default_factory=uuid4)
    expected_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["met", "partially_met", "not_met", "changed", "not_assessable"]
    note: str = Field(min_length=12, max_length=1500)
    confirmed: Literal[True]
    actual_observation_id: str | None = Field(
        default=None, min_length=1, max_length=128
    )


class Archive(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=8, max_length=1000)


def cite(s, user, body, symbol):
    row = owned(s, user, body.document_id, body.document_kind)
    source = financial.source_value(row)
    if source["symbol"] != symbol or source["published_on"] > today_india():
        raise HTTPException(422, "Use an already published source for this company")
    if not financial.source_excerpt(
        source, body.document_kind, body.page, body.excerpt
    ):
        raise HTTPException(
            422, "The excerpt must match the selected source page exactly"
        )
    return source


def sealed(row):
    return financial.checked(row)


def save(row, value):
    financial.store_value(row, value)


def records(s, user, symbol=None):
    roots = s.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == KIND)
        .order_by(Resource.created_at, Resource.id)
        .limit(101)
    ).all()
    events = s.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == ASSESSMENT)
        .order_by(Resource.created_at, Resource.id)
        .limit(501)
    ).all()
    if len(roots) > 100 or len(events) > 500:
        raise HTTPException(409, "Commitment inventory exceeds its private allowance")
    values = [sealed(row) for row in roots]
    if symbol:
        values = [v for v in values if v["symbol"] == symbol]
    root_ids = {v["id"] for v in values}
    events = [sealed(row) for row in events]
    events = [v for v in events if v["commitment_id"] in root_ids]
    ids = {v["document_id"] for v in values + events}
    sources = (
        {
            r.id: r
            for r in s.scalars(
                select(Resource).where(
                    Resource.user_id == user.id,
                    Resource.id.in_(ids),
                    Resource.kind.in_(["research_document", "pdf_document"]),
                )
            )
        }
        if ids
        else {}
    )
    observations = (
        financial.inventory(s, user, symbol)
        if any(v.get("target") for v in values)
        else []
    )
    obs_by_id = {v["id"]: v for v in observations}
    result = []
    for value in values:
        evidence = financial.provenance(value, sources)
        target = value.get("target")
        actual = None
        if target:
            matching = [
                v
                for v in observations
                if v["status"] == "reviewed"
                and v["source"]["available"]
                and v["source"]["illustrative"] == evidence.get("illustrative")
                and all(
                    v[k] == target[k]
                    for k in (
                        "metric",
                        "currency",
                        "scope",
                        "frequency",
                        "period_start",
                        "period_end",
                    )
                )
            ]
            if len(matching) > 1:
                raise HTTPException(
                    409, "Conflicting reviewed outcomes require correction"
                )
            if matching:
                actual = matching[0]
        condition = None
        if actual:
            a, t = (
                Decimal(actual["normalized_value"]),
                Decimal(target["value"]) * financial.SCALES[target["scale"]],
            )
            condition = a >= t if target["operator"] == "gte" else a <= t
        history = []
        for event in events:
            if event["commitment_id"] != value["id"]:
                continue
            source = financial.provenance(event, sources)
            linked = obs_by_id.get(event.get("actual_observation_id"))
            valid = (
                evidence["available"]
                and source["available"]
                and (
                    not event.get("actual_observation_id")
                    or bool(
                        linked
                        and linked["status"] == "reviewed"
                        and linked["source"]["available"]
                        and linked["content_hash"]
                        == event.get("actual_observation_hash")
                    )
                )
            )
            history.append({**event, "source": source, "evidence_current": valid})
        latest = history[-1] if history else None
        needs_review = value["status"] == "open" and (
            not evidence["available"]
            or bool(latest and not latest["evidence_current"])
            or (
                value["due_on"] <= today_india()
                and (not latest or latest["decision"] == "not_assessable")
            )
        )
        version = digest(
            [
                value["content_hash"],
                [(v["id"], v["content_hash"]) for v in history],
                actual["content_hash"] if actual else None,
            ]
        )
        result.append(
            {
                **value,
                "source": evidence,
                "target_condition": condition,
                "actual": actual,
                "assessments": history,
                "version": version,
                "needs_review": needs_review,
                "current_decision": (
                    latest["decision"]
                    if latest and latest["evidence_current"]
                    else "needs_review" if latest else "awaiting_evidence"
                ),
            }
        )
    return result


def delete_source_dependents(s, user, document_id):
    """No orphaned quotes or assessments when a source is deleted."""
    root_ids = list(
        s.scalars(
            select(Resource.id).where(
                Resource.user_id == user.id,
                Resource.kind == KIND,
                Resource.id.like(str(document_id) + ":cm:%"),
            )
        )
    )
    payload = (
        type_coerce(Resource.payload, JSON)
        if s.bind.dialect.name == "sqlite"
        else cast(Resource.payload, JSON)
    )
    if root_ids:
        s.execute(
            delete(Resource).where(
                Resource.user_id == user.id,
                Resource.kind == ASSESSMENT,
                payload["commitment_id"].as_string().in_(root_ids),
            )
        )
    s.execute(
        delete(Resource).where(
            Resource.user_id == user.id,
            Resource.kind.in_([KIND, ASSESSMENT]),
            Resource.id.like(str(document_id) + ":%"),
        )
    )


def router(current_user, lock_account):
    r = APIRouter(prefix="/api/v1/commitments", tags=["Management statements"])

    @r.get("")
    def list_commitments(
        symbol: str = Query(min_length=1, max_length=32), user=Depends(current_user)
    ):
        with db() as s:
            return {
                "items": records(s, user, symbol),
                "notice": NOTICE,
                "disclaimer": DISCLAIMER,
            }

    @r.post("", status_code=201)
    def create(body: Statement, user=Depends(current_user)):
        if body.symbol not in {row[0] for row in CATALOG}:
            raise HTTPException(404, "Unknown company")
        payload = body.model_dump(mode="json")
        request_hash = digest(payload)
        id = str(body.document_id) + ":cm:" + body.request_id.hex
        with db() as s:
            lock_account(s, user)
            previous = s.get(Resource, id)
            if previous:
                value = sealed(owned(s, user, id, KIND))
                if value["request_hash"] != request_hash:
                    raise HTTPException(
                        409, "Request ID was already used for a different statement"
                    )
                return value
            if (
                s.scalar(
                    select(func.count())
                    .select_from(Resource)
                    .where(Resource.user_id == user.id, Resource.kind == KIND)
                )
                >= 100
            ):
                raise HTTPException(429, "Private limit: 100 management statements")
            source = cite(s, user, body, body.symbol)
            if body.statement_on.isoformat() > source["published_on"]:
                raise HTTPException(
                    422, "Statement date must not follow source publication"
                )
            if (
                body.target
                and source["published_on"] > body.target.period_end.isoformat()
            ):
                raise HTTPException(
                    422,
                    "Original guidance must be published on or before the target period ends",
                )
            payload.update(
                status="open",
                source_hash=financial.source_hash(source),
                created_at=now(),
                request_hash=request_hash,
                independently_validated=False,
            )
            row = Resource(id=id, user_id=user.id, kind=KIND)
            save(row, payload)
            s.add(row)
            audit(s, user.id, "commitment.created", {"id": id})
            return sealed(row)

    @r.post("/{id}/assess", status_code=201)
    def assess(id: str, body: Outcome, user=Depends(current_user)):
        event_id = str(body.document_id) + ":ca:" + body.request_id.hex
        request_hash = digest({"commitment_id": id, **body.model_dump(mode="json")})
        with db() as s:
            lock_account(s, user)
            previous = s.get(Resource, event_id)
            if previous:
                event = sealed(owned(s, user, event_id, ASSESSMENT))
                if event["request_hash"] != request_hash:
                    raise HTTPException(
                        409, "Request ID was already used for a different assessment"
                    )
                return event
            root = sealed(owned(s, user, id, KIND))
            view = next(v for v in records(s, user, root["symbol"]) if v["id"] == id)
            if (
                view["version"] != body.expected_version
                or root["status"] != "open"
                or not view["source"]["available"]
            ):
                raise HTTPException(
                    409,
                    "Statement or outcome evidence changed. Refresh before assessing.",
                )
            if (
                len(view["assessments"]) >= 20
                or s.scalar(
                    select(func.count())
                    .select_from(Resource)
                    .where(Resource.user_id == user.id, Resource.kind == ASSESSMENT)
                )
                >= 500
            ):
                raise HTTPException(429, "Private assessment allowance reached")
            source = cite(s, user, body, root["symbol"])
            if (
                str(body.document_id) == root["document_id"]
                or source["published_on"] <= view["source"]["published_on"]
            ):
                raise HTTPException(
                    422,
                    "Use a different outcome document published after the original source",
                )
            actual = view["actual"]
            if root["target"] and body.decision in {"met", "not_met", "partially_met"}:
                if (
                    not actual
                    or body.actual_observation_id != actual["id"]
                    or actual["document_id"] != str(body.document_id)
                    or actual["source_hash"] != financial.source_hash(source)
                ):
                    raise HTTPException(
                        422,
                        "Select the matching current reviewed observation and its original outcome document",
                    )
                if (body.decision == "met" and not view["target_condition"]) or (
                    body.decision in {"not_met", "partially_met"}
                    and view["target_condition"]
                ):
                    raise HTTPException(
                        422,
                        "Outcome decision conflicts with the reviewed target comparison",
                    )
            elif body.actual_observation_id:
                raise HTTPException(
                    422,
                    "Link a numeric observation only when assessing a numeric target outcome",
                )
            payload = {
                **body.model_dump(mode="json"),
                "commitment_id": id,
                "symbol": root["symbol"],
                "source_hash": financial.source_hash(source),
                "actual_observation_hash": (
                    actual["content_hash"] if body.actual_observation_id else None
                ),
                "request_hash": request_hash,
                "created_at": now(),
                "reviewer_id": user.id,
                "review_method": "personal_outcome_review",
                "independently_validated": False,
            }
            row = Resource(id=event_id, user_id=user.id, kind=ASSESSMENT)
            save(row, payload)
            s.add(row)
            audit(
                s, user.id, "commitment.assessed", {"id": id, "assessment_id": event_id}
            )
            return sealed(row)

    @r.post("/{id}/archive")
    def archive(id: str, body: Archive, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, id, KIND)
            value = sealed(row)
            view = next(v for v in records(s, user, value["symbol"]) if v["id"] == id)
            if view["version"] != body.expected_version or value["status"] != "open":
                raise HTTPException(409, "Statement changed. Refresh before archiving.")
            value.update(
                status="archived", archived_at=now(), archive_reason=body.reason
            )
            save(row, value)
            audit(s, user.id, "commitment.archived", {"id": id})
            return sealed(row)

    @r.delete("/{id}")
    def remove(id: str, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, id, KIND)
            s.delete(row)
            payload = (
                type_coerce(Resource.payload, JSON)
                if s.bind.dialect.name == "sqlite"
                else cast(Resource.payload, JSON)
            )
            s.execute(
                delete(Resource).where(
                    Resource.user_id == user.id,
                    Resource.kind == ASSESSMENT,
                    payload["commitment_id"].as_string() == id,
                )
            )
            audit(s, user.id, "commitment.deleted", {"id": id})
        return {"ok": True}

    return r
