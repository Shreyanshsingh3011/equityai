"""Deterministic, private presentation of already-recorded investor research."""

from html import escape
import re
from urllib.parse import quote, urlsplit

from .research_library import digest
from .stock_chat import DISCLAIMER

POLICY = "private-research-memo-v1"
NOTICE = "This report arranges your recorded research. It does not generate company claims or authenticate sources. Coverage is not a quality score. Private source excerpts may require permission before sharing. Downloaded copies do not update when evidence changes."


def source_url(value):
    try:
        parts = urlsplit(value or "")
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or any(ord(c) < 32 for c in value)
        ):
            return None
        return quote(value, safe=":/?&=%#+;,@~-")
    except ValueError:
        return None


def md(value):
    return re.sub(
        r"([\\`*_{}\[\]()#+.!|>~\-])", r"\\\1", escape(str(value), quote=False)
    )


def assemble(board, symbols, generated_at):
    selected = [symbol for symbol in board["symbols"] if symbol in symbols]
    sections, citations, lookup = [], [], {}
    coverage = {"cells": 0, "with_current_evidence": 0, "missing": 0, "changed": 0}
    positions = {"support": 0, "challenge": 0, "context": 0}
    for question in board["questions"]:
        companies = []
        for symbol in selected:
            cell = next(
                c
                for c in board["cells"]
                if c["question_key"] == question["key"] and c["symbol"] == symbol
            )
            coverage["cells"] += 1
            coverage[
                {
                    "evidence_recorded": "with_current_evidence",
                    "missing_evidence": "missing",
                    "evidence_changed": "changed",
                }[cell["status"]]
            ] += 1
            notes = []
            for note in cell["notes"]:
                key = digest(
                    [
                        note["document_id"],
                        note["document_kind"],
                        note["page"],
                        note["excerpt"],
                        note["source_hash"],
                    ]
                )
                if key not in lookup:
                    lookup[key] = len(citations) + 1
                    citations.append(
                        {
                            "number": lookup[key],
                            "document_id": note["document_id"],
                            "document_kind": note["document_kind"],
                            "page": note["page"],
                            "excerpt": note["excerpt"],
                            "source_hash": note["source_hash"],
                            "title": note["source"].get("title", "Unavailable source"),
                            "published_on": note["source"].get("published_on"),
                            "url": source_url(note["source"].get("url")),
                            "available": note["source"]["available"],
                            "illustrative": note["source"].get("illustrative", False),
                            "independently_validated": False,
                        }
                    )
                positions[note["stance"]] += 1
                notes.append(
                    {
                        "id": note["id"],
                        "stance": note["stance"],
                        "interpretation": note["interpretation"],
                        "as_of": note["as_of"],
                        "evidence_current": note["evidence_current"],
                        "citation": lookup[key],
                        "linked_observation": bool(note.get("observation_id")),
                    }
                )
            companies.append(
                {"symbol": symbol, "status": cell["status"], "notes": notes}
            )
        sections.append(
            {
                "key": question["key"],
                "label": question["label"],
                "prompt": question["prompt"],
                "companies": companies,
            }
        )
    latest = board["reviews"][-1] if board["reviews"] else None
    memo = {
        "policy_version": POLICY,
        "title": board["title"],
        "board_id": board["id"],
        "board_version": board["version"],
        "evidence_version": board["evidence_version"],
        "template": board["template"],
        "symbols": selected,
        "generated_at": generated_at,
        "review_on": board["review_on"],
        "needs_review": board["needs_review"],
        "coverage": coverage,
        "positions": positions,
        "sections": sections,
        "citations": citations,
        "conclusion": (
            {
                "text": latest["conclusion"],
                "recorded_at": latest["created_at"],
                "evidence_current": board["latest_review_current"],
                "applies_to": board["symbols"],
                "coverage_when_recorded": latest["coverage"],
            }
            if latest
            else None
        ),
        "notice": NOTICE,
        "disclaimer": DISCLAIMER,
        "independently_validated": False,
    }
    memo["content_hash"] = digest(memo)
    return memo


def status(value):
    return {
        "evidence_recorded": "Evidence recorded",
        "missing_evidence": "Missing evidence",
        "evidence_changed": "Evidence needs review",
    }[value]


def stance(value):
    return {
        "support": "Supporting evidence",
        "challenge": "Counter-evidence",
        "context": "Context",
    }[value]


def markdown(m):
    c = m["coverage"]
    lines = [
        "# " + md(m["title"]),
        "",
        "Private research memo · EquityAI",
        "",
        "Companies: " + ", ".join(m["symbols"]),
        "Generated: " + m["generated_at"],
        "",
        m["notice"],
        "",
        m["disclaimer"],
        "",
        f"Coverage: {c['with_current_evidence']}/{c['cells']} cells have current evidence; {c['missing']} missing; {c['changed']} need review.",
        "Coverage is not a measure of investment merit.",
        "",
    ]
    if m["needs_review"]:
        lines += [
            "**Review needed: evidence changed or a scheduled review is due.**",
            "",
        ]
    lines += ["## Board-wide personal conclusion", ""]
    if m["conclusion"]:
        v = m["conclusion"]
        lines += [
            "Applies to: " + ", ".join(v["applies_to"]),
            "Recorded: " + v["recorded_at"],
            (
                "Evidence snapshot current."
                if v["evidence_current"]
                else "Evidence changed since this conclusion."
            ),
            "",
            md(v["text"]),
            "",
        ]
    else:
        lines += ["No personal conclusion recorded.", ""]
    for section in m["sections"]:
        lines += ["## " + md(section["label"]), "", md(section["prompt"]), ""]
        for company in section["companies"]:
            lines += ["### " + company["symbol"], "", status(company["status"]), ""]
            if not company["notes"]:
                lines += [
                    "No evidence note recorded. This research gap has not been filled.",
                    "",
                ]
            for note in company["notes"]:
                lines += [
                    f"**{stance(note['stance'])} [{note['citation']}]**",
                    "",
                    md(note["interpretation"]),
                    "",
                    "Personal interpretation · as of "
                    + note["as_of"]
                    + (
                        " · evidence current"
                        if note["evidence_current"]
                        else " · evidence needs review"
                    ),
                    "",
                ]
    lines += ["## Source appendix", ""]
    if not m["citations"]:
        lines += ["No source excerpts recorded.", ""]
    for source in m["citations"]:
        lines += [
            f"### [{source['number']}] " + md(source["title"]),
            "",
            f"Page {source['page']} · published {source['published_on'] or 'unavailable'}",
            (
                "Synthetic example, not real-company evidence."
                if source["illustrative"]
                else "Account-supplied source; not independently authenticated."
            ),
            (
                "Source available at export."
                if source["available"]
                else "Source unavailable at export."
            ),
            "",
        ]
        lines += ["> " + md(line) for line in source["excerpt"].splitlines()]
        if source["url"]:
            lines += ["", "[Recorded source link](" + source["url"] + ")"]
        lines += [""]
    lines += [
        "---",
        m["disclaimer"],
        "Private snapshot · " + m["policy_version"],
        "Content digest: " + m["content_hash"],
        "A digest checks content integrity, not financial accuracy.",
        "",
    ]
    return "\n".join(lines)


STYLE = """@page{size:A4;margin:18mm}*{box-sizing:border-box}body{margin:0;background:#f2f5f2;color:#1c2b27;font:15px/1.7 system-ui,sans-serif}.paper{max-width:900px;margin:32px auto;background:white;padding:48px;border:1px solid #dae4dc;border-radius:16px}h1{font-size:34px;line-height:1.2;letter-spacing:-1px}h2{font-size:23px;margin-top:32px}h3{font-size:17px}.kicker{font-size:11px;letter-spacing:2px;font-weight:700;color:#315b43}.meta,.small{font-size:12px;color:#4c5d53}.notice{padding:16px;background:#f1f5f1;border-radius:8px}.warning{padding:14px;background:#fff1db;color:#704213}.company,.conclusion{border-top:1px solid #dfe7e1;padding:12px 0}.note{padding:12px 16px;margin:12px 0;border-left:3px solid #718290;background:#f5f7f5}.support{border-left-color:#24653f}.challenge{border-left-color:#a76720}.text,blockquote{white-space:pre-wrap;overflow-wrap:anywhere}blockquote{margin:12px 0;padding-left:16px;border-left:2px solid #d4dfd7}.badge{font-size:11px;font-weight:700;text-transform:uppercase}a{color:#1c6342;overflow-wrap:anywhere}.hash{overflow-wrap:anywhere;font-family:monospace}footer{margin-top:32px;border-top:1px solid #dfe7e1;padding-top:18px}.sources article{margin:22px 0}h2,h3{break-after:avoid}.note{break-inside:avoid}@media(max-width:600px){.paper{margin:0;padding:24px;border:0;border-radius:0}h1{font-size:28px}}@media print{body{background:white;font-size:11pt}.paper{max-width:none;margin:0;padding:0;border:0;border-radius:0}a{color:#1c2b27}.notice,.note{print-color-adjust:exact}h1{font-size:26pt}}"""


def html(m):
    e = lambda v: escape(str(v), quote=True)
    c = m["coverage"]
    out = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><meta name="referrer" content="no-referrer"><title>'
        + e(m["title"])
        + " · EquityAI private memo</title><style>"
        + STYLE
        + '</style></head><body><main class="paper"><p class="kicker">EQUITYAI · PRIVATE RESEARCH MEMO</p><h1>'
        + e(m["title"])
        + '</h1><p class="meta">'
        + e(", ".join(m["symbols"]))
        + " · generated "
        + e(m["generated_at"])
        + '</p><p class="notice">'
        + e(m["notice"])
        + '</p><p class="small">'
        + e(m["disclaimer"])
        + "</p>",
        f'<p><strong>{c["with_current_evidence"]}/{c["cells"]}</strong> cells with current evidence · {c["missing"]} missing · {c["changed"]} need review.</p><p class="small">Coverage is not a measure of investment merit.</p>',
    ]
    if m["needs_review"]:
        out.append(
            '<p class="warning">Review needed: evidence changed or a scheduled review is due.</p>'
        )
    out.append('<section class="conclusion"><h2>Board-wide personal conclusion</h2>')
    if m["conclusion"]:
        v = m["conclusion"]
        out.append(
            '<p class="meta">Applies to '
            + e(", ".join(v["applies_to"]))
            + " · recorded "
            + e(v["recorded_at"])
            + '</p><p class="'
            + ("small" if v["evidence_current"] else "warning")
            + '">'
            + (
                "Evidence snapshot current."
                if v["evidence_current"]
                else "Evidence changed since this conclusion."
            )
            + '</p><p class="text">'
            + e(v["text"])
            + "</p>"
        )
    else:
        out.append("<p>No personal conclusion recorded.</p>")
    out.append("</section>")
    for section in m["sections"]:
        out.append(
            "<section><h2>"
            + e(section["label"])
            + '</h2><p class="text">'
            + e(section["prompt"])
            + "</p>"
        )
        for company in section["companies"]:
            out.append(
                '<div class="company"><h3>'
                + e(company["symbol"])
                + '</h3><p class="small">'
                + status(company["status"])
                + "</p>"
            )
            if not company["notes"]:
                out.append(
                    "<p>No evidence note recorded. This research gap has not been filled.</p>"
                )
            for note in company["notes"]:
                out.append(
                    '<article class="note '
                    + note["stance"]
                    + '"><span class="badge">'
                    + stance(note["stance"])
                    + ' <a href="#source-'
                    + str(note["citation"])
                    + '">['
                    + str(note["citation"])
                    + ']</a></span><p class="text">'
                    + e(note["interpretation"])
                    + '</p><p class="small">Personal interpretation · as of '
                    + e(note["as_of"])
                    + " · "
                    + (
                        "evidence current"
                        if note["evidence_current"]
                        else "evidence needs review"
                    )
                    + "</p></article>"
                )
            out.append("</div>")
        out.append("</section>")
    out.append('<section class="sources"><h2>Source appendix</h2>')
    if not m["citations"]:
        out.append("<p>No source excerpts recorded.</p>")
    for source in m["citations"]:
        out.append(
            '<article id="source-'
            + str(source["number"])
            + '"><h3>['
            + str(source["number"])
            + "] "
            + e(source["title"])
            + '</h3><p class="meta">Page '
            + str(source["page"])
            + " · published "
            + e(source["published_on"] or "unavailable")
            + '</p><p class="small">'
            + (
                "Synthetic example, not real-company evidence."
                if source["illustrative"]
                else "Account-supplied source; not independently authenticated."
            )
            + (
                " Source available at export."
                if source["available"]
                else " Source unavailable at export."
            )
            + "</p><blockquote>"
            + e(source["excerpt"])
            + "</blockquote>"
        )
        if source["url"]:
            out.append(
                '<a href="'
                + e(source["url"])
                + '" target="_blank" rel="noopener noreferrer">Recorded source link</a>'
            )
        out.append("</article>")
    out.append(
        "</section><footer><p>"
        + e(m["disclaimer"])
        + '</p><p class="small">Private snapshot · '
        + POLICY
        + ' · downloaded copies do not update.</p><p class="small hash">Content digest: '
        + m["content_hash"]
        + '</p><p class="small">A digest checks content integrity, not financial accuracy.</p></footer></main></body></html>'
    )
    return "".join(out)


def build(board, symbols, generated_at):
    memo = assemble(board, symbols, generated_at)
    return {"memo": memo, "markdown": markdown(memo), "html": html(memo)}
