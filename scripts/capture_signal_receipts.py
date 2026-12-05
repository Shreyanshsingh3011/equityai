"""Capture a fixed NSE cohort of live, private EquityAI forecasts after the close."""

import argparse
from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha import market
from alpha.scoring import universe
from alpha.stock_chat import ChatRequest, explain, verified_receipt
from scripts.private_audit_io import write_once


EXCHANGE_TIME = timezone(timedelta(hours=5, minutes=30))
CAPTURE_FROM = time(16, 0)
HORIZONS = ("swing", "long_term")
DEFAULT_DIRECTORY = ROOT / ".private/signal-validation/receipts"
CAPTURE_KIND = "prospective-shadow-v1"


def publish(path, batch):
    write_once(path, lambda file: json.dump(batch, file, allow_nan=False, separators=(",", ":")))


def check_existing(path, symbols):
    batch = json.loads(path.read_text(encoding="utf-8"))
    if batch["capture_kind"] != CAPTURE_KIND or batch["cohort"] != symbols:
        raise ValueError("today's receipt file belongs to a different capture cohort")
    return {"status": "already_captured", "date": batch["date"], "receipts": len(batch["items"])}


def capture(directory, symbols, observed_at):
    if observed_at.utcoffset() is None:
        raise ValueError("capture time must include a timezone")
    local_time = observed_at.astimezone(EXCHANGE_TIME)
    today = local_time.date().isoformat()
    if local_time.time() < CAPTURE_FROM:
        return {"status": "before_capture_window", "date": today}
    path = directory / f"shadow-{today}.json"
    if path.is_file():
        return check_existing(path, symbols)

    source = market.state()
    if (source["mode"], source["status"]) != ("upstox_internal", "end_of_day"):
        return {"status": "real_market_source_inactive", "date": today}
    version = source["version"]
    stocks = universe(today, version)
    missing = [symbol for symbol in symbols if symbol not in stocks]
    if missing:
        return {"status": "cohort_not_in_source", "date": today, "unavailable_stocks": len(missing)}
    sectors = {stocks[symbol]["sector"] for symbol in symbols}
    unready = [
        stock for stock in stocks.values()
        if stock["sector"] in sectors
        and (stock["price_as_of"] != today or stock["data_status"] != "end_of_day")
    ]
    if unready:
        return {"status": "closing_prices_not_ready", "date": today, "unavailable_stocks": len(unready)}

    items = []
    for symbol in symbols:
        for horizon in HORIZONS:
            request = ChatRequest(
                conversation_id=uuid4(),
                symbol=symbol,
                question="Explain the applied parameters",
                horizon=horizon,
                dataset_version=version,
            )
            receipt = verified_receipt(json.dumps(explain(request, version, today)))
            issued = datetime.fromisoformat(receipt["generated_at"])
            if issued.utcoffset() is None:
                raise ValueError("receipt issue time must include a timezone")
            issued = issued.astimezone(EXCHANGE_TIME)
            if issued.date() != local_time.date() or issued.time() < CAPTURE_FROM:
                raise ValueError("capture crossed the recording window")
            if (
                not receipt["source_snapshot_id"]
                or receipt["illustrative"]
                or receipt["data_status"] != "end_of_day"
            ):
                raise ValueError("capture needs an actual source snapshot for each call")
            items.append(receipt)

    batch = {"capture_kind": CAPTURE_KIND, "date": today, "cohort": symbols, "items": items}
    directory.mkdir(parents=True, exist_ok=True)
    try:
        publish(path, batch)
    except FileExistsError:
        return check_existing(path, symbols)
    return {"status": "captured", "date": today, "receipts": len(items)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", nargs="+", required=True)
    parser.add_argument("--directory", type=Path, default=DEFAULT_DIRECTORY)
    args = parser.parse_args()
    symbols = sorted({symbol.strip().upper() for symbol in args.symbols if symbol.strip()})
    if not symbols:
        parser.error("provide at least one symbol")
    try:
        result = capture(args.directory, symbols, datetime.now(EXCHANGE_TIME))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
