"""Persistence and append-only audit. SQLite local / PostgreSQL via DATABASE_URL."""

from __future__ import annotations
import hashlib
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import (
    create_engine,
    String,
    Text,
    Integer,
    select,
    event,
    MetaData,
    Index,
)
from sqlalchemy.pool import NullPool
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

ROOT = Path(__file__).resolve().parents[3]
DB_URL = os.getenv("DATABASE_URL", f'sqlite:///{ROOT / "alpha.db"}')
engine = create_engine(
    DB_URL,
    connect_args=(
        {"check_same_thread": False, "timeout": 30}
        if DB_URL.startswith("sqlite")
        else {"prepare_threshold": None, "connect_timeout": 10}
    ),
    pool_pre_ping=True,
    **({"poolclass": NullPool} if os.getenv("DATABASE_SERVERLESS") == "true" else {}),
)
if DB_URL.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def sqlite_options(dbapi_connection, connection_record):
        dbapi_connection.execute("PRAGMA journal_mode=WAL")
        dbapi_connection.execute("PRAGMA foreign_keys=ON")


class Base(DeclarativeBase):
    metadata = MetaData(
        schema=os.getenv("DATABASE_SCHEMA") if DB_URL.startswith("postgresql") else None
    )


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return secrets.token_hex(16)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(20), default="user")
    plan: Mapped[str] = mapped_column(String(20), default="Free")
    demo: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class Session(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[str] = mapped_column(String(40))


class Resource(Base):
    __tablename__ = "resources"
    id: Mapped[str] = mapped_column(String(128), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(80))
    payload: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class Observation(Base):
    __tablename__ = "observations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    instrument_id: Mapped[str] = mapped_column(String(32), index=True)
    field: Mapped[str] = mapped_column(String(64))
    payload: Mapped[str] = mapped_column(Text)
    published_at: Mapped[str] = mapped_column(String(40), index=True)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(40), default=now)


Index(
    "ix_observation_reference_review",
    Observation.field,
    Observation.published_at.desc(),
    Observation.id.desc(),
    postgresql_where=Observation.field.in_(
        ("metric_reference_review", "metric_review_withdrawal")
    ),
    sqlite_where=Observation.field.in_(
        ("metric_reference_review", "metric_review_withdrawal")
    ),
)


class Usage(Base):
    __tablename__ = "usage"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    day: Mapped[str] = mapped_column(String(10), index=True)
    feature: Mapped[str] = mapped_column(String(30))
    count: Mapped[int] = mapped_column(Integer, default=0)


class AuthState(Base):
    __tablename__ = "auth_states"
    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email_verified: Mapped[int] = mapped_column(Integer, default=0)
    mfa_secret: Mapped[str] = mapped_column(Text, default="")
    mfa_enabled: Mapped[int] = mapped_column(Integer, default=0)
    last_totp_step: Mapped[int] = mapped_column(Integer, default=-1)
    recovery_hashes: Mapped[str] = mapped_column(Text, default="[]")


class AuthAction(Base):
    __tablename__ = "auth_actions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    expires_at: Mapped[str] = mapped_column(String(40))
    consumed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ProviderCredential(Base):
    __tablename__ = "provider_credentials"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    encrypted_secret: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(String(40), default=now)


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    source_id: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[str] = mapped_column(String(40), default=now)


class MarketPointer(Base):
    __tablename__ = "market_pointers"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(String(64))


class SchemaRevision(Base):
    __tablename__ = "schema_revisions"
    version: Mapped[str] = mapped_column(String(50), primary_key=True)
    applied_at: Mapped[str] = mapped_column(String(40), default=now)


def insert_once(session, model, values):
    """Atomic insert-if-absent for the two supported database engines."""
    if session.bind.dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    return (
        session.execute(
            insert(model).values(**values).on_conflict_do_nothing()
        ).rowcount
        == 1
    )


@event.listens_for(Audit, "before_update")
@event.listens_for(Audit, "before_delete")
@event.listens_for(Observation, "before_update")
@event.listens_for(Observation, "before_delete")
@event.listens_for(MarketSnapshot, "before_update")
@event.listens_for(MarketSnapshot, "before_delete")
def prevent_immutable_mutation(mapper, connection, target):
    raise ValueError("Immutable records may only be appended")


SessionLocal = sessionmaker(engine, expire_on_commit=False)


@contextmanager
def db():
    with SessionLocal.begin() as session:
        yield session


def initialize():
    if os.getenv("AUTO_MIGRATE", "true") == "true":
        Base.metadata.create_all(engine)
    else:
        with db() as s:
            if not s.get(SchemaRevision, "equityai_002"):
                raise RuntimeError("Database migration equityai_002 is required")


def audit(s, user_id, action, payload=None):
    import json

    s.add(
        Audit(
            user_id=user_id,
            action=action,
            payload=json.dumps(payload or {}, allow_nan=False),
        )
    )


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32
    ).hex()
    return salt + ":" + digest


def verify_password(password, stored):
    try:
        return secrets.compare_digest(
            hash_password(password, stored.split(":")[0]), stored
        )
    except (ValueError, IndexError):
        return False
