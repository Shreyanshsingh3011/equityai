"""Bounded expiry cleanup; source and audit observations are retained."""

from sqlalchemy import delete, select
from .store import db, Session, AuthAction, now
from .rate_limit import cleanup


def run():
    deleted = 0
    for _ in range(10):
        batch = cleanup()
        deleted += batch
        if batch < 5000:
            break
    result = {"rate_limit_counters_deleted": deleted}
    with db() as session:
        for model, key, name in (
            (Session, Session.token_hash, "expired_sessions_deleted"),
            (AuthAction, AuthAction.token_hash, "expired_account_actions_deleted"),
        ):
            ids = select(key).where(model.expires_at < now()).limit(5000)
            result[name] = session.execute(delete(model).where(key.in_(ids))).rowcount
    return result
