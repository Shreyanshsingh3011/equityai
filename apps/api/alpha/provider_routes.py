"""Operator-only connection, ingestion, activation and source-health APIs."""

import hashlib, json, time
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, ConfigDict
from sqlalchemy import select, func
from .store import (
    db,
    ProviderCredential,
    MarketPointer,
    MarketSnapshot,
    Job,
    Resource,
    User,
    audit,
    uid,
    now,
    insert_once,
)
from .security import encrypt
from . import market, upstox
from .scoring import universe, score
from .metrics import REGISTRY


def run_ingestion_job(id):
    from sqlalchemy import update
    from datetime import datetime, timedelta, timezone

    with db() as s:
        job = s.get(Job, id, with_for_update=True)
        if not job or job.kind != "upstox_sync":
            raise ValueError("Ingestion job not found")
        if job.status == "complete":
            return {"job_id": id, "status": "complete", "duplicate": True}
        payload = json.loads(job.payload)
        if job.status == "running" and payload.get("_lease_until", "9999") > now():
            return {"job_id": id, "status": "running"}
        if job.attempts >= 3:
            raise ValueError("Job exhausted its retries")
        job.status = "running"
        job.attempts += 1
        payload["_lease_until"] = (
            datetime.now(timezone.utc) + timedelta(minutes=10)
        ).isoformat()
        payload["_lease_id"] = uid()
        job.payload = json.dumps(payload)
    try:
        dataset, refs = upstox.sync(payload["symbol"])
        with db() as s:
            claimed = s.get(Job, id, with_for_update=True)
            if json.loads(claimed.payload).get("_lease_id") != payload["_lease_id"]:
                return {"job_id": id, "status": "claim_expired"}
            snapshot_id = market.save_snapshot(s, payload["user_id"], dataset, refs)
            job = s.get(Job, id)
            job.status = "complete"
            job.error = ""
            current = s.get(Resource, "market:active")
            if current:
                control = json.loads(current.payload)
                if control["mode"] != "demo":
                    control["version"] = "upstox:" + now()
                    market.record_version(s,control)
                    current.payload = json.dumps(control)
        market.invalidate()
        return {
            "job_id": id,
            "status": "complete",
            "symbol": payload["symbol"],
            "snapshot_id": snapshot_id,
            "price_bars": len(dataset.bars),
            "financial_periods": len(dataset.financials),
        }
    except Exception as e:
        with db() as s:
            job = s.get(Job, id)
            if json.loads(job.payload).get("_lease_id") == payload["_lease_id"]:
                job.status = "dead_letter" if job.attempts >= 3 else "retry"
                job.error = type(e).__name__ + ": " + str(e)[:250]
        raise ValueError("Upstox sync failed: " + str(e)[:250]) from None


def router(admin, current_user, require_symbol):
    r = APIRouter(prefix="/api/v1")

    class Connection(BaseModel):
        access_token: SecretStr = Field(min_length=20, max_length=10000)
        internal_development_only: bool

    class SyncRequest(BaseModel):
        symbols: list[str] = Field(min_length=1, max_length=50)

    class ModeRequest(BaseModel):
        mode: str = Field(pattern="^(demo|upstox_internal)$")

    class SnapshotRequest(BaseModel):
        symbol: str
        model: str = Field(default="long_term", pattern="^(long_term|swing)$")

    @r.get("/admin/providers")
    def status(user=Depends(admin)):
        with db() as s:
            row = s.get(ProviderCredential, "upstox")
            snapshots = s.execute(
                select(MarketPointer.symbol, MarketSnapshot.retrieved_at).join(
                    MarketSnapshot, MarketPointer.snapshot_id == MarketSnapshot.id
                )
            ).all()
        return {
            "active_market": market.state(),
            "upstox": {
                "connected": bool(row),
                "metadata": json.loads(row.metadata_json) if row else None,
            },
            "synced_symbols": [
                {"symbol": symbol, "retrieved_at": retrieved}
                for symbol, retrieved in snapshots
            ],
            "allowed_use": "internal_development_only",
            "commercial_display_enabled": False,
        }

    @r.post("/admin/providers/upstox/connect")
    def connect(body: Connection, user=Depends(admin)):
        if not body.internal_development_only:
            raise HTTPException(
                422,
                "Only internal development access is enabled for this Upstox integration",
            )
        token = body.access_token.get_secret_value()
        client = upstox.UpstoxClient(token)
        try:
            client.get("/v2/fundamentals/INE467B01029/profile")
        except (ValueError, Exception) as e:
            raise HTTPException(
                422,
                "Could not verify Upstox access. Check token validity and fundamentals entitlement.",
            ) from None
        finally:
            client.close()
        with db() as s:
            row = s.get(ProviderCredential, "upstox")
            metadata = {
                "status": "connected",
                "allowed_use": "internal_development_only",
                "verified_at": now(),
                "configured_by": user.id,
            }
            encrypted = encrypt(token)
            if row:
                row.encrypted_secret = encrypted
                row.metadata_json = json.dumps(metadata)
                row.updated_at = now()
            else:
                s.add(
                    ProviderCredential(
                        id="upstox",
                        encrypted_secret=encrypted,
                        metadata_json=json.dumps(metadata),
                    )
                )
            audit(
                s,
                user.id,
                "provider.upstox_connected",
                {"allowed_use": "internal_development_only"},
            )
        return {"connected": True, "allowed_use": "internal_development_only"}

    @r.post("/admin/providers/upstox/sync")
    def queue_sync(body: SyncRequest, user=Depends(admin)):
        symbols = list(dict.fromkeys(s.strip().upper() for s in body.symbols))
        if any(not s or len(s) > 32 for s in symbols):
            raise HTTPException(422, "Invalid symbol")
        with db() as s:
            if not s.get(ProviderCredential, "upstox"):
                raise HTTPException(422, "Connect Upstox first")
            ids = []
            for symbol in symbols:
                id = uid()
                ids.append(id)
                s.add(
                    Job(
                        id=id,
                        kind="upstox_sync",
                        payload=json.dumps({"symbol": symbol, "user_id": user.id}),
                    )
                )
            audit(s, user.id, "provider.sync_queued", {"symbols": symbols, "jobs": ids})
        return {"jobs": ids, "status": "pending"}

    @r.post("/admin/providers/jobs/{id}/run")
    def run_job(id: str, user=Depends(admin)):
        try:
            return run_ingestion_job(id)
        except ValueError as e:
            raise HTTPException(422, str(e))

    @r.post("/admin/providers/activate")
    def activate(body: ModeRequest, user=Depends(admin)):
        try:
            with db() as s:
                value = market.activate(s, user.id, body.mode)
        except ValueError as e:
            raise HTTPException(422, str(e))
        market.invalidate()
        return value

    @r.post("/research/snapshots")
    def snapshot(body: SnapshotRequest, user=Depends(current_user)):
        require_symbol(body.symbol)
        result = score(body.symbol, body.model)
        id = hashlib.sha256(
            f'{user.id}:{body.symbol}:{result["as_of"]}:{body.model}:{market.state()["version"]}'.encode()
        ).hexdigest()
        payload = {
            "symbol": body.symbol,
            "snapshot": result,
            "dataset_version": market.state()["version"],
            "created_at": now(),
        }
        with db() as s:
            inserted = insert_once(
                s,
                Resource,
                {
                    "id": id,
                    "user_id": user.id,
                    "kind": "score_snapshot",
                    "payload": json.dumps(payload),
                    "created_at": now(),
                },
            )
            if inserted:
                audit(
                    s,
                    user.id,
                    "score.snapshot_saved",
                    {"symbol": body.symbol, "snapshot_id": id},
                )
        return {"id": id, "duplicate": not inserted, **payload}

    @r.get("/research/history")
    def history(symbol: str, model: str = "long_term", user=Depends(current_user)):
        if model not in ("long_term", "swing"):
            raise HTTPException(422, "Unknown score model")
        require_symbol(symbol)
        with db() as s:
            rows = s.scalars(
                select(Resource)
                .where(Resource.user_id == user.id, Resource.kind == "score_snapshot")
                .order_by(Resource.created_at.desc())
                .limit(200)
            ).all()
        values = [
            {"id": row.id, **json.loads(row.payload)}
            for row in rows
            if json.loads(row.payload)["symbol"] == symbol
            and json.loads(row.payload)["snapshot"]["model"] == model
            and json.loads(row.payload)["dataset_version"].split(":")[0]
            == market.state()["version"].split(":")[0]
        ]
        changes = []
        if (
            len(values) > 1
            and values[0]["snapshot"]["model_version"]
            == values[1]["snapshot"]["model_version"]
        ):
            latest, prior = values[0]["snapshot"], values[1]["snapshot"]
            for factor, current in latest["contributions"].items():
                previous = prior["contributions"].get(factor, 0)
                delta = current - previous
                changes.append(
                    {
                        "factor": factor,
                        "latest_contribution": current,
                        "prior_contribution": previous,
                        "change": delta,
                    }
                )
        return {
            "items": values,
            "changes": sorted(changes, key=lambda x: abs(x["change"]), reverse=True),
            "note": "Saved observations only; history is never backfilled with current knowledge.",
        }

    return r
