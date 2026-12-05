"""Private source references and reproducible comparisons of saved research receipts."""

import hashlib
import ipaddress
import json
import re
from datetime import date
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    TypeAdapter,
    field_validator,
    model_validator,
)
from sqlalchemy import JSON, cast, func, select, type_coerce, delete
from .data import CATALOG
from .stock_chat import DISCLAIMER, verified_receipt
from .store import Resource, audit, db, now

KIND = "research_document"
LIMIT = 100
NOTICE = "Investor-added reference and excerpts. EquityAI has not fetched, authenticated or independently verified this document. Excerpts do not change calculated market observations."


class Excerpt(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    page: int = Field(ge=1, le=10000)
    text: str = Field(min_length=2, max_length=2000)


class DocumentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(pattern=r"^[A-Z0-9&.\-]{1,32}$")
    title: str = Field(min_length=2, max_length=160)
    kind: str = Field(pattern=r"^(annual_report|quarterly_results|announcement|other)$")
    source_url: str = Field(min_length=10, max_length=2000)
    published_on: date
    period_end: date | None = None
    excerpts: list[Excerpt] = Field(default_factory=list, max_length=20)

    @field_validator("source_url")
    @classmethod
    def public_https(cls, value):
        try:
            parsed = TypeAdapter(HttpUrl).validate_python(value)
            url = urlsplit(value)
            host = parsed.host or ""
            if (
                url.scheme != "https"
                or not host
                or url.username
                or url.password
                or url.port not in (None, 443)
                or any(c.isspace() or ord(c) < 32 for c in value)
                or "\\" in value
            ):
                raise ValueError()
            if "." not in host or host.endswith((".local", ".localhost", ".internal")):
                raise ValueError()
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                address = None
            if address is not None and not address.is_global:
                raise ValueError()
        except ValueError:
            raise ValueError(
                "Use a public HTTPS source link without credentials"
            ) from None
        # Links are never fetched by the server. DNS is not resolved or trusted.
        return value

    @model_validator(mode="after")
    def dates_and_size(self):
        if self.period_end and self.period_end > self.published_on:
            raise ValueError("Reporting period must not follow publication")
        if sum(len(row.text) for row in self.excerpts) > 20000:
            raise ValueError("Use at most 20,000 excerpt characters per reference")
        return self


class CompareBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    before_id: str = Field(min_length=1, max_length=128)
    after_id: str = Field(min_length=1, max_length=128)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def document_json(row):
    value = json.loads(row.payload)
    original = {key: item for key, item in value.items() if key != "content_hash"}
    if value.get("content_hash") != digest(original):
        raise HTTPException(409, "Saved reference integrity check failed")
    return {"id": row.id, **value}


def owned(session, user, id, kind):
    row = session.scalar(
        select(Resource).where(
            Resource.id == str(id), Resource.user_id == user.id, Resource.kind == kind
        )
    )
    if row is None:
        raise HTTPException(404, "Saved research item not found")
    return row


def compare_receipts(before, after):
    for key in ["symbol", "policy_version", "illustrative", "data_status"]:
        if before[key] != after[key]:
            raise HTTPException(
                422, "Choose the same company, evidence policy and source type"
            )
    if before["parameters"]["horizon"] != after["parameters"]["horizon"]:
        raise HTTPException(422, "Choose analyses with the same investment horizon")
    if before["id"] == after["id"]:
        raise HTTPException(422, "Choose two different saved answers")
    if (
        before["as_of"] > after["as_of"]
        or before["generated_at"] > after["generated_at"]
    ):
        raise HTTPException(422, "Choose the earlier analysis first")
    if any(value.get("status") != "answered" for value in [before, after]):
        raise HTTPException(422, "Choose two supported research answers")
    left = {row["id"]: row for row in before["evidence"]}
    right = {row["id"]: row for row in after["evidence"]}
    observations = []
    for id in sorted(left.keys() | right.keys()):
        a, b = left.get(id), right.get(id)
        comparable = bool(
            a
            and b
            and a["value"] is not None
            and b["value"] is not None
            and a["validity_status"] == b["validity_status"] == "valid"
            and a["unit"] == b["unit"]
            and a["formula"] == b["formula"]
        )
        changed = any(
            (a or {}).get(key) != (b or {}).get(key)
            for key in [
                "value",
                "unit",
                "validity_status",
                "reason",
                "period_end",
                "as_of",
                "source_refs",
                "source_snapshot_id",
                "formula",
            ]
        )
        observations.append(
            {
                "id": id,
                "name": (b or a)["name"],
                "before": a,
                "after": b,
                "changed": changed,
                "comparable": comparable,
                "delta": b["value"] - a["value"] if comparable else None,
                "period_changed": (a or {}).get("period_end")
                != (b or {}).get("period_end"),
            }
        )
    parameter_changes = [
        {
            "parameter": key,
            "before": before["parameters"][key],
            "after": after["parameters"][key],
        }
        for key in ["bullish_above", "bearish_below", "minimum_coverage"]
        if before["parameters"][key] != after["parameters"][key]
    ]
    rules = lambda value: [
        {key: row[key] for key in ["metric_id", "operator", "threshold"]}
        for row in value["parameters"]["criteria"]
    ]
    if rules(before) != rules(after):
        parameter_changes.append(
            {"parameter": "criteria", "before": rules(before), "after": rules(after)}
        )
    summary = lambda value: {
        key: value[key]
        for key in [
            "id",
            "symbol",
            "as_of",
            "generated_at",
            "dataset_version",
            "data_status",
            "view",
            "evidence_hash",
            "parameters",
        ]
    } | {"score": value["score"]["score"]}
    return {
        "before": summary(before),
        "after": summary(after),
        "observations": observations,
        "parameter_changes": parameter_changes,
        "changed_observations": sum(row["changed"] for row in observations),
        "source_version_changed": before["dataset_version"] != after["dataset_version"],
        "disclaimer": DISCLAIMER,
        "notice": "Differences describe two saved snapshots, not proof of why a price or conclusion changed. Changed questions can include different metrics. Period changes, source revisions and parameter edits must be considered separately. No current observations are recalculated.",
    }


def router(current_user, lock_account):
    r = APIRouter(prefix="/api/v1", tags=["Research library"])

    @r.get("/documents")
    def documents(
        symbol: str = Query(min_length=1, max_length=32), user=Depends(current_user)
    ):
        with db() as s:
            payload = (
                type_coerce(Resource.payload, JSON)
                if s.bind.dialect.name == "sqlite"
                else cast(Resource.payload, JSON)
            )
            rows = s.scalars(
                select(Resource)
                .where(
                    Resource.user_id == user.id,
                    Resource.kind == KIND,
                    payload["symbol"].as_string() == symbol,
                )
                .order_by(Resource.created_at.desc(), Resource.id.desc())
                .limit(LIMIT)
            ).all()
            return {
                "items": [document_json(row) for row in rows],
                "limit": LIMIT,
                "notice": NOTICE,
                "disclaimer": DISCLAIMER,
            }

    @r.post("/documents", status_code=201)
    def create_document(body: DocumentBody, user=Depends(current_user)):
        if body.symbol not in {row[0] for row in CATALOG}:
            raise HTTPException(404, "Company not found")
        with db() as s:
            lock_account(s, user)
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.user_id == user.id, Resource.kind == KIND)
            )
            if count >= LIMIT:
                raise HTTPException(429, "Reference limit reached: 100 per account")
            value = {
                **body.model_dump(mode="json"),
                "created_at": now(),
                "user_authored": True,
                "verification_status": "investor_added_unverified",
                "notice": NOTICE,
            }
            value["content_hash"] = digest(value)
            row = Resource(
                id=str(uuid4()),
                user_id=user.id,
                kind=KIND,
                payload=json.dumps(value, allow_nan=False),
            )
            s.add(row)
            audit(
                s,
                user.id,
                "document.created",
                {"resource_id": row.id, "content_hash": value["content_hash"]},
            )
            return document_json(row)

    @r.delete("/documents/{document_id}")
    def delete_document(document_id: UUID, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, document_id, KIND)
            from .commitments import delete_source_dependents

            delete_source_dependents(s, user, document_id)
            from .research_boards import delete_source_dependents as delete_board_notes

            delete_board_notes(s, user, document_id)
            from .operating_metrics import delete_source_dependents as delete_operating

            delete_operating(s, user, document_id)
            s.delete(row)
            s.execute(
                delete(Resource).where(
                    Resource.user_id == user.id,
                    Resource.kind == "financial_observation",
                    Resource.id.like(str(document_id) + ":fin:%"),
                )
            )
            audit(s, user.id, "document.deleted", {"resource_id": str(document_id)})
            return {"ok": True}

    @r.get("/documents/search")
    def search_documents(
        symbol: str = Query(min_length=1, max_length=32),
        q: str = Query(min_length=2, max_length=160),
        user=Depends(current_user),
    ):
        terms = list(dict.fromkeys(re.findall(r"\w+", q.casefold())))
        if not terms or len(terms) > 8:
            raise HTTPException(422, "Search with one to eight words")
        values = documents(symbol, user)["items"]
        hits = []
        for value in values:
            for excerpt in value["excerpts"]:
                if all(term in excerpt["text"].casefold() for term in terms):
                    hits.append(
                        {
                            "document_id": value["id"],
                            "title": value["title"],
                            "page": excerpt["page"],
                            "text": excerpt["text"],
                            "source_url": value["source_url"],
                            "published_on": value["published_on"],
                            "period_end": value["period_end"],
                            "content_hash": value["content_hash"],
                        }
                    )
        return {
            "items": hits[:20],
            "total_matches": len(hits),
            "notice": "Literal matches in your saved excerpts only. This is not a generated answer or a search of the full document.",
            "disclaimer": DISCLAIMER,
        }

    @r.get("/research-changes/answers")
    def answers(
        symbol: str = Query(min_length=1, max_length=32), user=Depends(current_user)
    ):
        with db() as s:
            payload = (
                type_coerce(Resource.payload, JSON)
                if s.bind.dialect.name == "sqlite"
                else cast(Resource.payload, JSON)
            )
            fields = [
                "symbol",
                "question",
                "generated_at",
                "as_of",
                "dataset_version",
                "view",
                "illustrative",
            ]
            rows = (
                s.execute(
                    select(
                        Resource.id,
                        *[payload[key].as_string().label(key) for key in fields]
                    )
                    .where(
                        Resource.user_id == user.id,
                        Resource.kind == "stock_chat",
                        payload["symbol"].as_string() == symbol,
                    )
                    .order_by(Resource.created_at.desc(), Resource.id.desc())
                    .limit(100)
                )
                .mappings()
                .all()
            )
            return {
                "items": [dict(row) for row in rows],
                "limit": 100,
                "disclaimer": DISCLAIMER,
            }

    @r.post("/research-changes/compare")
    def compare(body: CompareBody, user=Depends(current_user)):
        with db() as s:
            before = verified_receipt(
                owned(s, user, body.before_id, "stock_chat").payload
            )
            after = verified_receipt(
                owned(s, user, body.after_id, "stock_chat").payload
            )
            return compare_receipts(before, after)

    return r
