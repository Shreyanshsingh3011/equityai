"""Freeze and score paired forward paper forecasts and simple baselines."""

import argparse
import csv
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime
from math import isfinite
from pathlib import Path
from statistics import fmean

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "apps/api")]

from alpha.signal_outcomes import ACTION_BY_VIEW, HOLD_BAND_PCT, action_accuracy, outcome_label, percentage
from alpha.signal_probabilities import BLEND_MODEL, MODELS
from scripts.paper_action_evidence import ACTION_BASELINES, ACTION_FILE, ACTION_POLICY, REQUIREMENTS, action_evidence
from scripts.paper_forecast_ledger import ISSUE_PROBABILITY, file_digest, record_digest, verify_registration
from scripts.private_audit_io import write_once
from scripts.prospective_probability import capture
from scripts.replay_market_accuracy import HORIZONS, load_prices
from scripts.validate_signal_accuracy import read_prices
from scripts.verify_probability_target import EXCHANGE_TIME, anytime_lower_bound, batch_date


TRIAL = "paired-forward-paper-v1"
PROTOCOL = "protocol.json"
CANDIDATES = (*MODELS, BLEND_MODEL)
ACTIONS = tuple(ACTION_BY_VIEW.values())
VIEWS = {action: view for view, action in ACTION_BY_VIEW.items()}
METHODS = ("candidate", "original_blend", "always_buy", "momentum")
PRIMARY_HORIZON = "swing"
MIN_COVERAGE = .20
SELECTION_END = date(2024, 12, 31)
PAPER_ARCHIVE = Path("real-replay/tejhq-top-50.csv")


def checked_record(path):
    record = json.loads(path.read_text(encoding="utf-8"))
    seal = record.pop("sha256")
    if record.get("trial") != TRIAL or record_digest(record) != seal:
        raise ValueError(f"Invalid private trial checksum for {path.name}")
    return {**record, "sha256": seal}


def save_record(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_once(path, lambda handle: json.dump({**record, "sha256": record_digest(record)}, handle, indent=2))
    except FileExistsError:
        pass
    return checked_record(path)


def lock_action_policy(directory, *, now=lambda: datetime.now(EXCHANGE_TIME)):
    protocol = checked_record(directory / PROTOCOL)
    policy = save_record(directory / ACTION_FILE, {
        "trial": TRIAL, "action_policy": ACTION_POLICY, "trial_sha256": protocol["sha256"],
        "locked_at": now().astimezone(EXCHANGE_TIME).isoformat(),
        "requirements": REQUIREMENTS, "baselines": ACTION_BASELINES,
    })
    if policy["trial_sha256"] != protocol["sha256"] or policy["action_policy"] != ACTION_POLICY:
        raise ValueError("Action evidence must use the locked paper trial")
    return policy


def action_from(probabilities):
    if set(probabilities) != set(ACTIONS) or any(not isfinite(p) or not 0 <= p <= 1 for p in probabilities.values()):
        raise ValueError("Invalid probability in paired trial input")
    if abs(sum(probabilities.values()) - 1) > 1e-8:
        raise ValueError("Paired trial probabilities must add to one")
    return max(ACTIONS, key=probabilities.__getitem__)


def select_candidate(path, cohort):
    band = HOLD_BAND_PCT[PRIMARY_HORIZON] / 100
    dates = defaultdict(list)
    keys = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            issue, end = (date.fromisoformat(row[field]) for field in ("issued_on", "settled_on"))
            symbol = row["symbol"]
            if symbol not in cohort or end > SELECTION_END or not row["actual"]:
                continue
            if issue >= end or (symbol, issue) in keys:
                raise ValueError("Invalid or duplicate candidate selection row")
            keys.add((symbol, issue))
            actual = outcome_label(float(row["realized_return"]), band)
            if row["actual"] != actual:
                raise ValueError("Archived label disagrees with the locked Hold band")
            hits = {}
            for name in CANDIDATES:
                values = {action: float(row[f"{name}_{action}"]) for action in ACTIONS}
                hits[name] = action_from(values) == actual
            hits["always_buy"] = actual == "buy"
            hits["momentum"] = outcome_label(float(row["past_same_horizon_return"]), band) == actual
            dates[issue].append(hits)
    if len(dates) < 6:
        raise ValueError("Candidate selection requires at least six earlier settled decision dates")
    accuracy = {
        name: fmean(fmean(row[name] for row in sample) for sample in dates.values())
        for name in (*CANDIDATES, "always_buy", "momentum")
    }
    champion = max(CANDIDATES, key=accuracy.__getitem__)
    return champion, {"through": SELECTION_END.isoformat(), "horizon": PRIMARY_HORIZON, "calls": len(keys),
                      "dates": len(dates), "date_weighted_accuracy_pct": {k: 100 * v for k, v in accuracy.items()}}


def lock_trial(directory, replay, cohort_batch, *, now=lambda: datetime.now(EXCHANGE_TIME)):
    protocol_path = directory / PROTOCOL
    if protocol_path.exists():
        return checked_record(protocol_path)
    source = json.loads(cohort_batch.read_text(encoding="utf-8"))
    batch_date(source)
    cohort = sorted({symbol for record in source["horizons"].values() for symbol in record["items"]})
    replay_file = replay / f"{PRIMARY_HORIZON}-calls.csv"
    candidate, selection = select_candidate(replay_file, cohort)
    locked = now().astimezone(EXCHANGE_TIME)
    return save_record(protocol_path, {
        "trial": TRIAL, "locked_at": locked.isoformat(), "candidate": candidate, "cohort": cohort,
        "selection": selection, "selection_data_sha256": file_digest(replay_file),
        "minimum_probability": ISSUE_PROBABILITY, "minimum_coverage": MIN_COVERAGE,
        "primary_horizon": PRIMARY_HORIZON, "holding_sessions": HORIZONS, "hold_band_pct": HOLD_BAND_PCT,
        "baselines": ["always_buy", "momentum"], "window_rule": "first non-overlapping window in issue order",
    })


def pair_forecasts(directory, original, ledger, price_file, *, now=lambda: datetime.now(EXCHANGE_TIME)):
    protocol = checked_record(directory / PROTOCOL)
    batch = json.loads(original.read_text(encoding="utf-8"))
    issued = batch_date(batch)
    if original.stem != issued.isoformat() or not verify_registration(original, ledger):
        raise ValueError("Paired forecasts require the original registered issue file")
    path = directory / f"{issued}.json"
    if path.exists():
        return checked_pair(path, protocol)
    if now().astimezone(EXCHANGE_TIME).date() != issued:
        raise ValueError("Pair and register baselines on the original forecast's exchange date")
    if batch["prices_sha256"] != file_digest(price_file):
        raise ValueError("Momentum must use the exact price inputs from the original forecast")
    cutoff = date.fromisoformat(batch["price_data_through"])
    from_day = date(2019, 1, 1)
    histories = load_prices(price_file, from_day, cutoff)
    sessions = sorted({day for history in histories.values() for day in history})
    if not sessions or sessions[-1] != cutoff:
        raise ValueError("Original price cutoff is unavailable")
    horizons = {}
    for horizon, window in HORIZONS.items():
        source = batch["horizons"][horizon]
        band = protocol["hold_band_pct"][horizon]
        if (window, band) != (source["holding_sessions"], source["hold_band_pct"]):
            raise ValueError("Forecast windows or outcome bands differ from the locked trial")
        items = {}
        trailing_start = sessions[-window - 1] if len(sessions) > window else None
        for symbol in protocol["cohort"]:
            if symbol not in source["items"]:
                continue
            forecasts = source["items"][symbol]["probabilities"]
            candidate = forecasts[protocol["candidate"]]
            action = action_from(candidate)
            original_action = action_from(forecasts[BLEND_MODEL])
            history = histories.get(symbol, {})
            if trailing_start not in history or cutoff not in history:
                continue
            past_return = history[cutoff]["close"] / history[trailing_start]["close"] - 1
            items[symbol] = {
                "candidate": action, "original_blend": original_action, "always_buy": "buy",
                "momentum": outcome_label(past_return, band / 100), "candidate_probabilities": candidate,
                "paper_action": action if candidate[action] >= protocol["minimum_probability"] else "no_call",
            }
        horizons[horizon] = items
    paired = now().astimezone(EXCHANGE_TIME)
    if paired.date() != issued or paired < datetime.fromisoformat(protocol["locked_at"]):
        raise ValueError("Trial lock and pairing must precede the first possible entry")
    return save_record(path, {
        "trial": TRIAL, "protocol_sha256": protocol["sha256"], "original_sha256": file_digest(original),
        "issued_on": issued.isoformat(), "paired_at": paired.isoformat(),
        "price_data_through": cutoff.isoformat(), "horizons": horizons,
    })


def checked_pair(path, protocol):
    record = checked_record(path)
    paired = datetime.fromisoformat(record["paired_at"])
    if (record["protocol_sha256"] != protocol["sha256"] or paired.tzinfo is None
            or paired.astimezone(EXCHANGE_TIME).date().isoformat() != path.stem
            or record["issued_on"] != path.stem or paired < datetime.fromisoformat(protocol["locked_at"])):
        raise ValueError("Paired forecast does not belong to this protocol and issue date")
    return record


def paired_metrics(blocks, band):
    observations = [sample for block in blocks for sample in block]
    return {
        name: {
            **action_accuracy([(VIEWS[row[name]], realized) for row, realized in observations], band),
            "window_balanced_accuracy_pct": 100 * fmean(
                fmean(row[name] == outcome_label(realized, band / 100) for row, realized in block)
                for block in blocks
            ) if blocks else None,
        }
        for name in METHODS
    }


def score_trial(protocol, batches, prices, sessions, *, action_policy=None):
    results = {}
    for horizon, window in protocol["holding_sessions"].items():
        band = protocol["hold_band_pct"][horizon]
        previous_exit = -1
        counts = Counter()
        pending = []
        matched = []
        selected = []
        proposed, qualified_by_action, missing_by_action = Counter(), Counter(), Counter()
        for batch in sorted(batches, key=lambda record: record["issued_on"]):
            issued = date.fromisoformat(batch["issued_on"])
            items = batch["horizons"][horizon]
            start = bisect_right(sessions, issued)
            end = start + window
            if start <= previous_exit:
                counts["overlapping_batches"] += 1
                continue
            qualified = sum(row["paper_action"] != "no_call" for row in items.values())
            if end >= len(sessions):
                pending.append({"issue_date": issued.isoformat(), "paired_forecasts": len(items), "qualifying": qualified,
                                "entry_session": sessions[start].isoformat() if start < len(sessions) else None,
                                "calendar_sessions_until_exit": end - len(sessions) + 1})
                continue
            previous_exit = end
            counts["eligible"] += len(protocol["cohort"])
            counts["unpaired"] += len(protocol["cohort"]) - len(items)
            counts["qualifying"] += qualified
            if action_policy is not None:
                proposed.update(row["candidate"] for row in items.values())
                qualified_by_action.update(row["paper_action"] for row in items.values())
            block = []
            for symbol, row in items.items():
                history = prices.get(symbol, {})
                if sessions[start] in history and sessions[end] in history:
                    realized = float(history[sessions[end]] / history[sessions[start]]) - 1
                    block.append((row, realized))
                else:
                    counts["missing_endpoints"] += 1
                    counts["missing_qualifying_endpoints"] += int(row["paper_action"] != "no_call")
                    if action_policy is not None:
                        missing_by_action[row["paper_action"]] += 1
            if block:
                matched.append(block)
                subset = [sample for sample in block if sample[0]["paper_action"] != "no_call"]
                if subset:
                    selected.append(subset)
        all_calls = paired_metrics(matched, band)
        qualifying_calls = paired_metrics(selected, band)
        candidate_tier = qualifying_calls["candidate"]["overall"]
        coverage = counts["qualifying"] / counts["eligible"] if counts["eligible"] else None
        rates = [fmean(row["candidate"] == outcome_label(value, band / 100) for row, value in block) for block in selected]
        lower = anytime_lower_bound(rates)
        results[horizon] = {
            "pending_windows": pending, "scored_non_overlapping_windows": len(matched),
            "qualifying_non_overlapping_windows": len(selected),
            "overlapping_batches_skipped": counts["overlapping_batches"],
            "eligible_stock_windows": counts["eligible"], "missing_paired_predictions": counts["unpaired"],
            "missing_price_endpoints": counts["missing_endpoints"], "qualifying_calls": counts["qualifying"],
            "qualifying_coverage_pct": percentage(counts["qualifying"], counts["eligible"]),
            "all_matched": all_calls, "on_same_qualifying_calls": qualifying_calls,
            "high_confidence_lower_bound_pct": 100 * lower if lower is not None else None,
            "target_verified": bool(coverage is not None and coverage >= protocol["minimum_coverage"]
                                    and not counts["missing_qualifying_endpoints"]
                                    and lower is not None and lower > ISSUE_PROBABILITY
                                    and candidate_tier["correct"] / candidate_tier["calls"] > ISSUE_PROBABILITY),
        }
        if action_policy is not None:
            results[horizon]["actions"] = action_evidence(
                selected, counts["eligible"], proposed, qualified_by_action, missing_by_action, band, action_policy,
            )
    return results


def fresh_action_report(trial, protocol, records, prices, sessions, as_of):
    path = trial / ACTION_FILE
    if not path.is_file():
        return None
    policy = checked_record(path)
    locked = datetime.fromisoformat(policy["locked_at"])
    if (locked.tzinfo is None or policy["trial_sha256"] != protocol["sha256"]
            or policy["action_policy"] != ACTION_POLICY):
        raise ValueError("Invalid forward action thresholds")
    if locked.astimezone(EXCHANGE_TIME).date() > as_of:
        return None
    fresh = [record for record in records
             if datetime.fromisoformat(record["original_issued_at"]) >= locked
             and datetime.fromisoformat(record["paired_at"]) >= locked]
    results = score_trial(protocol, fresh, prices, sessions, action_policy=policy)
    return {
        "policy": ACTION_POLICY, "locked_at": policy["locked_at"], "fresh_batches": len(fresh),
        "requirements": policy["requirements"],
        "horizons": {
            name: {
                **{key: result[key] for key in ("eligible_stock_windows", "pending_windows", "actions")},
                "all_actions_passed": all(
                    row["status"] == "passed_forward_action_check" for row in result["actions"].values()
                ),
            }
            for name, result in results.items()
        },
    }


def daily_trial(directory, prices, sessions, as_of):
    trial = directory / "paper-trial"
    protocol_path = trial / PROTOCOL
    if not protocol_path.is_file():
        return None
    protocol = checked_record(protocol_path)
    records = []
    for pair in sorted(trial.glob("[0-9]*.json")):
        if date.fromisoformat(pair.stem) > as_of:
            continue
        record = checked_pair(pair, protocol)
        original = directory / "prospective-probabilities" / pair.name
        if (record["original_sha256"] != file_digest(original)
                or not verify_registration(original, directory / "paper-ledger")):
            raise ValueError("Paired trial original failed its registered checksum")
        record["original_issued_at"] = json.loads(original.read_text(encoding="utf-8"))["generated_at"]
        records.append(record)
    horizons = score_trial(protocol, records, prices, sessions)
    if not records:
        status = "waiting_for_first_pair"
    elif not sessions:
        status = "waiting_for_market_sessions"
    elif any(result["scored_non_overlapping_windows"] for result in horizons.values()):
        status = "evaluated"
    elif any(result["missing_price_endpoints"] for result in horizons.values()):
        status = "missing_price_endpoints"
    else:
        status = "awaiting_outcomes"
    report = {
        "status": status, "candidate": protocol["candidate"], "locked_at": protocol["locked_at"],
        "cohort_size": len(protocol["cohort"]),
        "batches": len(records), "minimum_probability_pct": 100 * protocol["minimum_probability"],
        "minimum_coverage_pct": 100 * protocol["minimum_coverage"], "horizons": horizons,
    }
    actions = fresh_action_report(trial, protocol, records, prices, sessions, as_of)
    if actions is not None:
        report["fresh_action_evidence"] = actions
    return report


def daily_pair_capture(directory, as_of, benchmark, *, now=lambda: datetime.now(EXCHANGE_TIME)):
    trial = directory / "paper-trial"
    if not (trial / PROTOCOL).is_file():
        return None
    if as_of != now().astimezone(EXCHANGE_TIME).date():
        return {"status": "report_only_for_other_date"}
    if (trial / f"{as_of}.json").is_file():
        return {"status": "already_paired"}

    originals = directory / "prospective-probabilities"
    ledger = directory / "paper-ledger"
    batch = originals / f"{as_of}.json"
    archive = directory / PAPER_ARCHIVE
    if not archive.is_file():
        return {"status": "waiting_for_private_price_archive"}
    if not batch.is_file():
        schedule = directory / "nifty500tri.csv"
        closes = read_prices(schedule).get(benchmark, {}) if schedule.is_file() else {}
        prior = max((day for day in closes if day < as_of), default=None)
        if as_of not in closes or prior is None:
            return {"status": "waiting_for_confirmed_trading_session"}
        if not load_prices(archive, prior, prior):
            return {"status": "waiting_for_latest_adjusted_closes", "required_cutoff": prior.isoformat()}
        capture(archive, "TejHQ NSE adjusted bhavcopy, private personal research", originals,
                now=now, ledger_directory=ledger)
    record = pair_forecasts(trial, batch, ledger, archive, now=now)
    return {"status": "paired", "issue_date": record["issued_on"],
            "counts": {name: len(items) for name, items in record["horizons"].items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial-dir", type=Path, required=True)
    modes = parser.add_subparsers(dest="mode", required=True)
    lock = modes.add_parser("lock")
    lock.add_argument("replay", type=Path)
    lock.add_argument("cohort_batch", type=Path)
    modes.add_parser("lock-actions")
    pair = modes.add_parser("pair")
    pair.add_argument("batch", type=Path)
    pair.add_argument("ledger", type=Path)
    pair.add_argument("prices", type=Path)
    args = parser.parse_args()
    if args.mode == "lock":
        result = lock_trial(args.trial_dir, args.replay, args.cohort_batch)
    elif args.mode == "lock-actions":
        result = lock_action_policy(args.trial_dir)
    else:
        result = pair_forecasts(args.trial_dir, args.batch, args.ledger, args.prices)
        result = {"issue_date": result["issued_on"], "paired_at": result["paired_at"],
                  "counts": {name: len(rows) for name, rows in result["horizons"].items()}}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
