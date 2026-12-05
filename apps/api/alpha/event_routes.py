"""Append-only owner supplied announcements with explicit source references."""

import hashlib, json
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from .store import db, Observation, audit, now, insert_once
from .market import state
from .alerts import evaluate_all


class EventBody(BaseModel):
    symbol: str = Field(max_length=32)
    event_type: Literal[
        "earnings", "dividend", "board_meeting", "split", "bonus", "other"
    ]
    headline: str = Field(min_length=5, max_length=500)
    source_url: str = Field(max_length=2000)
    published_at: datetime
    internal_use_attested: bool

    @model_validator(mode="after")
    def validate_(self):
        url = urlparse(self.source_url)
        if url.scheme != "https" or not url.netloc or url.username or url.password:
            raise ValueError("An HTTPS source reference is required")
        if not self.internal_use_attested:
            raise ValueError("Attest permission to use this source internally")
        if self.published_at.tzinfo is None or self.published_at > datetime.now(
            timezone.utc
        ):
            raise ValueError("Use a past publication time with an explicit timezone")
        return self


def router(admin, require_symbol):
    r = APIRouter(prefix="/api/v1/admin/events")

    @r.get("")
    def events(user=Depends(admin)):
        with db() as s:
            rows = s.scalars(
                select(Observation)
                .where(Observation.field == "company_event")
                .order_by(Observation.published_at.desc())
                .limit(200)
            ).all()
            return {
                "items": [
                    {"id": row.id, **json.loads(row.payload)}
                    for row in rows
                    if json.loads(row.payload).get("market_mode") == state()["mode"]
                ]
            }

    @r.post("")
    def record(body: EventBody, user=Depends(admin)):
        require_symbol(body.symbol)
        payload = body.model_dump(mode="json") | {
            "retrieved_at": now(),
            "market_mode": state()["mode"],
            "data_status": (
                "simulated" if state()["mode"] == "demo" else "operator_supplied"
            ),
            "quality_flags": [
                "OPERATOR_SUPPLIED_SOURCE_NOT_INDEPENDENTLY_CORROBORATED"
            ],
            "licence_tag": "internal_development_only",
        }
        fingerprint = {
            k: payload[k]
            for k in (
                "symbol",
                "event_type",
                "headline",
                "source_url",
                "published_at",
                "market_mode",
            )
        }
        id = hashlib.sha256(
            json.dumps(fingerprint, sort_keys=True).encode()
        ).hexdigest()
        with db() as s:
            inserted = insert_once(
                s,
                Observation,
                {
                    "id": id,
                    "instrument_id": body.symbol,
                    "field": "company_event",
                    "payload": json.dumps(payload),
                    "published_at": body.published_at.astimezone(
                        timezone.utc
                    ).isoformat(),
                },
            )
            if inserted:
                audit(
                    s,
                    user.id,
                    "event.recorded",
                    {"event_id": id, "source_url": body.source_url},
                )
        evaluate_all()
        return {
            "id": id,
            "duplicate": not inserted,
            "data_status": payload["data_status"],
        }

    return r
