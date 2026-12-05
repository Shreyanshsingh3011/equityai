"""Idempotent in-app price, score and reviewed-event alerts."""

import json
from sqlalchemy import select
from .store import db, Resource, Observation, now, audit
from .market import state
from .scoring import universe, score


def evaluate(payload, created_at, session):
    kind = payload.get("kind", "price")
    symbol = payload["symbol"]
    if payload.get("market_mode", state()["mode"]) != state()["mode"]:
        return {"evaluation_status": "source_changed", "evaluated_at": now()}, False
    if symbol not in universe():
        return {"evaluation_status": "symbol_unavailable", "evaluated_at": now()}, False
    if kind == "event":
        events = session.scalars(
            select(Observation)
            .where(
                Observation.instrument_id == symbol,
                Observation.field == "company_event",
                Observation.published_at <= now(),
            )
            .order_by(Observation.published_at.desc())
            .limit(100)
        ).all()
        matches = [(row, json.loads(row.payload)) for row in events]
        matches = [
            (row, value)
            for row, value in matches
            if value.get("market_mode") == state()["mode"]
            and value.get("retrieved_at", "") >= created_at
            and (
                payload["event_type"] == "any"
                or value.get("event_type") == payload["event_type"]
            )
        ]
        if not matches:
            return {"evaluation_status": "watching", "evaluated_at": now()}, False
        row, value = matches[0]
        return {
            "evaluation_status": "matched",
            "event_id": row.id,
            "event_headline": value["headline"],
            "event_source_url": value["source_url"],
            "evaluated_at": now(),
        }, True
    value = (
        universe()[symbol]["price"]
        if kind == "price"
        else score(symbol, payload.get("model", "long_term"))["score"]
    )
    threshold = payload["price"] if kind == "price" else payload["score_threshold"]
    met = value is not None and (
        value > threshold if payload["op"] == "above" else value < threshold
    )
    return {
        "observed_price": universe()[symbol]["price"],
        "observed_value": value,
        "evaluation_status": "unavailable" if value is None else "evaluated",
        "evaluated_at": now(),
    }, met


def evaluate_all(user_id=None):
    changed = 0
    with db() as s:
        query = select(Resource).where(Resource.kind == "alert")
        if user_id:
            query = query.where(Resource.user_id == user_id)
        for row in s.scalars(query):
            payload = json.loads(row.payload)
            updates, met = evaluate(payload, row.created_at, s)
            newly = met and not payload.get("triggered", False)
            payload.update(updates)
            payload["triggered"] = payload.get("triggered", False) or met
            if newly:
                payload["triggered_at"] = now()
                audit(
                    s,
                    row.user_id,
                    "alert.triggered",
                    {
                        "alert_id": row.id,
                        "kind": payload.get("kind", "price"),
                        "data_status": state()["status"],
                    },
                )
                changed += 1
            row.payload = json.dumps(payload)
    return changed
