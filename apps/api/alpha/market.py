"""Versioned market snapshots. Demo and provider observations are never blended."""

import hashlib, json, time, os
from functools import lru_cache
from sqlalchemy import select
from .data import Dataset, FixtureAdapter, FIXTURE_CATALOG, DATASET_VERSION
from .store import db, Resource, MarketSnapshot, MarketPointer, now, audit

fixture = FixtureAdapter()
_state_cache = (0, None)


def state():
    global _state_cache
    clock = time.monotonic()
    if _state_cache[1] is not None and clock - _state_cache[0] < 5:
        return _state_cache[1]
    from sqlalchemy.exc import OperationalError

    try:
        with db() as s:
            row = s.get(Resource, "market:active")
            value = (
                json.loads(row.payload)
                if row
                else {"mode": "demo", "version": DATASET_VERSION, "status": "simulated"}
            )
    except OperationalError:
        if os.getenv("APP_ENV") == "production":
            raise
        value = {"mode": "demo", "version": DATASET_VERSION, "status": "simulated"}
    _state_cache = (clock, value)
    return value


def invalidate():
    global _state_cache
    _state_cache = (0, None)
    load_provider.cache_clear()
    provider_batch.cache_clear()
    from .scoring import universe, score

    universe.cache_clear()
    score.cache_clear()


def version_key(version):
    return "market:version:" + hashlib.sha256(version.encode()).hexdigest()


def record_version(session, value):
    if value["mode"] == "demo":
        return
    session.flush()
    value["snapshots"] = {
        row.symbol: row.snapshot_id for row in session.scalars(select(MarketPointer))
    }
    session.add(
        Resource(
            id=version_key(value["version"]),
            user_id="system",
            kind="market_version",
            payload=json.dumps(value),
        )
    )


@lru_cache(maxsize=4)
def provider_batch(version):
    with db() as session:
        manifest = session.get(Resource, version_key(version))
        if not manifest:
            raise ValueError("Immutable market version manifest is unavailable")
        ids = list(json.loads(manifest.payload)["snapshots"].values())
        records = list(
            session.scalars(select(MarketSnapshot).where(MarketSnapshot.id.in_(ids)))
        )
    if len(records) != len(ids):
        raise ValueError("Market snapshot manifest is incomplete")
    result = {}
    for snapshot in records:
        p = json.loads(snapshot.payload)
        instrument = {**p["instrument"], "snapshot_id": snapshot.id}
        result[instrument["symbol"]] = Dataset(
            instrument, p["bars"], p["financials"], p["ownership"]
        )
    return result


def datasets(version):
    if version == DATASET_VERSION:
        return [fixture.load(row[0]) for row in FIXTURE_CATALOG]
    return list(provider_batch(version).values())


def catalog():
    current = state()
    if current["mode"] == "demo":
        return FIXTURE_CATALOG
    return [
        (d.instrument["symbol"], d.instrument["name"], d.instrument["sector"], 0, 0)
        for d in datasets(current["version"])
    ]


@lru_cache(maxsize=256)
def load_provider(symbol, version):
    return provider_batch(version)[symbol]


def load(symbol):
    current = state()
    return (
        fixture.load(symbol)
        if current["mode"] == "demo"
        else load_provider(symbol, current["version"])
    )


def save_snapshot(s, user_id, dataset, raw_refs):
    payload = {
        "instrument": dataset.instrument,
        "bars": dataset.bars,
        "financials": dataset.financials,
        "ownership": dataset.ownership,
        "raw_refs": raw_refs,
    }
    serialized = json.dumps(payload, sort_keys=True, allow_nan=False)
    id = hashlib.sha256(serialized.encode()).hexdigest()
    if not s.get(MarketSnapshot, id):
        s.add(
            MarketSnapshot(
                id=id,
                symbol=dataset.instrument["symbol"],
                source_id="upstox",
                payload=serialized,
            )
        )
        s.flush()
    pointer = s.get(MarketPointer, dataset.instrument["symbol"])
    if pointer:
        pointer.snapshot_id = id
    else:
        s.add(MarketPointer(symbol=dataset.instrument["symbol"], snapshot_id=id))
    audit(
        s,
        user_id,
        "market.snapshot_ingested",
        {
            "symbol": dataset.instrument["symbol"],
            "snapshot_id": id,
            "source": "upstox",
            "allowed_use": "internal_development",
        },
    )
    return id


def activate(s, user_id, mode):
    if mode not in ("demo", "upstox_internal"):
        raise ValueError("Unsupported market mode")
    count = s.scalar(select(MarketPointer.symbol).limit(1))
    if mode != "demo" and not count:
        raise ValueError("Sync at least one company before activating provider data")
    value = {
        "mode": mode,
        "version": DATASET_VERSION if mode == "demo" else "upstox:" + now(),
        "status": "simulated" if mode == "demo" else "end_of_day",
        "allowed_use": "synthetic_demo" if mode == "demo" else "internal_development",
        "activated_at": now(),
    }
    record_version(s, value)
    row = s.get(Resource, "market:active")
    if row:
        row.payload = json.dumps(value)
    else:
        s.add(
            Resource(
                id="market:active",
                user_id="system",
                kind="market_config",
                payload=json.dumps(value),
            )
        )
    audit(s, user_id, "market.mode_activated", value)
    return value
