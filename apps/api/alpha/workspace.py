"""Private investor workspace and version-pinned company comparisons.

Uses the existing owner-scoped resource store; no new tables or public grants.
Journal edits compare the original payload in SQL to prevent lost updates.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, func, update, delete

from .store import Resource, Usage, db, audit, now, uid, insert_once
from .data import current_cutoff
from .market import state
from .scoring import universe, score, summary
from .stock_chat import verified_receipt, DISCLAIMER

NOTE_KIND = "research_note"
MAX_NOTES = 200


class NoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(min_length=1, max_length=32, pattern=r"^[A-Z0-9&.\-]+$")
    title: str = Field(min_length=1, max_length=120)
    thesis: str = Field(default="", max_length=6000)
    risks: str = Field(default="", max_length=3000)
    status: Literal["exploring", "reviewing", "archived"] = "exploring"
    review_on: date | None = None
    evidence_id: str | None = Field(default=None, max_length=128)

    @field_validator("symbol", mode="before")
    @classmethod
    def normalize_symbol(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class NoteEdit(NoteBody):
    revision: int = Field(ge=1)


class ComparisonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbols: list[str] = Field(min_length=2, max_length=4)
    model: Literal["long_term", "swing"] = "long_term"
    as_of: date | None = None

    @field_validator("symbols")
    @classmethod
    def unique_symbols(cls, values):
        values = [v.strip().upper() for v in values]
        if len(set(values)) != len(values):
            raise ValueError("Choose distinct companies")
        return values


def note_json(row):
    return {"id": row.id, "created_at": row.created_at, **json.loads(row.payload)}


def owned_note(session, user, note_id):
    row = session.get(Resource, str(note_id))
    if not row or row.user_id != user.id or row.kind != NOTE_KIND:
        raise HTTPException(404, "Research note not found")
    return row


def evidence_link(session, user, evidence_id, symbol):
    if not evidence_id:
        return None
    row = session.get(Resource, evidence_id)
    if not row or row.user_id != user.id or row.kind != "stock_chat":
        raise HTTPException(404, "Saved research answer not found")
    receipt = verified_receipt(row.payload)
    if receipt["symbol"] != symbol:
        raise HTTPException(422, "Evidence must belong to the note's company")
    return {
        "id": row.id,
        "conversation_id": receipt["conversation_id"],
        "evidence_hash": receipt["evidence_hash"],
        "dataset_version": receipt["dataset_version"],
        "as_of": receipt["as_of"],
        "data_status": receipt["data_status"],
        "question": receipt["question"],
    }


def note_payload(session, user, body, revision):
    # Validate against identifiers without calculating the entire analytics universe.
    from .data import CATALOG

    if body.symbol not in {item[0] for item in CATALOG}:
        raise HTTPException(404, "Instrument not found")
    return {
        **body.model_dump(mode="json", exclude={"revision", "evidence_id"}),
        "evidence": evidence_link(session, user, body.evidence_id, body.symbol),
        "revision": revision,
        "updated_at": now(),
        "user_authored": True,
    }


def router(current_user):
    r = APIRouter(prefix="/api/v1", tags=["Investor workspace"])

    @r.get("/workspace")
    def workspace(user=Depends(current_user)):
        with db() as s:
            counts = dict(
                s.execute(
                    select(Resource.kind, func.count())
                    .where(Resource.user_id == user.id)
                    .group_by(Resource.kind)
                ).all()
            )
            notes = s.scalars(
                select(Resource)
                .where(Resource.user_id == user.id, Resource.kind == NOTE_KIND)
                .order_by(Resource.created_at.desc(), Resource.id.desc())
                .limit(5)
            ).all()
            # Short chat summaries are projected and grouped in SQL, not loaded as evidence blobs.
            from .stock_chat import conversation_query

            chats = (
                s.execute(
                    conversation_query(user.id, None, s.bind.dialect.name, limit=5)
                )
                .mappings()
                .all()[:5]
            )
            return {
                "counts": {
                    "watchlist": counts.get("watchlist", 0),
                    "alerts": counts.get("alert", 0),
                    "screens": counts.get("screen", 0),
                    "notes": counts.get(NOTE_KIND, 0),
                    "saved_answers": counts.get("stock_chat", 0),
                },
                "notes": [note_json(row) for row in notes],
                "conversations": [dict(row) for row in chats],
                "generated_at": now(),
            }

    @r.get("/journal")
    def notes(user=Depends(current_user)):
        with db() as s:
            rows = s.scalars(
                select(Resource)
                .where(Resource.user_id == user.id, Resource.kind == NOTE_KIND)
                .order_by(Resource.created_at.desc(), Resource.id.desc())
                .limit(MAX_NOTES)
            ).all()
            return {
                "items": [note_json(row) for row in rows],
                "limit": MAX_NOTES,
                "disclaimer": DISCLAIMER,
            }

    @r.post("/journal", status_code=201)
    def create_note(body: NoteBody, user=Depends(current_user)):
        with db() as s:
            payload = note_payload(s, user, body, 1)
            counter = "journal-count:" + user.id
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.user_id == user.id, Resource.kind == NOTE_KIND)
            )
            insert_once(
                s,
                Usage,
                {
                    "id": counter,
                    "user_id": user.id,
                    "day": "all",
                    "feature": "research_notes",
                    "count": count,
                },
            )
            accepted = s.execute(
                update(Usage)
                .where(Usage.id == counter, Usage.count < MAX_NOTES)
                .values(count=Usage.count + 1)
            ).rowcount
            if accepted != 1:
                raise HTTPException(
                    403, "Journal limit reached: export or delete an old note"
                )
            row = Resource(
                id=uid(),
                user_id=user.id,
                kind=NOTE_KIND,
                payload=json.dumps(payload, allow_nan=False),
            )
            s.add(row)
            s.flush()
            audit(
                s,
                user.id,
                "research_note.created",
                {"id": row.id, "symbol": body.symbol},
            )
            return note_json(row)

    @r.put("/journal/{note_id}")
    def edit_note(note_id: UUID, body: NoteEdit, user=Depends(current_user)):
        # Resource IDs are 32 hex characters; accept conventional UUID spelling too.
        with db() as s:
            row = owned_note(s, user, note_id.hex)
            old = row.payload
            if json.loads(old)["revision"] != body.revision:
                raise HTTPException(
                    409, "This note changed in another window. Reload before editing."
                )
            payload = note_payload(s, user, body, body.revision + 1)
            changed = s.execute(
                update(Resource)
                .where(
                    Resource.id == row.id,
                    Resource.user_id == user.id,
                    Resource.payload == old,
                )
                .values(payload=json.dumps(payload, allow_nan=False))
            ).rowcount
            if changed != 1:
                raise HTTPException(
                    409, "This note changed in another window. Reload before editing."
                )
            audit(
                s,
                user.id,
                "research_note.updated",
                {"id": row.id, "revision": payload["revision"]},
            )
            return {"id": row.id, "created_at": row.created_at, **payload}

    @r.delete("/journal/{note_id}")
    def delete_note(
        note_id: UUID, revision: int = Query(ge=1), user=Depends(current_user)
    ):
        with db() as s:
            row = owned_note(s, user, note_id.hex)
            if json.loads(row.payload)["revision"] != revision:
                raise HTTPException(409, "This note changed. Reload before deleting.")
            changed = s.execute(
                delete(Resource).where(
                    Resource.id == row.id,
                    Resource.user_id == user.id,
                    Resource.payload == row.payload,
                )
            ).rowcount
            if changed != 1:
                raise HTTPException(409, "This note changed. Reload before deleting.")
            s.execute(
                update(Usage)
                .where(Usage.id == "journal-count:" + user.id, Usage.count > 0)
                .values(count=Usage.count - 1)
            )
            audit(s, user.id, "research_note.deleted", {"id": row.id})
            return {"ok": True}

    @r.post("/research/compare")
    def compare(body: ComparisonBody):
        current = state()
        cutoff = body.as_of.isoformat() if body.as_of else current_cutoff()
        if cutoff < "2013-01-01" or cutoff > current_cutoff():
            raise HTTPException(422, "Cutoff outside available history")
        data = universe(cutoff, current["version"])
        if any(symbol not in data for symbol in body.symbols):
            raise HTTPException(404, "Instrument not found")
        items = [
            {
                **summary(data[symbol]),
                # The comparison shows factors; detailed metric receipts remain
                # available on the company and chat pages, without repeating them here.
                "analysis": {
                    key: value
                    for key, value in score(
                        symbol, body.model, cutoff, current["version"]
                    ).items()
                    if key != "metric_details"
                },
            }
            for symbol in body.symbols
        ]
        return {
            "items": items,
            "model": body.model,
            "as_of": cutoff,
            "dataset_version": current["version"],
            "data_status": current["status"],
            "cross_sector": len({item["sector"] for item in items}) > 1,
            "disclaimer": DISCLAIMER,
            "limitations": [
                "Scores use sector peers; cross-sector rankings are not directly comparable.",
                "A lower valuation ratio does not establish that a business is undervalued.",
                "Unavailable inputs remain null and reduce coverage.",
            ],
        }

    return r
