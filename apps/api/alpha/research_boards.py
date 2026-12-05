"""Private research grids and competitive-advantage evidence notebooks."""

from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import JSON, cast, delete, func, select, type_coerce

from . import financial_evidence as financial
from .commitments import Citation, cite
from .data import CATALOG
from .portfolio_review import today_india
from .research_library import digest, owned
from .stock_chat import DISCLAIMER
from .store import Resource, audit, db, now

BOARD = "research_board"
NOTE = "research_board_note"
NOTICE = "Private investor interpretations linked to exact source excerpts. No generated synthesis, moat rating, investment recommendation or independent source validation is asserted."
TEMPLATES = {
    "company_grid": [
        (
            "business",
            "Business drivers",
            "What drives revenue and operating performance?",
        ),
        (
            "pricing",
            "Pricing power",
            "What supports or challenges the ability to maintain prices?",
        ),
        (
            "customers",
            "Customers",
            "What is known about customer concentration and dependence?",
        ),
        (
            "capital",
            "Capital allocation",
            "How is capital reinvested, distributed or financed?",
        ),
        (
            "risk",
            "Counter-evidence",
            "Which reported facts could weaken the research case?",
        ),
        (
            "changes",
            "What changed?",
            "What changed in the business, guidance or reported risks?",
        ),
    ],
    "moat": [
        (
            "switching",
            "Switching costs",
            "What makes switching difficult, and what evidence challenges that?",
        ),
        (
            "network",
            "Network effects",
            "Does participation improve the product for other users? What limits this?",
        ),
        (
            "cost",
            "Cost advantage",
            "Is a cost advantage supported by evidence and durable?",
        ),
        (
            "intangible",
            "Brand & intangibles",
            "What evidence supports pricing power, brand, patents or other intangible advantages?",
        ),
        (
            "scale",
            "Efficient scale",
            "What supports market structure advantages, and what could attract competition?",
        ),
        (
            "threats",
            "Threats & erosion",
            "What counter-evidence suggests a claimed advantage could weaken?",
        ),
    ],
}


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(pattern=r"^[a-z0-9_]{2,40}$")
    label: str = Field(min_length=2, max_length=80)
    prompt: str = Field(min_length=8, max_length=240)


class BoardBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=3, max_length=100)
    template: Literal["company_grid", "moat"]
    symbols: list[str] = Field(min_length=1, max_length=4)
    questions: list[Question] = Field(min_length=1, max_length=6)
    review_on: date | None = None

    @model_validator(mode="after")
    def distinct(self):
        if len(set(self.symbols)) != len(self.symbols) or (
            self.template == "company_grid" and len(self.symbols) < 2
        ):
            raise ValueError(
                "Use distinct companies; comparison grids require two to four"
            )
        if len({q.key for q in self.questions}) != len(self.questions):
            raise ValueError("Question keys must be unique")
        if (
            self.review_on
            and not 0
            <= (self.review_on - date.fromisoformat(today_india())).days
            <= 3653
        ):
            raise ValueError("Choose today or a review date within ten years")
        return self


class NoteBody(Citation):
    request_id: UUID = Field(default_factory=uuid4)
    symbol: str = Field(min_length=1, max_length=32)
    question_key: str = Field(pattern=r"^[a-z0-9_]{2,40}$")
    stance: Literal["support", "challenge", "context"]
    interpretation: str = Field(min_length=12, max_length=1200)
    as_of: date
    confirmed: Literal[True]
    observation_id: str | None = Field(default=None, min_length=1, max_length=128)
    supersedes_id: str | None = Field(default=None, min_length=1, max_length=128)


class NoteAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=8, max_length=1000)


class BoardReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    conclusion: str = Field(min_length=12, max_length=1500)
    confirmed: Literal[True]
    next_review_on: date | None = None

    @model_validator(mode="after")
    def next_date(self):
        if (
            self.next_review_on
            and not 1
            <= (self.next_review_on - date.fromisoformat(today_india())).days
            <= 3653
        ):
            raise ValueError(
                "Choose a future review date within ten years, or clear the schedule"
            )
        return self


class ChangesBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: str = Field(pattern=r"^[a-f0-9]{64}$")


class MemoBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: str = Field(pattern=r"^[a-f0-9]{64}$")
    symbols: list[str] | None = Field(default=None, min_length=1, max_length=4)

    @model_validator(mode="after")
    def distinct(self):
        if self.symbols and len(set(self.symbols)) != len(self.symbols):
            raise ValueError("Choose distinct companies")
        return self


def board_rows(s, user):
    rows = s.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == BOARD)
        .order_by(Resource.created_at.desc(), Resource.id.desc())
        .limit(21)
    ).all()
    if len(rows) > 20:
        raise HTTPException(409, "Board inventory exceeds its allowance")
    return [financial.checked(row) for row in rows]


def board_notes(s, user, board_id):
    payload = (
        type_coerce(Resource.payload, JSON)
        if s.bind.dialect.name == "sqlite"
        else cast(Resource.payload, JSON)
    )
    rows = s.scalars(
        select(Resource)
        .where(
            Resource.user_id == user.id,
            Resource.kind == NOTE,
            payload["board_id"].as_string() == str(board_id),
        )
        .order_by(Resource.created_at, Resource.id)
        .limit(401)
    ).all()
    if len(rows) > 400:
        raise HTTPException(409, "Board note inventory exceeds its allowance")
    values = [financial.checked(row) for row in rows]
    ids = {v["document_id"] for v in values}
    sources = (
        {
            row.id: row
            for row in s.scalars(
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
        {v["id"]: v for v in financial.inventory(s, user)}
        if any(v.get("observation_id") for v in values)
        else {}
    )
    result = []
    for value in values:
        source = financial.provenance(value, sources)
        observation = observations.get(value.get("observation_id"))
        current = source["available"] and (
            not value.get("observation_id")
            or bool(
                observation
                and observation["status"] == "reviewed"
                and observation["source"]["available"]
                and observation["content_hash"] == value.get("observation_hash")
            )
        )
        result.append({**value, "source": source, "evidence_current": current})
    return result


def read_board(s, user, id):
    value = financial.checked(owned(s, user, id, BOARD))
    notes = board_notes(s, user, id)
    evidence_version = digest(
        [(v["id"], v["content_hash"], v["evidence_current"]) for v in notes]
    )
    cells = []
    for question in value["questions"]:
        for symbol in value["symbols"]:
            active = [
                n
                for n in notes
                if n["question_key"] == question["key"]
                and n["symbol"] == symbol
                and n["status"] == "active"
            ]
            cells.append(
                {
                    "symbol": symbol,
                    "question_key": question["key"],
                    "notes": active,
                    "status": (
                        "evidence_recorded"
                        if any(n["evidence_current"] for n in active)
                        else "evidence_changed" if active else "missing_evidence"
                    ),
                }
            )
    latest = value["reviews"][-1] if value["reviews"] else None
    review_current = bool(latest and latest["evidence_version"] == evidence_version)
    return {
        **value,
        "cells": cells,
        "note_history": notes,
        "evidence_version": evidence_version,
        "version": digest([value["content_hash"], evidence_version]),
        "coverage": {
            "cells": len(cells),
            "with_current_evidence": sum(
                c["status"] == "evidence_recorded" for c in cells
            ),
            "missing": sum(c["status"] == "missing_evidence" for c in cells),
            "changed": sum(c["status"] == "evidence_changed" for c in cells),
        },
        "latest_review_current": review_current,
        "change_baseline_available": bool(latest and latest.get("evidence_baseline")),
        "needs_review": bool(
            (latest and not review_current)
            or (value.get("review_on") and value["review_on"] <= today_india())
        ),
        "notice": NOTICE,
        "disclaimer": DISCLAIMER,
    }


def delete_source_dependents(s, user, document_id):
    s.execute(
        delete(Resource).where(
            Resource.user_id == user.id,
            Resource.kind == NOTE,
            Resource.id.like(str(document_id) + ":rn:%"),
        )
    )


def due_reviews(s, user):
    result = []
    for value in board_rows(s, user):
        if value["reviews"] or (
            value.get("review_on") and value["review_on"] <= today_india()
        ):
            view = read_board(s, user, value["id"])
            if view["needs_review"]:
                result.append(
                    {
                        "id": value["id"],
                        "title": value["title"],
                        "template": value["template"],
                        "symbols": value["symbols"],
                        "review_on": value.get("review_on"),
                        "reason": (
                            "Evidence changed since the conclusion"
                            if value["reviews"] and not view["latest_review_current"]
                            else "Scheduled review is due"
                        ),
                    }
                )
    return result


def router(current_user, lock_account):
    r = APIRouter(prefix="/api/v1/research-boards", tags=["Private research grids"])

    @r.get("/templates")
    def templates(user=Depends(current_user)):
        return {
            "items": [
                {
                    "id": key,
                    "questions": [
                        {"key": k, "label": label, "prompt": prompt}
                        for k, label, prompt in rows
                    ],
                }
                for key, rows in TEMPLATES.items()
            ],
            "notice": NOTICE,
        }

    @r.get("")
    def boards(user=Depends(current_user)):
        with db() as s:
            # The picker needs metadata, not every saved conclusion and digest.
            fields = (
                "id",
                "title",
                "template",
                "symbols",
                "questions",
                "review_on",
                "created_at",
            )
            return {
                "items": [
                    {k: value[k] for k in fields} for value in board_rows(s, user)
                ],
                "limit": 20,
                "notice": NOTICE,
            }

    @r.post("", status_code=201)
    def create(body: BoardBody, user=Depends(current_user)):
        if any(symbol not in {row[0] for row in CATALOG} for symbol in body.symbols):
            raise HTTPException(404, "Unknown company")
        id = str(body.request_id)
        payload = body.model_dump(mode="json")
        request_hash = digest(payload)
        with db() as s:
            lock_account(s, user)
            if s.get(Resource, id):
                existing = financial.checked(owned(s, user, id, BOARD))
                if existing["request_hash"] != request_hash:
                    raise HTTPException(
                        409, "Request ID already names a different board"
                    )
                return existing
            if (
                s.scalar(
                    select(func.count())
                    .select_from(Resource)
                    .where(Resource.user_id == user.id, Resource.kind == BOARD)
                )
                >= 20
            ):
                raise HTTPException(429, "Private limit: 20 research boards")
            payload.update(
                created_at=now(),
                reviews=[],
                request_hash=request_hash,
                independently_validated=False,
            )
            row = Resource(id=id, user_id=user.id, kind=BOARD)
            financial.store_value(row, payload)
            s.add(row)
            audit(
                s,
                user.id,
                "research_board.created",
                {"id": id, "template": body.template},
            )
            return financial.checked(row)

    @r.get("/{id}")
    def detail(id: UUID, user=Depends(current_user)):
        with db() as s:
            return read_board(s, user, id)

    @r.get("/{id}/export")
    def export(id: UUID, user=Depends(current_user)):
        with db() as s:
            value = read_board(s, user, id)
        result = {
            "board": value,
            "exported_at": now(),
            "notice": "Private export containing source excerpts and personal interpretations. Preserve source rights when sharing.",
            "disclaimer": DISCLAIMER,
        }
        result["export_hash"] = digest(result)
        return result

    @r.post("/{id}/changes")
    def changes(id: UUID, body: ChangesBody, user=Depends(current_user)):
        from .evidence_changes import compare

        with db() as s:
            lock_account(s, user)
            board = read_board(s, user, id)
            if body.expected_version != board["version"]:
                raise HTTPException(
                    409, "Evidence changed. Refresh the board before comparing."
                )
            return compare(board, now())

    @r.post("/{id}/memo")
    def memo(id: UUID, body: MemoBody, user=Depends(current_user)):
        from .research_memo import build

        with db() as s:
            # Serialize the snapshot with note/source/observation mutations.
            lock_account(s, user)
            board = read_board(s, user, id)
            if body.expected_version != board["version"]:
                raise HTTPException(
                    409, "Evidence changed. Refresh the board before building a memo."
                )
            symbols = body.symbols or board["symbols"]
            if any(symbol not in board["symbols"] for symbol in symbols):
                raise HTTPException(422, "Choose companies belonging to this board")
            return build(board, symbols, now())

    @r.post("/{id}/notes", status_code=201)
    def add_note(id: UUID, body: NoteBody, user=Depends(current_user)):
        note_id = str(body.document_id) + ":rn:" + body.request_id.hex
        payload = {**body.model_dump(mode="json"), "board_id": str(id)}
        request_hash = digest(payload)
        with db() as s:
            lock_account(s, user)
            root = financial.checked(owned(s, user, id, BOARD))
            if s.get(Resource, note_id):
                existing = financial.checked(owned(s, user, note_id, NOTE))
                if existing["request_hash"] != request_hash:
                    raise HTTPException(
                        409, "Request ID already names a different evidence note"
                    )
                return existing
            if body.symbol not in root["symbols"] or body.question_key not in {
                q["key"] for q in root["questions"]
            }:
                raise HTTPException(
                    422, "Choose a company and question belonging to this board"
                )
            if (
                s.scalar(
                    select(func.count())
                    .select_from(Resource)
                    .where(Resource.user_id == user.id, Resource.kind == NOTE)
                )
                >= 400
            ):
                raise HTTPException(
                    429, "Private limit: 400 evidence notes including history"
                )
            source = cite(s, user, body, body.symbol)
            if not source["published_on"] <= body.as_of.isoformat() <= today_india():
                raise HTTPException(
                    422,
                    "Evidence date must be on or after publication and no later than today",
                )
            current = board_notes(s, user, id)
            active = [
                v
                for v in current
                if v["status"] == "active"
                and v["symbol"] == body.symbol
                and v["question_key"] == body.question_key
            ]
            if body.supersedes_id:
                predecessor = owned(s, user, body.supersedes_id, NOTE)
                old = financial.checked(predecessor)
                if old["status"] != "active" or any(
                    old[k] != payload[k] for k in ("board_id", "symbol", "question_key")
                ):
                    raise HTTPException(
                        409, "A correction must replace an active note in the same cell"
                    )
                old.update(
                    status="superseded", superseded_at=now(), replacement_id=note_id
                )
                financial.store_value(predecessor, old)
            elif len(active) >= 4:
                raise HTTPException(
                    429, "Use at most four active evidence notes per cell"
                )
            observation = None
            if body.observation_id:
                observation = financial.checked(
                    owned(s, user, body.observation_id, financial.KIND)
                )
                if (
                    observation["status"] != "reviewed"
                    or observation["symbol"] != body.symbol
                    or observation["document_id"] != str(body.document_id)
                    or observation["document_kind"] != body.document_kind
                    or observation["page"] != body.page
                    or observation["source_hash"] != financial.source_hash(source)
                ):
                    raise HTTPException(
                        422,
                        "Use a current reviewed observation from the selected company and source",
                    )
            payload.update(
                status="active",
                created_at=now(),
                source_hash=financial.source_hash(source),
                observation_hash=observation["content_hash"] if observation else None,
                request_hash=request_hash,
                independently_validated=False,
            )
            row = Resource(id=note_id, user_id=user.id, kind=NOTE)
            financial.store_value(row, payload)
            s.add(row)
            audit(
                s,
                user.id,
                "research_board.note_added",
                {"id": note_id, "board_id": str(id)},
            )
            return financial.checked(row)

    @r.post("/{id}/review")
    def review(id: UUID, body: BoardReview, user=Depends(current_user)):
        from .evidence_changes import snapshot

        with db() as s:
            lock_account(s, user)
            row = owned(s, user, id, BOARD)
            value = financial.checked(row)
            view = read_board(s, user, id)
            if body.expected_version != view["version"]:
                raise HTTPException(
                    409,
                    "Board evidence changed. Refresh before recording a conclusion.",
                )
            if len(value["reviews"]) >= 20:
                raise HTTPException(
                    429, "Private limit: 20 conclusion snapshots per board"
                )
            value["reviews"].append(
                {
                    "conclusion": body.conclusion,
                    "created_at": now(),
                    "evidence_version": view["evidence_version"],
                    "reviewer_id": user.id,
                    "coverage": view["coverage"],
                    "evidence_baseline": snapshot(view),
                    "independently_validated": False,
                }
            )
            value["review_on"] = (
                body.next_review_on.isoformat() if body.next_review_on else None
            )
            financial.store_value(row, value)
            audit(s, user.id, "research_board.reviewed", {"id": str(id)})
            return financial.checked(row)

    @r.post("/notes/{note_id}/withdraw")
    def withdraw(note_id: str, body: NoteAction, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, note_id, NOTE)
            value = financial.checked(row)
            if (
                value["content_hash"] != body.expected_hash
                or value["status"] != "active"
            ):
                raise HTTPException(409, "This note changed or is no longer active")
            value.update(
                status="withdrawn", withdrawn_at=now(), withdrawal_reason=body.reason
            )
            financial.store_value(row, value)
            audit(s, user.id, "research_board.note_withdrawn", {"id": note_id})
            return financial.checked(row)

    @r.delete("/notes/{note_id}")
    def remove_note(note_id: str, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            s.delete(owned(s, user, note_id, NOTE))
            audit(s, user.id, "research_board.note_deleted", {"id": note_id})
        return {"ok": True}

    @r.delete("/{id}")
    def remove(id: UUID, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            s.delete(owned(s, user, id, BOARD))
            payload = (
                type_coerce(Resource.payload, JSON)
                if s.bind.dialect.name == "sqlite"
                else cast(Resource.payload, JSON)
            )
            s.execute(
                delete(Resource).where(
                    Resource.user_id == user.id,
                    Resource.kind == NOTE,
                    payload["board_id"].as_string() == str(id),
                )
            )
            audit(s, user.id, "research_board.deleted", {"id": str(id)})
        return {"ok": True}

    return r
