"""Encrypted logical backup; restore only into a fresh local SQLite drill database.

Run with DATABASE_URL, DATABASE_SCHEMA and APP_ENCRYPTION_KEY configured privately.
Backups contain private records and must stay outside the source/release archive.
"""

import argparse, gzip, io, json, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/api"))
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, select, func
from alpha.store import Base, engine, now

HEADER = b"EQUITYAI_BACKUP_V1\n"
REVOKED = {"sessions", "auth_actions"}


def create_backup(connection, key):
    tables = {
        table.name: [dict(row) for row in connection.execute(select(table)).mappings()]
        for table in Base.metadata.sorted_tables
    }
    value = {
        "format": "equityai-logical-v1",
        "created_at": now(),
        "tables": tables,
        "restore_revokes": sorted(REVOKED),
    }
    raw = json.dumps(value, allow_nan=False).encode()
    if len(raw) > 200 * 1024 * 1024:
        raise ValueError("Backup exceeds the 200 MiB local drill limit")
    return HEADER + Fernet(key).encrypt(gzip.compress(raw))


def restore_backup(raw, key, destination):
    destination = Path(destination).resolve()
    if destination.suffix != ".db" or destination.exists():
        raise ValueError(
            "Choose a new local .db file; existing databases are never overwritten"
        )
    if not raw.startswith(HEADER):
        raise ValueError("Unsupported backup format")
    with gzip.GzipFile(
        fileobj=io.BytesIO(Fernet(key).decrypt(raw[len(HEADER) :]))
    ) as stream:
        decoded = stream.read(200 * 1024 * 1024 + 1)
    if len(decoded) > 200 * 1024 * 1024:
        raise ValueError("Backup exceeds the local drill limit")
    value = json.loads(decoded)
    expected = {table.name for table in Base.metadata.sorted_tables}
    if value.get("format") != "equityai-logical-v1" or set(value["tables"]) != expected:
        raise ValueError("Backup schema does not match this application")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb"):
        pass
    clone = create_engine(
        "sqlite:///" + destination.as_posix(),
        execution_options={"schema_translate_map": {Base.metadata.schema: None}},
    )
    try:
        Base.metadata.create_all(clone)
        counts = {}
        with clone.begin() as connection:
            for table in Base.metadata.sorted_tables:
                rows = [] if table.name in REVOKED else value["tables"][table.name]
                columns = {column.name for column in table.columns}
                if any(set(row) != columns for row in rows):
                    raise ValueError("Unexpected backup columns")
                for start in range(0, len(rows), 250):
                    connection.execute(table.insert(), rows[start : start + 250])
                count = connection.scalar(select(func.count()).select_from(table))
                if count != len(rows):
                    raise ValueError("Restore count mismatch")
                counts[table.name] = count
        return {
            "status": "verified_local_restore",
            "tables": counts,
            "sessions_and_account_actions_revoked": True,
            "created_at": value["created_at"],
        }
    finally:
        clone.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--restore-from", type=Path)
    parser.add_argument("--restore-into", type=Path)
    args = parser.parse_args()
    key = os.environ.get("APP_ENCRYPTION_KEY", "").encode()
    if not key:
        parser.error("Configure APP_ENCRYPTION_KEY privately")
    if args.output:
        if args.output.exists():
            parser.error("Choose a new backup filename")
        with engine.connect().execution_options(
            isolation_level=(
                "REPEATABLE READ"
                if engine.dialect.name == "postgresql"
                else "SERIALIZABLE"
            )
        ) as connection:
            with connection.begin():
                if engine.dialect.name == "postgresql":
                    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                raw = create_backup(connection, key)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as file:
            file.write(raw)
        print(
            json.dumps(
                {
                    "status": "encrypted_backup_written",
                    "bytes": len(raw),
                    "file": args.output.name,
                }
            )
        )
    elif args.restore_from and args.restore_into:
        print(
            json.dumps(
                restore_backup(args.restore_from.read_bytes(), key, args.restore_into)
            )
        )
    else:
        parser.error("Use --output, or --restore-from with --restore-into")
