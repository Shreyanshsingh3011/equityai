"""Immutable, operator-attested reference comparisons. Fixtures never satisfy source gates."""

import hashlib, json, math, os, re
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse
import ipaddress
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, func
from . import market
from .data import DATASET_VERSION, current_cutoff
from .metrics import REGISTRY, CATEGORIES
from .scoring import universe
from .store import Observation, User, ProviderCredential, db, audit, now, insert_once

TARGETS = (20, 18, 15, 18, 25, 9, 6, 5, 9, 5)
REVIEW = "metric_reference_review"
WITHDRAWAL = "metric_review_withdrawal"


@lru_cache(maxsize=1)
def engine_fingerprint():
    folder = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for name in (
        "metrics.py",
        "data.py",
        "upstox.py",
        "market.py",
        "scoring.py",
        "release_validation.py",
        "assets/catalog.json",
    ):
        digest.update(name.encode())
        digest.update((folder / name).read_bytes())
    digest.update((folder.parent / "requirements.lock.txt").read_bytes())
    return digest.hexdigest()


def source_host(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError("Invalid reference hostname")
    if any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        raise ValueError("Invalid reference hostname")
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise ValueError("Use an HTTPS source URL without credentials or a fragment")
    if host == "upstox.com" or host.endswith(".upstox.com"):
        raise ValueError("Reference a source independent of the imported Upstox data")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("Use a named source rather than an IP address")
    if host == "localhost" or "." not in host:
        raise ValueError("Use a named external source")
    return host


def production_reference(host):
    return not (
        host.endswith((".test", ".invalid", ".local", ".localhost", ".example"))
        or any(
            host == name or host.endswith("." + name)
            for name in ("example.com", "example.org", "example.net")
        )
    )


class Comparison(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    symbol: str = Field(min_length=1, max_length=32)
    metric_id: str = Field(pattern=r"^\d{2}-\d{2}$")
    dataset_version: str = Field(min_length=1, max_length=150)
    as_of: date
    reference_value: float = Field(ge=-1e20, le=1e20)
    reference_unit: str = Field(min_length=1, max_length=80)
    reference_period: date
    source_name: str = Field(min_length=2, max_length=120)
    source_url: str = Field(max_length=2000)
    source_locator: str = Field(min_length=3, max_length=300)
    review_notes: str = Field(default="", max_length=2000)
    independently_sourced: bool
    absolute_tolerance: float = Field(default=0.005, ge=0, le=1e17)
    relative_tolerance: float = Field(default=0.0001, ge=0, le=0.001)

    @model_validator(mode="after")
    def validate_(self):
        source_host(self.source_url)
        if not self.independently_sourced:
            raise ValueError(
                "Confirm that the reference was independently sourced and converted to the stated unit"
            )
        if self.absolute_tolerance > max(0.01, abs(self.reference_value) * 0.001):
            raise ValueError("Absolute tolerance exceeds the rounding allowance")
        return self


def observation_context(symbol, cutoff, version):
    stock = universe(cutoff, version).get(symbol)
    if not stock:
        raise ValueError("Instrument unavailable in the selected source version")
    dataset = (
        market.fixture.load(symbol)
        if version == DATASET_VERSION
        else market.load_provider(symbol, version)
    ).as_of(cutoff)
    return stock, dataset


def candidate(symbol, metric_id, cutoff, version, prepared=None):
    if metric_id not in REGISTRY:
        raise ValueError("Unknown metric")
    stock, dataset = prepared or observation_context(symbol, cutoff, version)
    result = stock["metrics"][metric_id]
    category = int(metric_id[:2])
    period = result["as_of"] if category in (5, 6, 8, 9) else result["period_end"]
    if category == 7:
        period = dataset.ownership[-1]["period_end"] if dataset.ownership else None
    return {
        **result,
        "reference_period": period,
        "horizon": REGISTRY[metric_id].horizon,
        "source_snapshot_id": dataset.instrument.get("snapshot_id"),
    }


def comparison_values(observed, reference, absolute, relative):
    difference = abs(Decimal(str(observed)) - Decimal(str(reference)))
    allowed = max(
        Decimal(str(absolute)), abs(Decimal(str(reference))) * Decimal(str(relative))
    )
    return float(difference), float(allowed), difference <= allowed


def rows_and_withdrawals(session):
    records = list(
        session.scalars(
            select(Observation)
            .where(Observation.field == REVIEW)
            .order_by(Observation.published_at.desc(), Observation.id.desc())
            .limit(10001)
        )
    )
    withdrawn = {
        json.loads(value)["receipt_id"]
        for value in session.scalars(
            select(Observation.payload).where(Observation.field == WITHDRAWAL)
        )
    }
    return records[:10000], withdrawn, len(records) > 10000


def summary(session):
    rows, withdrawn, truncated = rows_and_withdrawals(session)
    latest = {}
    history = []
    fingerprint = engine_fingerprint()
    for row in rows:
        value = json.loads(row.payload)
        history.append({"id": row.id, **value, "withdrawn": row.id in withdrawn})
        if value["engine_fingerprint"] == fingerprint:
            latest.setdefault(
                (value["symbol"], value["metric_id"]),
                value | {"withdrawn": row.id in withdrawn},
            )
    accepted = {
        v["metric_id"]
        for v in latest.values()
        if v["passed"] and v["source_eligible"] and not v["withdrawn"]
    }
    categories = [
        {
            "category": name,
            "required": required,
            "compared_indicators": sum(id.startswith(f"{i:02d}-") for id in accepted),
        }
        for i, (name, required) in enumerate(zip(CATEGORIES, TARGETS), 1)
    ]
    complete = not truncated and all(
        c["compared_indicators"] >= c["required"] for c in categories
    )
    return {
        "engine_fingerprint": fingerprint,
        "required_indicators": sum(TARGETS),
        "compared_indicators": len(accepted),
        "categories": categories,
        "source_comparisons_complete": complete,
        "production_ready": False,
        "truncated": truncated,
        "records": history[:200],
        "record_count_shown": min(len(rows), 10000),
        "note": "Counts represent operator-attested comparisons against independent references, not an independent audit. Demo comparisons never count. Other operational and commercial release gates remain separate.",
    }


def router(admin):
    r = APIRouter(prefix="/api/v1/admin")

    @r.get("/release")
    def release(user=Depends(admin)):
        from .security import delivery_status
        from .grounded_ai import configuration, auth_token
        from .rate_limit import backend

        with db() as session:
            result = summary(session)
            owner_count = session.scalar(
                select(func.count()).select_from(User).where(User.role == "admin")
            )
            connected = session.get(ProviderCredential, "upstox") is not None
        return {
            **result,
            "market": market.state(),
            "services": {
                "owner_account": owner_count > 0,
                "upstox_connection": connected,
                "provider_active": market.state()["mode"] == "upstox_internal",
                "email_delivery": delivery_status() == "smtp",
                "model_credentials": bool(auth_token()),
                "model_enabled": bool(configuration()["enabled"]),
                "shared_request_limits": backend() == "database",
            },
            "remaining": [
                "Source mappings and comparison references require review",
                "Real email delivery must be tested after configuration",
                "Live model quality must be evaluated after explicit enablement",
                "Commercial, privacy and operational reviews remain required",
            ],
        }

    @r.get("/validation/candidates")
    def candidates(symbol: str, as_of: date | None = None, user=Depends(admin)):
        current = market.state()
        cutoff = as_of.isoformat() if as_of else current_cutoff()
        if cutoff < "2013-01-01" or cutoff > current_cutoff():
            raise HTTPException(422, "Cutoff outside available history")
        try:
            prepared = observation_context(symbol, cutoff, current["version"])
            items = [
                candidate(symbol, id, cutoff, current["version"], prepared)
                for id in REGISTRY
            ]
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc))
        return {
            "symbol": symbol,
            "as_of": cutoff,
            "dataset_version": current["version"],
            "market_mode": current["mode"],
            "engine_fingerprint": engine_fingerprint(),
            "items": items,
        }

    @r.post("/validation")
    def compare(body: Comparison, user=Depends(admin)):
        current = market.state()
        if body.dataset_version != current["version"]:
            raise HTTPException(
                409, "Source version changed. Reload the observations before comparing."
            )
        cutoff = body.as_of.isoformat()
        if cutoff < "2013-01-01" or cutoff > current_cutoff():
            raise HTTPException(422, "Cutoff outside available history")
        try:
            value = candidate(body.symbol, body.metric_id, cutoff, body.dataset_version)
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc))
        if value["value"] is None or value["validity_status"] != "valid":
            raise HTTPException(422, "Only a valid observed value can be compared")
        if body.reference_unit != value["unit"]:
            raise HTTPException(
                422, "Reference unit must match the observation exactly"
            )
        if body.reference_period.isoformat() != value["reference_period"]:
            raise HTTPException(
                422, "Reference period must match the observed period/session"
            )
        difference, allowed, passed = comparison_values(
            value["value"],
            body.reference_value,
            body.absolute_tolerance,
            body.relative_tolerance,
        )
        eligible = (
            value["data_status"] != "simulated"
            and bool(value["source_snapshot_id"])
            and current["mode"] == "upstox_internal"
            and production_reference(source_host(body.source_url))
        )
        payload = {
            **body.model_dump(mode="json"),
            "observed_value": value["value"],
            "source_snapshot_id": value["source_snapshot_id"],
            "source_refs": value["source_refs"],
            "data_status": value["data_status"],
            "engine_fingerprint": engine_fingerprint(),
            "difference": difference,
            "allowed_difference": allowed,
            "passed": bool(passed),
            "source_eligible": bool(eligible),
            "reviewer_id": user.id,
        }
        id = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        created = now()
        with db() as session:
            if session.get(
                Observation, hashlib.sha256(("withdraw:" + id).encode()).hexdigest()
            ):
                raise HTTPException(
                    409, "Add fresh review notes when replacing a withdrawn comparison"
                )
            inserted = insert_once(
                session,
                Observation,
                {
                    "id": id,
                    "instrument_id": body.symbol,
                    "field": REVIEW,
                    "payload": json.dumps(
                        payload | {"recorded_at": created}, allow_nan=False
                    ),
                    "published_at": created,
                },
            )
            if inserted:
                audit(
                    session,
                    user.id,
                    "metric.reference_compared",
                    {
                        "receipt_id": id,
                        "metric_id": body.metric_id,
                        "passed": bool(passed),
                        "source_eligible": bool(eligible),
                    },
                )
        return {
            "id": id,
            "duplicate": not inserted,
            **payload,
            "counts_towards_source_target": bool(passed and eligible),
        }

    class Withdrawal(BaseModel):
        reason: str = Field(min_length=5, max_length=500)

    @r.post("/validation/{id}/withdraw")
    def withdraw(id: str, body: Withdrawal, user=Depends(admin)):
        with db() as session:
            row = session.get(Observation, id)
            if not row or row.field != REVIEW:
                raise HTTPException(404, "Comparison not found")
            key = hashlib.sha256(("withdraw:" + id).encode()).hexdigest()
            created = now()
            inserted = insert_once(
                session,
                Observation,
                {
                    "id": key,
                    "instrument_id": row.instrument_id,
                    "field": WITHDRAWAL,
                    "payload": json.dumps(
                        {
                            "receipt_id": id,
                            "reason": body.reason,
                            "reviewer_id": user.id,
                        }
                    ),
                    "published_at": created,
                },
            )
            if inserted:
                audit(
                    session,
                    user.id,
                    "metric.reference_withdrawn",
                    {"receipt_id": id, "reason": body.reason},
                )
        return {"withdrawn": True, "duplicate": not inserted}

    return r
