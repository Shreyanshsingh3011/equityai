"""Forward-only comparison of retained board evidence; no duplicated source text."""

from fastapi import HTTPException
from .research_library import digest
from .stock_chat import DISCLAIMER

POLICY = "board-evidence-changes-v1"
NOTICE = "This compares recorded research evidence with the latest supported conclusion baseline. It is not a company announcement feed or an assessment of financial materiality. Only retained records can explain changes. Source text is not copied into comparison baselines."
KINDS = (
    "added",
    "corrected",
    "withdrawn",
    "removed",
    "note_changed",
    "eligibility_lost",
    "eligibility_restored",
)


def key(board_id, note_id):
    return digest([POLICY, str(board_id), note_id])


def history_digest(board):
    return digest(
        sorted(
            (key(board["id"], n["id"]), n["content_hash"], n["evidence_current"])
            for n in board["note_history"]
            if n["status"] != "active"
        )
    )


def snapshot(board):
    value = {
        "policy_version": POLICY,
        "cells": [
            {
                "symbol": c["symbol"],
                "question_key": c["question_key"],
                "notes": [
                    {
                        "key": key(board["id"], n["id"]),
                        "hash": n["content_hash"],
                        "current": n["evidence_current"],
                    }
                    for n in c["notes"]
                ],
            }
            for c in board["cells"]
        ],
        "history_digest": history_digest(board),
    }
    value["content_hash"] = digest(value)
    return value


def note_value(note):
    if not note:
        return None
    return {
        k: note[k]
        for k in (
            "id",
            "symbol",
            "question_key",
            "stance",
            "interpretation",
            "as_of",
            "status",
            "evidence_current",
            "source",
        )
    }


def compare(board, compared_at):
    latest = board["reviews"][-1] if board["reviews"] else None
    result = {
        "policy_version": POLICY,
        "board_id": board["id"],
        "title": board["title"],
        "board_version": board["version"],
        "evidence_version": board["evidence_version"],
        "compared_at": compared_at,
        "baseline_at": latest["created_at"] if latest else None,
        "status": "no_conclusion",
        "baseline_available": False,
        "message": "Record a personal conclusion to start future evidence comparisons.",
        "counts": {k: 0 for k in KINDS},
        "cells": [],
        "history_changed": False,
        "unexplained_version_change": False,
        "needs_review": board["needs_review"],
        "notice": NOTICE,
        "disclaimer": DISCLAIMER,
    }
    baseline = latest.get("evidence_baseline") if latest else None
    if latest and not baseline:
        result.update(
            status="legacy_baseline_unavailable",
            message="This conclusion predates detailed evidence baselines. Its digest cannot reconstruct a detailed comparison. Review the current evidence and record your next conclusion to start tracking.",
        )
    elif baseline:
        if baseline.get("content_hash") != digest(
            {k: v for k, v in baseline.items() if k != "content_hash"}
        ):
            raise HTTPException(
                409, "Evidence comparison baseline integrity check failed"
            )
        if baseline.get("policy_version") != POLICY:
            result.update(
                status="unsupported_baseline",
                message="This baseline uses an unsupported comparison policy. No detailed differences are inferred.",
            )
        else:
            result.update(
                baseline_available=True,
                status="unchanged",
                message="No active evidence differences found since the last conclusion.",
            )
            before = {(c["question_key"], c["symbol"]): c for c in baseline["cells"]}
            current_by_id = {n["id"]: n for n in board["note_history"]}
            current_by_key = {
                key(board["id"], n["id"]): n for n in board["note_history"]
            }
            labels = {q["key"]: q["label"] for q in board["questions"]}
            for cell in board["cells"]:
                prior = before.get((cell["question_key"], cell["symbol"]))
                if prior is None:
                    raise HTTPException(
                        409, "Evidence comparison cells do not match this board"
                    )
                events, replacements = [], set()
                previous_keys = {n["key"] for n in prior["notes"]}

                def event(kind, message, previous=None, current=None):
                    result["counts"][kind] += 1
                    events.append(
                        {
                            "kind": kind,
                            "message": message,
                            "previous": note_value(previous),
                            "current": note_value(current),
                        }
                    )

                for old in prior["notes"]:
                    retained = current_by_key.get(old["key"])
                    if retained is None:
                        event(
                            "removed",
                            "The original note or its source was deleted. Its text is not retained in the baseline.",
                        )
                        continue
                    if (retained["symbol"], retained["question_key"]) != (
                        cell["symbol"],
                        cell["question_key"],
                    ):
                        raise HTTPException(
                            409, "Evidence comparison note identity mismatch"
                        )
                    if retained["status"] == "superseded":
                        successor, visited = retained, set()
                        while successor and successor["status"] == "superseded":
                            if successor["id"] in visited or len(visited) >= 400:
                                raise HTTPException(
                                    409, "Invalid evidence correction chain"
                                )
                            visited.add(successor["id"])
                            successor = current_by_id.get(
                                successor.get("replacement_id")
                            )
                            if successor and (
                                successor["symbol"],
                                successor["question_key"],
                            ) != (cell["symbol"], cell["question_key"]):
                                raise HTTPException(
                                    409, "Evidence correction belongs to another cell"
                                )
                        if successor and successor["status"] == "active":
                            replacements.add(key(board["id"], successor["id"]))
                        event(
                            "corrected",
                            "The original note was superseded. Follow the retained correction chain; an unavailable replacement is not revived.",
                            retained,
                            (
                                successor
                                if successor and successor["status"] == "active"
                                else None
                            ),
                        )
                    elif retained["status"] == "withdrawn":
                        event(
                            "withdrawn",
                            "The original note was withdrawn and no longer counts as active evidence.",
                            retained,
                        )
                    elif retained["status"] == "active":
                        if retained["content_hash"] != old["hash"]:
                            event(
                                "note_changed",
                                "The retained note record changed. The baseline stores a fingerprint, not an earlier text copy.",
                                current=retained,
                            )
                        elif retained["evidence_current"] != old["current"]:
                            lost = not retained["evidence_current"]
                            event(
                                "eligibility_lost" if lost else "eligibility_restored",
                                (
                                    "The linked source or reviewed observation is no longer eligible."
                                    if lost
                                    else "The retained evidence is eligible again."
                                ),
                                current=retained,
                            )
                    else:
                        raise HTTPException(409, "Unsupported evidence note status")
                for note in cell["notes"]:
                    fingerprint = key(board["id"], note["id"])
                    if (
                        fingerprint not in previous_keys
                        and fingerprint not in replacements
                    ):
                        event(
                            "added",
                            "A new active evidence note was recorded.",
                            current=note,
                        )
                if events:
                    result["cells"].append(
                        {
                            "symbol": cell["symbol"],
                            "question_key": cell["question_key"],
                            "label": labels[cell["question_key"]],
                            "before": {
                                "active": len(prior["notes"]),
                                "current": sum(n["current"] for n in prior["notes"]),
                            },
                            "after": {
                                "active": len(cell["notes"]),
                                "current": sum(
                                    n["evidence_current"] for n in cell["notes"]
                                ),
                            },
                            "events": events,
                        }
                    )
            result["history_changed"] = (
                history_digest(board) != baseline["history_digest"]
            )
            result["unexplained_version_change"] = (
                not board["latest_review_current"]
                and not result["cells"]
                and not result["history_changed"]
            )
            if (
                result["cells"]
                or result["history_changed"]
                or result["unexplained_version_change"]
            ):
                result.update(
                    status="changed",
                    message="Review the recorded evidence differences before updating your personal conclusion.",
                )
    result["changed_cells"] = len(result["cells"])
    result["content_hash"] = digest(result)
    return result
