"""Build a private gross total-return close series from reviewed stock inputs."""

import argparse
from collections import defaultdict
import csv
from datetime import date
from decimal import Decimal, DecimalException, localcontext
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.private_audit_io import write_once


DEFAULT_CALENDAR = ROOT / ".private/signal-validation/nifty500tri.csv"
CALENDAR_SYMBOL = "NIFTY500TRI"


def rows(path, required):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"{path.name} needs columns {', '.join(sorted(required))}")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError(f"{path.name} has duplicate headers")
        for row in reader:
            if None in row or any(row[key] is None for key in required):
                raise ValueError(f"{path.name} line {reader.line_num} has a missing or extra field")
            yield row


def symbol(value):
    result = value.strip().upper()
    if not result:
        raise ValueError("symbol is empty")
    return result


def number(value):
    parsed = Decimal(value.strip())
    if not parsed.is_finite():
        raise ValueError("price and corporate action values must be finite")
    return parsed


def ratio(value):
    if "/" in value:
        numerator, denominator = (number(part) for part in value.split("/"))
        return numerator / denominator
    return number(value)


def read_sessions(path):
    sessions = set()
    for row in rows(path, {"symbol", "date", "adjusted_close"}):
        day = date.fromisoformat(row["date"])
        if symbol(row["symbol"]) != CALENDAR_SYMBOL or number(row["adjusted_close"]) <= 0:
            raise ValueError("calendar must contain positive Nifty 500 total-return closes")
        if day in sessions:
            raise ValueError(f"duplicate benchmark session {day}")
        sessions.add(day)
    if len(sessions) < 2:
        raise ValueError("provide at least two Nifty 500 total-return sessions")
    return sorted(sessions)


def read_closes(path, sessions):
    history = defaultdict(dict)
    for row in rows(path, {"symbol", "date", "unadjusted_close"}):
        ticker = symbol(row["symbol"])
        day = date.fromisoformat(row["date"])
        close = number(row["unadjusted_close"])
        if ticker == CALENDAR_SYMBOL or day not in sessions or close <= 0:
            raise ValueError(f"{ticker} on {day} needs a positive close on an exchange session")
        if day in history[ticker]:
            raise ValueError(f"duplicate close for {ticker} on {day}")
        history[ticker][day] = close
    if not history:
        raise ValueError("no unadjusted stock closes supplied")
    return history


def read_review(path, history):
    reviewed = {}
    required = {"symbol", "reviewed_from", "reviewed_through", "price_source", "action_source"}
    for row in rows(path, required):
        ticker = symbol(row["symbol"])
        if ticker in reviewed or ticker not in history:
            raise ValueError(f"unexpected or duplicate review for {ticker}")
        first = date.fromisoformat(row["reviewed_from"])
        last = date.fromisoformat(row["reviewed_through"])
        if first > min(history[ticker]) or last < max(history[ticker]):
            raise ValueError(f"{ticker} needs corporate action review across its full price history")
        if not row["price_source"].strip() or not row["action_source"].strip():
            raise ValueError(f"{ticker} needs price and corporate action source references")
        reviewed[ticker] = (min(history[ticker]), max(history[ticker]))
    if set(reviewed) != set(history):
        raise ValueError("every stock needs a corporate action review")
    return reviewed


def read_actions(path, history, reviewed, prior_session):
    actions = {}
    required = {"symbol", "ex_date", "kind", "share_factor", "cash_per_prior_share"}
    for row in rows(path, required):
        ticker = symbol(row["symbol"])
        day = date.fromisoformat(row["ex_date"])
        kind = row["kind"].strip().lower()
        factor = ratio(row["share_factor"])
        cash = number(row["cash_per_prior_share"])
        rules = {
            "dividend": factor == 1 and cash > 0,
            "split": factor > 1 and cash == 0,
            "bonus": factor > 1 and cash == 0,
            "consolidation": 0 < factor < 1 and cash == 0,
            "share_change_and_dividend": factor > 0 and factor != 1 and cash > 0,
        }
        if not rules.get(kind, False):
            raise ValueError(f"unsupported or invalid corporate action for {ticker} on {day}: {kind}")
        if ticker not in reviewed or not reviewed[ticker][0] <= day <= reviewed[ticker][1]:
            raise ValueError(f"corporate action outside the supplied history for {ticker} on {day}")
        if day not in history[ticker] or prior_session.get(day) not in history[ticker]:
            raise ValueError(f"{ticker} needs closes on the ex-date {day} and the previous exchange session")
        if (ticker, day) in actions:
            raise ValueError(f"duplicate corporate action for {ticker} on {day}")
        actions[ticker, day] = (factor, cash)
    return actions


def build(closes, actions, review, calendar, output):
    inputs = {"raw_closes": closes, "actions": actions, "review": review, "calendar": calendar}
    fingerprints = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in inputs.items()}
    with localcontext() as context:
        context.prec = 34
        sessions = read_sessions(calendar)
        prior_session = dict(zip(sessions[1:], sessions))
        history = read_closes(closes, set(sessions))
        reviewed = read_review(review, history)
        adjustments = read_actions(actions, history, reviewed, prior_session)
        output_rows = []
        for ticker, observations in sorted(history.items()):
            previous = None
            level = None
            for day, close in sorted(observations.items()):
                if previous is None:
                    level = close
                else:
                    factor, cash = adjustments.get((ticker, day), (1, 0))
                    level *= (close * factor + cash) / previous
                adjusted = float(level)
                if not math.isfinite(adjusted) or adjusted <= 0:
                    raise ValueError(f"adjusted close out of range for {ticker} on {day}")
                output_rows.append((ticker, day.isoformat(), format(level, ".16g")))
                previous = close
    if any(hashlib.sha256(path.read_bytes()).hexdigest() != fingerprints[name] for name, path in inputs.items()):
        raise ValueError("an audit input changed while it was being read")

    def write_csv(stream):
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("symbol", "date", "adjusted_close"))
        writer.writerows(output_rows)

    write_once(output, write_csv)
    return {
        "status": "built",
        "stocks": len(history),
        "closes": len(output_rows),
        "corporate_actions": len(adjustments),
        "input_sha256": fingerprints,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--closes", type=Path, required=True)
    parser.add_argument("--actions", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--calendar", type=Path, default=DEFAULT_CALENDAR)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = build(args.closes, args.actions, args.review, args.calendar, args.output)
    except (OSError, ValueError, DecimalException) as error:
        parser.error(str(error))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
