from concurrent.futures import ThreadPoolExecutor
import secrets
from fastapi import HTTPException
from sqlalchemy import select
from alpha.main import meter
from alpha.store import db, User, Usage, hash_password, uid


def test_usage_limit_is_atomic_across_threads():
    with db() as s:
        user = User(
            id=uid(),
            email=secrets.token_hex(10) + "@concurrency.test",
            name="Quota test",
            password_hash="disabled",
            plan="Free",
        )
        s.add(user)
        s.flush()

    def request(_):
        try:
            with db() as s:
                meter(s, user, "reports")
            return True
        except HTTPException as e:
            assert e.status_code == 403
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(request, range(24)))
    assert sum(results) == 10
    with db() as s:
        assert s.scalar(select(Usage).where(Usage.user_id == user.id)).count == 10
