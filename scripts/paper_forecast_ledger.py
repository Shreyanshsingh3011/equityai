"""Bind private paper decisions to the probabilities and inputs saved at issue time."""

import hashlib
import json
from collections import Counter
from math import isfinite

from alpha.signal_outcomes import ACTION_BY_VIEW
from alpha.signal_probabilities import BLEND_MODEL


TRACE_POLICY = "paper-decision-at-90-v1"
ISSUE_PROBABILITY = .90


def file_digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def record_digest(value):
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def decision(forecast):
    probabilities = forecast["probabilities"][BLEND_MODEL]
    outcome = ACTION_BY_VIEW[forecast["experimental_view"]]
    if set(probabilities) != set(ACTION_BY_VIEW.values()) or (
        any(not isfinite(p) or not 0 <= p <= 1 for p in probabilities.values())
        or abs(sum(probabilities.values()) - 1) > 1e-8
        or probabilities[outcome] != max(probabilities.values())
    ):
        raise ValueError("Invalid saved paper-forecast probabilities")
    action = outcome if probabilities[outcome] >= ISSUE_PROBABILITY else "no_call"
    if "decision" in forecast and forecast["decision"] != action:
        raise ValueError("Saved action disagrees with the frozen decision threshold")
    return action


def decision_counts(record):
    counts = Counter(decision(forecast) for forecast in record["items"].values())
    return {action: counts[action] for action in (*ACTION_BY_VIEW.values(), "no_call")}


def seal_trace(batch):
    batch["trace_policy"] = TRACE_POLICY
    batch["minimum_issue_probability"] = ISSUE_PROBABILITY
    batch["trace_sha256"] = record_digest(batch)


def verify_trace(batch):
    # Original batches predate this trace. They can still be registered against
    # the exact bytes already saved, without claiming additional original fields.
    if not any(key in batch for key in ("trace_policy", "minimum_issue_probability", "trace_sha256")):
        return
    if batch.get("trace_policy") != TRACE_POLICY or batch.get("minimum_issue_probability") != ISSUE_PROBABILITY:
        raise ValueError("Unsupported paper forecast trace policy")
    payload = {key: value for key, value in batch.items() if key != "trace_sha256"}
    if batch.get("trace_sha256") != record_digest(payload):
        raise ValueError("Paper forecast trace checksum does not match")


def verify_registration(batch_path, ledger_directory):
    registration_path = ledger_directory / batch_path.name
    if not registration_path.is_file():
        return False
    registration = json.loads(registration_path.read_text(encoding="utf-8"))
    if registration.get("original_sha256") != file_digest(batch_path):
        raise ValueError("Frozen forecast differs from the registered original")
    return True
