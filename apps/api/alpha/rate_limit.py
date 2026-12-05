"""Atomic fixed-minute counters shared by all API processes."""

import hashlib, hmac, os, time
from datetime import datetime, timedelta, timezone
from sqlalchemy import delete, select
from .store import Usage, db

OWNER = "_rate_limiter"
FEATURES = ("request_auth", "request_general")


def backend():
    value = os.getenv("RATE_LIMIT_BACKEND", "memory")
    if value not in ("memory", "database"):
        raise ValueError("Unknown rate-limit backend")
    return value


def counter_id(peer, bucket, epoch):
    secret = os.getenv("RATE_LIMIT_SECRET", "")
    if len(secret) < 32:
        raise ValueError(
            "A private RATE_LIMIT_SECRET of at least 32 characters is required"
        )
    digest = hmac.new(
        secret.encode(), ("peer-v1:" + peer).encode(), hashlib.sha256
    ).hexdigest()[:32]
    return f"rate:{bucket}:{int(epoch//60)}:{digest}"


def allow(peer, bucket, capacity, epoch=None):
    if bucket not in ("auth", "general") or capacity < 1:
        raise ValueError("Invalid rate-limit policy")
    epoch = time.time() if epoch is None else epoch
    key = counter_id(peer, bucket, epoch)
    day = datetime.fromtimestamp(epoch, timezone.utc).date().isoformat()
    with db() as session:
        if session.bind.dialect.name == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            from sqlalchemy.dialects.postgresql import insert
        statement = insert(Usage).values(
            id=key, user_id=OWNER, day=day, feature="request_" + bucket, count=1
        )
        statement = statement.on_conflict_do_update(
            index_elements=[Usage.id],
            set_={"count": Usage.count + 1},
            where=Usage.count < capacity,
        ).returning(Usage.count)
        accepted = session.execute(statement).scalar_one_or_none() is not None
    return accepted, max(1, 60 - int(epoch % 60))


def cleanup(epoch=None):
    instant = datetime.fromtimestamp(
        time.time() if epoch is None else epoch, timezone.utc
    )
    before = (instant.date() - timedelta(days=2)).isoformat()
    with db() as session:
        ids = (
            select(Usage.id)
            .where(
                Usage.user_id == OWNER, Usage.feature.in_(FEATURES), Usage.day < before
            )
            .limit(5000)
        )
        return session.execute(delete(Usage).where(Usage.id.in_(ids))).rowcount
