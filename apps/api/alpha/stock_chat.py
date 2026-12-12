"""Stock-specific, reproducible research conversations with stored evidence receipts."""

import hashlib
import json
import re
import base64
from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update, func, cast, type_coerce, JSON, and_, or_
from . import market
from .data import current_cutoff
from .issuer_quarterly_evidence import TOPIC as EARNINGS_EXPECTATIONS, quarterly_answer
from .metrics import REGISTRY
from .scoring import universe, _score
from .signal_parameters import parameter_snapshot
from .store import Resource, Usage, db, now, insert_once, audit

DISCLAIMER = "Investments in securities are subject to market risk. You may lose capital. This is a research explanation, not a personalized buy or sell recommendation or a guarantee of returns."
POLICY = "stock-evidence-chat-v1"
DEFAULT_RULES = [
    {"metric_id": "01-01", "operator": "gte", "threshold": 15},
    {"metric_id": "02-01", "operator": "gte", "threshold": 10},
    {"metric_id": "03-01", "operator": "lte", "threshold": 30},
    {"metric_id": "04-01", "operator": "lte", "threshold": 1},
]


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    metric_id: str = Field(pattern=r"^\d{2}-\d{2}$")
    operator: Literal["gte", "lte"]
    threshold: float = Field(ge=-1e15, le=1e15)

    @model_validator(mode="after")
    def known_metric(self):
        if self.metric_id not in REGISTRY:
            raise ValueError("Unknown metric parameter")
        return self


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    conversation_id: UUID
    request_id: UUID = Field(default_factory=uuid4)
    symbol: str = Field(min_length=1, max_length=32)
    question: str = Field(min_length=1, max_length=1000)
    horizon: Literal["long_term", "swing"] = "long_term"
    as_of: date | None = None
    dataset_version: str = Field(min_length=1, max_length=200)
    bullish_above: float = Field(default=65, ge=1, le=100)
    bearish_below: float = Field(default=35, ge=0, le=99)
    minimum_coverage: float = Field(default=0.7, ge=0.6, le=1)
    criteria: list[Criterion] = Field(
        default_factory=lambda: [Criterion(**r) for r in DEFAULT_RULES], max_length=8
    )

    @model_validator(mode="after")
    def thresholds(self):
        if not self.question.strip():
            raise ValueError("Enter a research question")
        if any(ord(char) < 32 and char not in "\n\r\t" for char in self.question):
            raise ValueError("Question contains unsupported control characters")
        if self.bearish_below >= self.bullish_above:
            raise ValueError("Bearish threshold must be below bullish threshold")
        if len({r.metric_id for r in self.criteria}) != len(self.criteria):
            raise ValueError("Use each metric parameter once")
        return self


def requested_metrics(question):
    text = question.lower()
    aliases = {
        "roe": "01-01",
        "return on equity": "01-01",
        "revenue growth": "02-01",
        "net margin": "01-15",
        "p/e": "03-01",
        "pe": "03-01",
        "debt to equity": "04-01",
        "debt/equity": "04-01",
        "rsi": "05-01",
    }
    found = {
        id
        for phrase, id in aliases.items()
        if re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text)
    }
    found.update(
        id
        for id, metric in REGISTRY.items()
        if id in text or metric.name.lower() in text
    )
    return sorted(found)[:5]


def topic(question):
    text = question.lower()
    if re.search(r"\b(?:earnings|results|revenue|profit)\b", text) and re.search(
        r"\b(?:surprises?|expectations?|estimates?|expected|consensus)\b", text
    ):
        return EARNINGS_EXPECTATIONS
    if re.search(r"\b(last quarter|previous quarter|quarterly)\b", text):
        return "quarter_comparison"
    # Input selects a supported lens; it can never execute tools or change policy.
    if re.search(
        r"\b(news|announcement|target price|tomorrow|guarantee|allocation)\b", text
    ):
        return "unsupported"
    if re.search(r"\b(sell|bearish|downside|avoid)\b", text):
        return "sell_case"
    if re.search(r"\b(buy|bullish|upside)\b", text):
        return "buy_case"
    if re.search(r"\b(risk|risks|drawdown|volatility|debt)\b", text):
        return "risk"
    if re.search(
        r"\b(parameter|parameters|rule|rules|criteria|filter|filters)\b", text
    ):
        return "parameters"
    if re.search(r"\b(valuation|cheap|expensive|pe|p/e)\b", text):
        return "valuation"
    if re.search(
        r"\b(score|why|explain|fundamentals|analysis|support|evidence)\b", text
    ):
        return "overview"
    if requested_metrics(question):
        return "metrics"
    return "unsupported"


def seal_receipt(receipt):
    receipt["evidence_hash"] = hashlib.sha256(
        json.dumps(receipt, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    return receipt


def explain_quarterly(body, version):
    evidence, lines = quarterly_answer(body.symbol, body.question, as_of=body.as_of)
    return seal_receipt({
        "symbol": body.symbol,
        "question": body.question,
        "topic": EARNINGS_EXPECTATIONS,
        "status": "answered" if evidence["quarter"] else "insufficient_evidence",
        "policy_version": POLICY,
        "generated_at": now(),
        "as_of": evidence["asOf"],
        "dataset_version": version,
        "data_status": "issuer_evidence",
        "source_snapshot_id": None,
        "view": "insufficient_evidence",
        "illustrative": False,
        "answer": lines,
        "disclaimer": DISCLAIMER,
        "parameters": {
            "horizon": body.horizon,
            "bullish_above": body.bullish_above,
            "bearish_below": body.bearish_below,
            "minimum_coverage": body.minimum_coverage,
            "criteria": [rule.model_dump() for rule in body.criteria],
            "criteria_status": "not_applied",
        },
        "score": {"score": None, "coverage": 0},
        "factors": [],
        "evidence": [],
        "limitations": [],
        "quarterly_evidence": evidence,
    })


def explain(body, version, cutoff):
    lens = topic(body.question)
    if lens == EARNINGS_EXPECTATIONS:
        return explain_quarterly(body, version)
    stocks = universe(cutoff, version)
    if body.symbol not in stocks:
        raise HTTPException(404, "Company is not in this source version")
    stock = stocks[body.symbol]
    scored = _score(body.symbol, body.horizon, cutoff, version)
    ids = (
        set(scored["metric_details"])
        | {r.metric_id for r in body.criteria}
        | {"03-01", "09-03", "09-08"}
        | set(requested_metrics(body.question))
    )
    evidence = []
    for id in sorted(ids):
        row = stock["metrics"][id]
        evidence.append(
            {
                **row,
                "evidence_id": body.symbol + "/" + id,
                "formula": REGISTRY[id].formula,
                "source_snapshot_id": stock.get("snapshot_id"),
            }
        )
    by_id = {r["id"]: r for r in evidence}
    applied = []
    for rule in body.criteria:
        row = by_id[rule.metric_id]
        value = row["value"]
        result = (
            "unavailable"
            if value is None or row["validity_status"] != "valid"
            else (
                "pass"
                if (
                    value >= rule.threshold
                    if rule.operator == "gte"
                    else value <= rule.threshold
                )
                else "fail"
            )
        )
        applied.append(
            {
                **rule.model_dump(),
                "name": row["name"],
                "value": value,
                "unit": row["unit"],
                "result": result,
                "reason": row["reason"],
                "evidence_id": row["evidence_id"],
            }
        )
    complete = (
        scored["score"] is not None and scored["coverage"] >= body.minimum_coverage
    )
    view = (
        "insufficient_evidence"
        if not complete
        else (
            "bullish"
            if scored["score"] >= body.bullish_above
            else "bearish" if scored["score"] <= body.bearish_below else "mixed"
        )
    )
    criteria_status = (
        "not_applied"
        if not applied
        else (
            "not_met"
            if any(r["result"] == "fail" for r in applied)
            else (
                "incomplete"
                if any(r["result"] == "unavailable" for r in applied)
                else "met"
            )
        )
    )
    factors = []
    for name, component in scored["components"].items():
        factors.append(
            {
                "factor": name,
                **component,
                "stance": (
                    "unavailable"
                    if component["score"] is None
                    else "support" if component["score"] >= 50 else "caution"
                ),
                "evidence_ids": [
                    body.symbol + "/" + id for id in component["metric_ids"]
                ],
            }
        )
    support = [f for f in factors if f["stance"] == "support" and f["weight"] > 0]
    caution = [f for f in factors if f["stance"] == "caution" and f["weight"] > 0]
    support.sort(key=lambda f: (f["score"] - 50) * f["effective_weight"], reverse=True)
    caution.sort(key=lambda f: (50 - f["score"]) * f["effective_weight"], reverse=True)
    fmt = (
        lambda fs: ", ".join(
            f'{f["factor"]} ({f["score"]:.2f}/100, {f["contribution"]:.2f} points)'
            for f in fs[:3]
        )
        or "No available factor on this side of the peer midpoint"
    )
    lines = [
        f'{body.symbol}: {view.replace("_", " ")} model view. Score {scored["score"] if scored["score"] is not None else "unavailable"}/100; available factor weight {scored["coverage"]:.0%}.'
    ]
    if lens == "unsupported":
        lines.append(
            "This evidence chat supports buy/sell cases, score, valuation, risks and applied parameters. It cannot verify news, forecast a target price or future return, or decide a personal allocation. Choose a suggested question; the evidence below remains available."
        )
    elif lens == "quarter_comparison":
        from .research_pilot import quarter_comparison

        comparison = quarter_comparison(body.symbol, version, cutoff=cutoff)
        if comparison["status"] == "insufficient_evidence":
            lines.append(comparison["reason"])
        else:
            lines.append(
                f"Reported quarterly comparison: {comparison['before_period']} to {comparison['after_period']}."
            )
            lines.extend(
                f"{r['field']}: {r['before']} to {r['after']} {r['unit']}; change {r['delta']}."
                for r in comparison["items"]
            )
    elif lens == "buy_case":
        lines.append(
            "Buy-case support relative to available sector peers: " + fmt(support) + "."
        )
        lines.append("Evidence against the buy case: " + fmt(caution) + ".")
    elif lens == "sell_case":
        lines.append(
            "Sell-case concerns relative to available sector peers: "
            + fmt(caution)
            + "."
        )
        lines.append(
            "Counter-evidence against selling: "
            + fmt(support)
            + ". A failed filter alone does not establish a sell case."
        )
    elif lens == "valuation":
        row = by_id["03-01"]
        lines.append(
            f'Trailing reported P/E: {row["value"] if row["value"] is not None else "unavailable"} {row["unit"]}. A multiple alone does not establish fair value or a target price.'
        )
    elif lens == "risk":
        lines.append(
            "Risk observations: "
            + "; ".join(
                f'{by_id[id]["name"]}: {by_id[id]["value"] if by_id[id]["value"] is not None else "unavailable"} {by_id[id]["unit"]}'
                for id in ["09-03", "09-08"]
            )
            + ". Historical risk measures do not predict future losses."
        )
    else:
        lines.extend(
            [
                "Relative strengths: " + fmt(support) + ".",
                "Relative concerns: " + fmt(caution) + ".",
            ]
        )
    lines.append(
        f'Your selected criteria: {criteria_status.replace("_", " ")}. They are separate from the factor score; changing a filter does not change the scoring weights. Numeric thresholds must be changed in Applied parameters, not inferred from chat text.'
    )
    if lens != "unsupported":
        for id in requested_metrics(body.question):
            row = by_id[id]
            lines.append(
                f'{row["name"]}: {row["value"] if row["value"] is not None else "unavailable"} {row["unit"]} [{row["evidence_id"]}]. Formula: {row["formula"]}. Financial period {row["period_end"] or "unavailable"}; price session {row["as_of"] or "unavailable"}.'
                + (f' Missing-input reason: {row["reason"]}.' if row["reason"] else "")
            )
    simulated = stock["data_status"] == "simulated"
    if re.search(r"\b(simple|simply|beginner|plain language)\b", body.question.lower()):
        lines.append(
            "In plain language: quality describes profitability, growth describes reported business expansion, valuation compares price with reported fundamentals, and resilience describes financial strength. A score compares available sector peers; it is not a probability of profit. Missing evidence means we do not know, not that the company passed a check."
        )
    limitations = list(scored["warnings"]) + [
        "Unavailable observations are excluded, never treated as zero or passing.",
        "No independent news, personal suitability or future-price evidence is included.",
    ]
    if simulated:
        lines.insert(
            0,
            "Illustrative analysis using synthetic data. No investment conclusion can be drawn from these fixtures.",
        )
    else:
        limitations.append(
            "Internal development source; market-data display rights, adjustments and original publication timing remain under review."
        )
    peers = {
        symbol: peer["metrics"] for symbol, peer in stocks.items()
        if stock["price_as_of"] is not None
        and peer["price_as_of"] == stock["price_as_of"]
        and peer["data_status"] == stock["data_status"]
        and peer["sector"] == stock["sector"]
    }
    snapshot = parameter_snapshot(stock["metrics"], stock["price_as_of"], peers.values())
    snapshot["sector"] = stock["sector"]
    snapshot["peer_symbols"] = sorted(peers)
    receipt = {
        "symbol": body.symbol,
        "question": body.question,
        "topic": lens,
        "status": (
            "unsupported_question"
            if lens == "unsupported"
            else (
                "insufficient_evidence"
                if lens == "quarter_comparison"
                and comparison["status"] == "insufficient_evidence"
                else "answered"
            )
        ),
        "policy_version": POLICY,
        "generated_at": now(),
        "as_of": cutoff,
        "dataset_version": version,
        "data_status": stock["data_status"],
        "source_snapshot_id": stock.get("snapshot_id"),
        "view": view,
        "illustrative": simulated,
        "answer": lines,
        "disclaimer": DISCLAIMER,
        "parameters": {
            "horizon": body.horizon,
            "bullish_above": body.bullish_above,
            "bearish_below": body.bearish_below,
            "minimum_coverage": body.minimum_coverage,
            "criteria": applied,
            "criteria_status": criteria_status,
        },
        "score": scored,
        "parameter_snapshot": snapshot,
        "factors": factors,
        "evidence": evidence,
        "limitations": limitations,
        "supported_questions": [
            "Why a buy case?",
            "Why a sell case?",
            "What are the risks?",
            "Explain the applied parameters",
            "Explain valuation",
        ],
    }
    return seal_receipt(receipt)


def prefix(user, conversation):
    owner = hashlib.sha256(user.id.encode()).hexdigest()[:32]
    return f"chat:{owner}:{conversation}:"


def verified_receipt(payload):
    try:
        value = json.loads(payload)
        if not isinstance(value, dict):
            raise ValueError()
        original = {
            key: item
            for key, item in value.items()
            if key
            not in {
                "id",
                "conversation_id",
                "request_id",
                "request_hash",
                "evidence_hash",
            }
        }
        digest = hashlib.sha256(
            json.dumps(original, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
        if value.get("evidence_hash") != digest:
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(
            409, "Saved evidence could not be verified. Start a new analysis."
        )
    return value


def conversation_query(user_id, symbol, dialect, limit=10, before=None):
    """Project short summaries in SQL; never load full evidence bodies for the list."""
    payload = (
        type_coerce(Resource.payload, JSON)
        if dialect == "sqlite"
        else cast(Resource.payload, JSON)
    )
    conversation = func.substr(Resource.id, 39, 36)
    rows = (
        select(
            Resource.id.label("last_id"),
            Resource.created_at.label("updated_at"),
            conversation.label("conversation_id"),
            payload["symbol"].as_string().label("symbol"),
            payload["question"].as_string().label("last_question"),
            func.count().over(partition_by=conversation).label("turn_count"),
            func.row_number()
            .over(
                partition_by=conversation,
                order_by=(Resource.created_at.desc(), Resource.id.desc()),
            )
            .label("position"),
        )
        .where(
            Resource.user_id == user_id,
            Resource.kind == "stock_chat",
            True if symbol is None else payload["symbol"].as_string() == symbol,
        )
        .subquery()
    )
    query = select(
        rows.c.last_id,
        rows.c.updated_at,
        rows.c.conversation_id,
        rows.c.symbol,
        rows.c.last_question,
        rows.c.turn_count,
    ).where(rows.c.position == 1)
    if before:
        try:
            at, id = json.loads(base64.b64decode(before, altchars=b"-_", validate=True))
            if (
                not isinstance(at, str)
                or not isinstance(id, str)
                or len(id) > 128
                or len(at) > 40
            ):
                raise ValueError()
            datetime.fromisoformat(at)
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(422, "Invalid saved-conversation page") from None
        # Apply the cursor after selecting each latest turn, so older turns cannot
        # resurrect a conversation on later pages.
        query = query.where(
            or_(
                rows.c.updated_at < at,
                and_(rows.c.updated_at == at, rows.c.last_id < id),
            )
        )
    return query.order_by(rows.c.updated_at.desc(), rows.c.last_id.desc()).limit(
        limit + 1
    )


def router(current_user):
    r = APIRouter(prefix="/api/v1/stock-chat")

    @r.get("/parameters")
    def parameters():
        return {
            "dataset_version": market.state()["version"],
            "as_of": current_cutoff(),
            "defaults": DEFAULT_RULES,
            "metrics": [
                {"id": id, "name": m.name, "unit": m.unit} for id, m in REGISTRY.items()
            ],
            "disclaimer": DISCLAIMER,
            "daily_turn_limit": 100,
            "conversation_turn_limit": 20,
        }

    @r.get("/conversations")
    def conversations(
        symbol: str = Query(min_length=1, max_length=32),
        limit: int = Query(default=10, ge=1, le=20),
        before: str | None = Query(default=None, max_length=320),
        user=Depends(current_user),
    ):
        with db() as s:
            rows = list(
                s.execute(
                    conversation_query(
                        user.id, symbol, s.bind.dialect.name, limit, before
                    )
                ).mappings()
            )
        more = len(rows) > limit
        items = [dict(row) for row in rows[:limit]]
        cursor = (
            base64.urlsafe_b64encode(
                json.dumps([items[-1]["updated_at"], items[-1]["last_id"]]).encode()
            ).decode()
            if more
            else None
        )
        return {
            "items": [
                {key: value for key, value in item.items() if key != "last_id"}
                for item in items
            ],
            "next_cursor": cursor,
            "disclaimer": DISCLAIMER,
        }

    @r.get("/conversations/{conversation_id}")
    def history(conversation_id: UUID, user=Depends(current_user)):
        with db() as s:
            rows = s.scalars(
                select(Resource)
                .where(
                    Resource.user_id == user.id,
                    Resource.kind == "stock_chat",
                    Resource.id.like(prefix(user, conversation_id) + "%"),
                )
                .order_by(Resource.created_at, Resource.id)
                .limit(20)
            )
            return {
                "items": [verified_receipt(row.payload) for row in rows],
                "disclaimer": DISCLAIMER,
                "evidence_verified": True,
            }

    @r.post("/messages")
    def message(body: ChatRequest, user=Depends(current_user)):
        key = prefix(user, body.conversation_id) + str(body.request_id)
        request_hash = hashlib.sha256(body.model_dump_json().encode()).hexdigest()

        def existing(s):
            row = s.get(Resource, key)
            if row:
                value = verified_receipt(row.payload)
                if value["request_hash"] != request_hash:
                    raise HTTPException(
                        409, "Request identifier already used with different parameters"
                    )
                return value

        with db() as s:
            saved = existing(s)
            if saved:
                return saved
        current = market.state()
        if current["mode"] != "demo" and user.role != "admin":
            raise HTTPException(
                403, "Internal source research is restricted to the owner"
            )
        version = current["version"]
        if body.dataset_version != version:
            raise HTTPException(
                409, "Source version changed. Reload parameters before asking again."
            )
        cutoff = body.as_of.isoformat() if body.as_of else current_cutoff()
        if cutoff < "2013-01-01" or cutoff > current_cutoff():
            raise HTTPException(422, "Cutoff outside available history")
        result = explain(body, version, cutoff)
        result.update(
            id=key,
            conversation_id=str(body.conversation_id),
            request_id=str(body.request_id),
            request_hash=request_hash,
        )
        with db() as s:
            # Both SQLite writes and PostgreSQL row updates serialize each conversation.
            counter = (
                "chat-count:"
                + hashlib.sha256(
                    prefix(user, body.conversation_id).encode()
                ).hexdigest()
            )
            day = datetime.now(timezone.utc).date().isoformat()
            insert_once(
                s,
                Usage,
                {
                    "id": counter,
                    "user_id": user.id,
                    "day": day,
                    "feature": "stock_chat_conversation",
                    "count": 0,
                },
            )
            s.execute(
                update(Usage).where(Usage.id == counter).values(count=Usage.count)
            )
            saved = existing(s)
            if saved:
                return saved
            previous = s.scalar(
                select(Resource)
                .where(
                    Resource.user_id == user.id,
                    Resource.kind == "stock_chat",
                    Resource.id.like(prefix(user, body.conversation_id) + "%"),
                )
                .limit(1)
            )
            if previous and json.loads(previous.payload)["symbol"] != body.symbol:
                raise HTTPException(409, "Start a new conversation for another company")
            for id, feature, limit in [
                (counter, "stock_chat_conversation", 20),
                (f"chat-day:{user.id}:{day}", "stock_chat", 100),
            ]:
                insert_once(
                    s,
                    Usage,
                    {
                        "id": id,
                        "user_id": user.id,
                        "day": day,
                        "feature": feature,
                        "count": 0,
                    },
                )
                if (
                    s.execute(
                        update(Usage)
                        .where(Usage.id == id, Usage.count < limit)
                        .values(count=Usage.count + 1)
                    ).rowcount
                    != 1
                ):
                    raise HTTPException(
                        429,
                        "Research chat limit reached: 20 turns per conversation and 100 per day",
                    )
            s.add(
                Resource(
                    id=key,
                    user_id=user.id,
                    kind="stock_chat",
                    payload=json.dumps(result, allow_nan=False),
                )
            )
            audit(
                s,
                user.id,
                "stock_chat.explained",
                {
                    "symbol": body.symbol,
                    "receipt_hash": result["evidence_hash"],
                    "dataset_version": version,
                },
            )
        return result

    @r.get("/conversations/{conversation_id}/evidence/{request_id}")
    def download_evidence(
        conversation_id: UUID, request_id: UUID, user=Depends(current_user)
    ):
        with db() as s:
            row = s.get(Resource, prefix(user, conversation_id) + str(request_id))
            if row is None or row.user_id != user.id or row.kind != "stock_chat":
                raise HTTPException(404, "Saved evidence not found")
            verified_receipt(row.payload)
            return Response(
                content=row.payload,
                media_type="application/json",
                headers={
                    "Content-Disposition": f'attachment; filename="equityai-research-{request_id}.json"',
                },
            )

    return r
