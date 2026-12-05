"""Validate and register an adjusted-close snapshot for private paper research."""

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from scripts.private_audit_io import write_once
from scripts.validate_signal_accuracy import read_prices
from scripts.verify_probability_target import batch_date


SCOPE = "private-personal-paper-research"
SNAPSHOTS = "paper-market"
MANIFEST = "latest.json"


def snapshot_path(directory, digest):
    # The full checksum stays in the manifest. Short filenames leave room
    # for private workspaces nested deeply on Windows.
    return directory / f"prices-{digest[:20]}.csv"


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def saved_cohort(batch_paths):
    cohort = set()
    for path in batch_paths:
        batch = json.loads(path.read_text(encoding="utf-8"))
        batch_date(batch)
        for record in batch["horizons"].values():
            cohort.update(record["items"])
    if not cohort:
        raise ValueError("At least one saved paper forecast is required")
    return cohort


def atomic_manifest(path, data):
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        json.dump(data, file, indent=2)
        file.write("\n")
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_paper_snapshot(directory):
    manifest_path = directory / SNAPSHOTS / MANIFEST
    if not manifest_path.is_file():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["scope"] != SCOPE:
        raise ValueError("Unsupported private paper-price snapshot")
    digest = manifest["prices_sha256"]
    if len(digest) != 64 or any(letter not in "0123456789abcdef" for letter in digest):
        raise ValueError("Invalid paper-price checksum")
    path = snapshot_path(manifest_path.parent, digest)
    if sha256(path) != digest:
        raise ValueError("The paper-price snapshot failed its checksum")
    return manifest, read_prices(path)


def import_snapshot(export, calendar, batch_paths, directory, *, as_of, source, revision):
    cohort = saved_cohort(batch_paths)
    calendars = read_prices(calendar)
    if len(calendars) != 1:
        raise ValueError("The calendar CSV must contain one verified exchange benchmark series")
    benchmark, values = next(iter(calendars.items()))
    sessions = {day for day in values if day <= as_of}
    histories = {
        symbol: {day: close for day, close in series.items() if day in sessions}
        for symbol, series in read_prices(export).items() if symbol in cohort
    }
    covered = {symbol for symbol, series in histories.items() if series}
    if not covered:
        raise ValueError("No cohort prices matched the verified exchange calendar")
    latest = max(day for series in histories.values() for day in series)
    price_count = sum(len(series) for series in histories.values())
    # Keep holes in the original series. A missing stock close does not become
    # a flat return or a substitute observation from the following session.
    content = io.StringIO(newline="")
    writer = csv.writer(content, lineterminator="\n")
    writer.writerow(("symbol", "date", "adjusted_close"))
    for symbol, series in sorted(histories.items()):
        writer.writerows((symbol, day.isoformat(), close) for day, close in sorted(series.items()))
    writer.writerows((benchmark, day.isoformat(), values[day]) for day in sorted(sessions) if day <= latest)
    payload = content.getvalue()
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    manifest = {
        "scope": SCOPE, "source": source, "revision": revision, "benchmark": benchmark,
        "export_sha256": sha256(export), "calendar_sha256": sha256(calendar), "prices_sha256": digest,
        "latest_price_session": latest.isoformat(), "latest_calendar_session": max(sessions).isoformat(),
        "cohort_size": len(cohort), "symbols_with_history": len(covered),
        "symbols_with_latest_close": sum(latest in series for series in histories.values()),
        "closes": price_count, "benchmark_sessions": sum(day <= latest for day in sessions),
    }
    snapshots = directory / SNAPSHOTS
    snapshots.mkdir(parents=True, exist_ok=True)
    pointer = snapshots / MANIFEST
    if pointer.is_file():
        previous = json.loads(pointer.read_text(encoding="utf-8"))
        if date.fromisoformat(previous["latest_price_session"]) > latest:
            raise ValueError("The import ends before the currently registered snapshot")
    output = snapshot_path(snapshots, digest)
    try:
        write_once(output, lambda file: file.write(payload))
    except FileExistsError:
        if sha256(output) != digest:
            raise ValueError("Existing snapshot failed its checksum")
    atomic_manifest(pointer, manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--calendar", type=Path, required=True)
    parser.add_argument("--batch", type=Path, action="append", required=True)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".private/signal-validation")
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    result = import_snapshot(
        args.export, args.calendar, args.batch, args.data_dir,
        as_of=args.as_of, source=args.source, revision=args.revision,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
