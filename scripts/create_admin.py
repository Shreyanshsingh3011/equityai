"""Operator-only local command. Web registration never creates administrators."""

import getpass, sys
from sqlalchemy import select
from alpha.store import initialize, db, User, hash_password, uid, audit

initialize()
email = input("Administrator email: ").strip().lower()
if "@" not in email:
    raise SystemExit("Invalid email")
password = getpass.getpass("Password (at least 16 characters): ")
if len(password) < 16:
    raise SystemExit("Password too short")
if getpass.getpass("Confirm password: ") != password:
    raise SystemExit("Passwords differ")
with db() as s:
    if s.scalar(select(User).where(User.email == email)):
        raise SystemExit(
            "Account already exists; no automatic role escalation is performed"
        )
    user = User(
        id=uid(),
        email=email,
        name="Administrator",
        password_hash=hash_password(password),
        role="admin",
    )
    s.add(user)
    audit(s, user.id, "admin.operator_created")
print("Administrator created. Sign in through the normal account screen.")
