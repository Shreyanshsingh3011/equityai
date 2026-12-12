"""Free research brief, explicit sensitivities, private briefing and pilot feedback."""

import json, os, re, smtplib, ssl
from datetime import date, datetime, timezone
from email.message import EmailMessage
from uuid import uuid4, UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, cast, case, func, select, type_coerce, update
from . import market
from .data import CATALOG, current_cutoff
from .scoring import universe
from .stock_chat import ChatRequest, Criterion, explain, verified_receipt, DISCLAIMER
from .research_library import compare_receipts
from .portfolio_review import today_india
from .store import (
    Resource,
    User,
    Usage,
    AuthState,
    Audit,
    ProviderCredential,
    Job,
    db,
    now,
    audit,
    insert_once,
    uid,
)
from .security import delivery_status, public_url


class MarginScenario(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    dataset_version: str = Field(min_length=1, max_length=200)
    margin_change_pp: float = Field(ge=-100, le=100)


class ThesisRule(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )
    symbol: str = Field(min_length=1, max_length=32)
    criterion: Criterion
    label: str = Field(min_length=2, max_length=100)


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    task: str = Field(
        pattern=r"^(find_evidence|understand_counter_case|save_thesis|general)$"
    )
    completed: bool
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1500)


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    daily_email_enabled: bool


def source_guard(request, current_user):
    current = market.state()
    if current["mode"] != "demo" and current_user(request).role != "admin":
        raise HTTPException(403, "Internal source research is restricted to the owner")
    return current


def dataset(symbol, version, *, cutoff=None):
    value = next(
        (d for d in market.datasets(version) if d.instrument["symbol"] == symbol), None
    )
    if value is None:
        raise HTTPException(404, "Company not found in this source")
    return value.as_of(cutoff if cutoff is not None else current_cutoff())


def read_brief(symbol, current):
    cutoff = current_cutoff()
    receipt = explain(
        ChatRequest(
            conversation_id=uuid4(),
            symbol=symbol,
            question="Why a buy case?",
            dataset_version=current["version"],
            as_of=date.fromisoformat(cutoff),
        ),
        current["version"],
        cutoff,
    )
    stock = universe(cutoff, current["version"])[symbol]
    if market.state()["version"] != current["version"]:
        raise HTTPException(409, "The source changed. Refresh the stock brief.")
    facts = [
        row
        for row in receipt["evidence"]
        if row["id"] in {"01-01", "02-01", "03-01", "04-01", "09-03", "09-08"}
    ]
    return {
        "symbol": symbol,
        "name": stock["name"],
        "sector": stock["sector"],
        "business_description": f"Source classification: {stock['sector']}. A verified business description is not available in this dataset.",
        "price": stock["price"],
        "view": receipt["view"],
        "score": receipt["score"]["score"],
        "coverage": receipt["score"]["coverage"],
        "strengths": [
            f
            for f in receipt["factors"]
            if f["stance"] == "support" and f["weight"] > 0
        ],
        "concerns": [
            f
            for f in receipt["factors"]
            if f["stance"] == "caution" and f["weight"] > 0
        ],
        "facts": facts,
        "criteria": receipt["parameters"]["criteria"],
        "valuation_notice": "A reported multiple is an observation, not fair value or a target price.",
        "dataset_version": receipt["dataset_version"],
        "as_of": receipt["as_of"],
        "data_status": receipt["data_status"],
        "illustrative": receipt["illustrative"],
        "evidence_hash": receipt["evidence_hash"],
        "limitations": receipt["limitations"],
        "disclaimer": DISCLAIMER,
    }


def quarter_comparison(symbol, version, *, cutoff=None):
    value = dataset(symbol, version, cutoff=cutoff)
    rows = sorted(value.financials, key=lambda r: r["period_end"])
    if (
        len(rows) < 2
        or not all(
            row.get("period_type") == "quarterly" or row.get("frequency") == "quarterly"
            for row in rows[-2:]
        )
        or not 60
        <= (
            date.fromisoformat(rows[-1]["period_end"])
            - date.fromisoformat(rows[-2]["period_end"])
        ).days
        <= 120
    ):
        return {
            "status": "insufficient_evidence",
            "reason": "Available statements are not comparable quarterly observations explicitly identified by the source. No quarter is interpolated or invented.",
            "periods_available": [row["period_end"] for row in rows[-4:]],
            "items": [],
        }
    a, b = rows[-2:]
    return {
        "status": "available",
        "before_period": a["period_end"],
        "after_period": b["period_end"],
        "items": [
            {
                "field": key,
                "before": a.get(key),
                "after": b.get(key),
                "delta": (
                    b[key] - a[key]
                    if a.get(key) is not None and b.get(key) is not None
                    else None
                ),
                "unit": "INR millions",
            }
            for key in ["revenue", "net_income", "cfo"]
        ],
    }


def briefing(user):
    today = today_india()
    with db() as s:
        rows = s.scalars(
            select(Resource)
            .where(
                Resource.user_id == user.id,
                Resource.kind.in_(
                    [
                        "research_note",
                        "alert",
                        "research_document",
                        "pdf_document",
                        "thesis_rule",
                    ]
                ),
            )
            .order_by(Resource.created_at.desc())
            .limit(500)
        ).all()
        p = (
            type_coerce(Resource.payload, JSON)
            if s.bind.dialect.name == "sqlite"
            else cast(Resource.payload, JSON)
        )
        grouped = (
            select(
                Resource.id.label("id"),
                func.row_number()
                .over(
                    partition_by=(
                        p["symbol"].as_string(),
                        p["parameters"]["horizon"].as_string(),
                    ),
                    order_by=(Resource.created_at.desc(), Resource.id.desc()),
                )
                .label("position"),
            )
            .where(Resource.user_id == user.id, Resource.kind == "stock_chat")
            .subquery()
        )
        receipts = s.scalars(
            select(Resource)
            .join(grouped, Resource.id == grouped.c.id)
            .where(grouped.c.position <= 2)
            .limit(96)
        ).all()
        pref = s.get(Resource, "briefing-preference:" + user.id)
        state = s.get(AuthState, user.id)
        email_eligible = (
            not user.demo
            and bool(state and state.email_verified)
            and delivery_status() == "smtp"
        )
    due = []
    references = []
    triggered = []
    rules = []
    current = market.state()
    observations = None
    for row in rows:
        value = json.loads(row.payload)
        if (
            row.kind == "research_note"
            and value["status"] != "archived"
            and value.get("review_on")
            and value["review_on"] <= today
        ):
            due.append(
                {
                    "id": row.id,
                    "symbol": value["symbol"],
                    "title": value["title"],
                    "review_on": value["review_on"],
                }
            )
        elif row.kind == "alert" and value.get("triggered"):
            triggered.append(
                {
                    "id": row.id,
                    "symbol": value["symbol"],
                    "kind": value.get("kind", "price"),
                    "triggered_at": value.get("triggered_at"),
                }
            )
        elif row.kind in ["research_document", "pdf_document"] and len(references) < 8:
            references.append(
                {
                    "id": row.id,
                    "symbol": value["symbol"],
                    "title": value["title"],
                    "published_on": value["published_on"],
                    "kind": row.kind,
                    "verification_status": value.get(
                        "verification_status", "investor_added_unverified"
                    ),
                }
            )
        elif row.kind == "thesis_rule":
            available = current["mode"] == "demo" or user.role == "admin"
            if available and observations is None:
                observations = universe(current_cutoff(), current["version"])
            metric = (
                (observations or {})
                .get(value["symbol"], {})
                .get("metrics", {})
                .get(value["criterion"]["metric_id"])
            )
            actual = (
                metric.get("value")
                if metric and metric["validity_status"] == "valid"
                else None
            )
            passed = (
                None
                if actual is None
                else (
                    actual >= value["criterion"]["threshold"]
                    if value["criterion"]["operator"] == "gte"
                    else actual <= value["criterion"]["threshold"]
                )
            )
            rules.append(
                {
                    "id": row.id,
                    **value,
                    "value": actual,
                    "unit": metric.get("unit") if metric else None,
                    "metric_name": (
                        metric.get("name")
                        if metric
                        else value["criterion"]["metric_id"]
                    ),
                    "source_refs": metric.get("source_refs", []) if metric else [],
                    "period_end": metric.get("period_end") if metric else None,
                    "status": (
                        "unavailable"
                        if passed is None
                        else (
                            "within_condition"
                            if passed
                            else "review_condition_breached"
                        )
                    ),
                    "as_of": current_cutoff(),
                    "dataset_version": current["version"],
                }
            )
    groups = {}
    for row in receipts:
        try:
            value = verified_receipt(row.payload)
            groups.setdefault(
                (value["symbol"], value["parameters"]["horizon"]), []
            ).append(value)
        except HTTPException:
            continue
    changes = []
    for values in groups.values():
        if len(values) != 2:
            continue
        values.sort(key=lambda r: (r["generated_at"], r["id"]))
        try:
            result = compare_receipts(*values)
            if result["changed_observations"] or result["parameter_changes"]:
                changes.append(
                    {
                        "symbol": values[-1]["symbol"],
                        "before_id": values[0]["id"],
                        "after_id": values[1]["id"],
                        "changed_observations": result["changed_observations"],
                        "parameter_changes": len(result["parameter_changes"]),
                        "as_of": values[-1]["as_of"],
                    }
                )
        except HTTPException:
            continue
    from .commitments import records as commitment_records
    from .issuer_filings import followed_theses
    from .research_boards import due_reviews as board_due_reviews

    with db() as s:
        commitment_reviews = [
            {
                "id": v["id"],
                "symbol": v["symbol"],
                "label": v["label"],
                "due_on": v["due_on"],
                "current_decision": v["current_decision"],
            }
            for v in commitment_records(s, user)
            if v["needs_review"]
        ][:30]
        board_reviews = board_due_reviews(s, user)
        filing_theses = followed_theses(s, user)
    return {
        "today": today,
        "commitment_reviews": commitment_reviews,
        "board_reviews": board_reviews,
        "filing_theses": filing_theses,
        "timezone": "Asia/Kolkata",
        "due_notes": sorted(due, key=lambda n: n["review_on"]),
        "references": references,
        "triggered_alerts": triggered[:20],
        "thesis_checks": rules,
        "research_changes": changes,
        "email_enabled": bool(pref and json.loads(pref.payload)["daily_email_enabled"]),
        "email_eligible": email_eligible,
        "email_channel": delivery_status(),
        "generated_at": now(),
        "notice": "Briefing uses saved research and current user-defined conditions when opened. It is not a licensed news feed. No missing history is created.",
        "disclaimer": DISCLAIMER,
    }


def daily_emails():
    if delivery_status() != "smtp":
        return {"status": "unconfigured", "sent": 0}
    today = today_india()
    sent = 0
    with db() as s:
        p = (
            type_coerce(Resource.payload, JSON)
            if s.bind.dialect.name == "sqlite"
            else cast(Resource.payload, JSON)
        )
        users = s.scalars(
            select(User)
            .join(Resource, Resource.user_id == User.id)
            .join(AuthState, AuthState.user_id == User.id)
            .where(
                Resource.kind == "briefing_preference",
                p["daily_email_enabled"].as_boolean() == True,
                User.demo == 0,
                AuthState.email_verified == 1,
            )
            .order_by(User.id)
            .limit(20)
        ).all()
    for user in users:
        if sent >= 2:
            break
        id = "daily-brief:" + user.id + ":" + today
        with db() as s:
            if not insert_once(
                s,
                Job,
                {
                    "id": id,
                    "kind": "daily_brief",
                    "payload": json.dumps({"user_id": user.id, "date": today}),
                    "status": "running",
                    "attempts": 1,
                    "error": "",
                    "created_at": now(),
                },
            ):
                continue
        try:
            value = briefing(user)
            message = EmailMessage()
            message["To"] = user.email
            message["From"] = os.getenv("MAIL_FROM", "EquityAI <development@localhost>")
            message["Subject"] = "EquityAI: your research review for " + today
            message.set_content(
                f"Research notes due: {len(value['due_notes'])}\nSaved research changes: {len(value['research_changes'])}\nThesis conditions to review: {sum(r['status']=='review_condition_breached' for r in value['thesis_checks'])}\n\nOpen your private briefing: {public_url()}/briefing\nDisable daily email from the same page.\n\n{DISCLAIMER}"
            )
            with smtplib.SMTP(
                os.environ["SMTP_HOST"], int(os.getenv("SMTP_PORT", "587")), timeout=10
            ) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if os.getenv("SMTP_USER"):
                    smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
                smtp.send_message(message)
            with db() as s:
                job = s.get(Job, id)
                job.status = "complete"
                audit(s, user.id, "briefing.email_sent", {"date": today})
            sent += 1
        except Exception:
            with db() as s:
                job = s.get(Job, id)
                job.status = "failed"
                job.error = "Delivery outcome requires operator review; no automatic retry to avoid duplicate mail."
    return {"status": "configured", "sent": sent, "maximum_per_run": 2}


def router(current_user, admin, lock_account):
    r = APIRouter(prefix="/api/v1", tags=["Free research pilot"])

    @r.get("/instruments/{symbol}/brief")
    def brief(symbol: str, request: Request):
        return read_brief(symbol, source_guard(request, current_user))

    @r.get("/instruments/{symbol}/quarter-comparison")
    def quarter(symbol: str, request: Request):
        current = source_guard(request, current_user)
        return {
            **quarter_comparison(symbol, current["version"]),
            "dataset_version": current["version"],
            "data_status": current["status"],
            "disclaimer": DISCLAIMER,
        }

    @r.post("/instruments/{symbol}/margin-scenario")
    def scenario(symbol: str, body: MarginScenario, request: Request):
        current = source_guard(request, current_user)
        if body.dataset_version != current["version"]:
            raise HTTPException(
                409, "The source changed. Refresh the brief before calculating."
            )
        rows = dataset(symbol, current["version"]).financials
        if (
            not rows
            or not rows[-1].get("revenue")
            or rows[-1].get("net_income") is None
        ):
            raise HTTPException(422, "Reported revenue and net income are required")
        latest = rows[-1]
        revenue = latest["revenue"]
        margin = latest["net_income"] / revenue * 100
        projected = (
            latest["net_income"]
            if body.margin_change_pp == 0
            else revenue * (margin + body.margin_change_pp) / 100
        )
        if market.state()["version"] != current["version"]:
            raise HTTPException(
                409,
                "The source changed. Refresh the brief before previewing a scenario.",
            )
        return {
            "symbol": symbol,
            "revenue": revenue,
            "reported_net_income": latest["net_income"],
            "reported_margin_pct": margin,
            "margin_change_pp": body.margin_change_pp,
            "hypothetical_margin_pct": margin + body.margin_change_pp,
            "hypothetical_net_income": projected,
            "change": projected - latest["net_income"],
            "unit": "INR millions",
            "period_end": latest["period_end"],
            "dataset_version": current["version"],
            "data_status": current["status"],
            "source_refs": universe(current_cutoff(), current["version"])[symbol][
                "metrics"
            ]["01-15"]["source_refs"],
            "formula": "fixed reported revenue × (reported net margin + user change in percentage points) ÷ 100",
            "notice": "Hypothetical sensitivity, not a forecast or target price. Revenue is held fixed; tax, costs, share count and balance-sheet effects are not modelled. Scores and holdings do not change.",
            "disclaimer": DISCLAIMER,
        }

    @r.get("/briefing")
    def personal_brief(user=Depends(current_user)):
        return briefing(user)

    @r.put("/briefing/preferences")
    def preferences(body: Preference, user=Depends(current_user)):
        if body.daily_email_enabled and not briefing(user)["email_eligible"]:
            raise HTTPException(
                422,
                "Daily email requires a configured SMTP channel and a verified non-demo email address",
            )
        with db() as s:
            lock_account(s, user)
            if body.daily_email_enabled:
                insert_once(
                    s,
                    Usage,
                    {
                        "id": "briefing-email-lock",
                        "user_id": "email-system",
                        "day": "0000-00-00",
                        "feature": "email_pilot",
                        "count": 0,
                    },
                )
                s.execute(
                    update(Usage)
                    .where(Usage.id == "briefing-email-lock")
                    .values(count=Usage.count)
                )
                p = payload_type(s)
                subscribed = s.scalar(
                    select(func.count())
                    .select_from(Resource)
                    .where(
                        Resource.kind == "briefing_preference",
                        Resource.user_id != user.id,
                        p["daily_email_enabled"].as_boolean() == True,
                    )
                )
                if subscribed >= 2:
                    raise HTTPException(
                        429,
                        "The free daily-email pilot supports two verified subscribers. The in-app briefing remains available.",
                    )
            id = "briefing-preference:" + user.id
            row = s.get(Resource, id)
            value = {**body.model_dump(), "updated_at": now()}
            if row:
                row.payload = json.dumps(value)
            else:
                s.add(
                    Resource(
                        id=id,
                        user_id=user.id,
                        kind="briefing_preference",
                        payload=json.dumps(value),
                    )
                )
            audit(s, user.id, "briefing.preference_updated", body.model_dump())
        return value

    @r.post("/briefing/thesis-rules", status_code=201)
    def create_rule(body: ThesisRule, user=Depends(current_user)):
        if body.symbol not in {row[0] for row in CATALOG}:
            raise HTTPException(404, "Company not found")
        with db() as s:
            lock_account(s, user)
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.user_id == user.id, Resource.kind == "thesis_rule")
            )
            if count >= 10:
                raise HTTPException(429, "Use at most ten thesis conditions")
            row = Resource(
                id=str(uuid4()),
                user_id=user.id,
                kind="thesis_rule",
                payload=json.dumps({**body.model_dump(), "created_at": now()}),
            )
            s.add(row)
            return {"id": row.id, **json.loads(row.payload)}

    @r.delete("/briefing/thesis-rules/{id}")
    def remove_rule(id: UUID, user=Depends(current_user)):
        from .research_library import owned

        with db() as s:
            s.delete(owned(s, user, id, "thesis_rule"))
        return {"ok": True}

    @r.post("/pilot-feedback", status_code=201)
    def feedback(body: Feedback, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.user_id == user.id, Resource.kind == "pilot_feedback")
            )
            if count >= 20:
                raise HTTPException(429, "Feedback limit reached")
            row = Resource(
                id=str(uuid4()),
                user_id=user.id,
                kind="pilot_feedback",
                payload=json.dumps({**body.model_dump(), "created_at": now()}),
            )
            s.add(row)
        return {
            "id": row.id,
            "message": "Feedback saved privately. Thank you for testing the research workflow.",
        }

    @r.get("/admin/pilot-operations")
    def operations(user=Depends(admin)):
        from .release_validation import summary

        with db() as s:
            validation = summary(s)
            connected = s.get(ProviderCredential, "upstox") is not None
            latest = s.scalar(
                select(Audit.created_at)
                .where(Audit.action == "scheduler.completed")
                .order_by(Audit.created_at.desc())
                .limit(1)
            )
            feedback_count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.kind == "pilot_feedback")
            )
            p = payload_type(s)
            task_outcomes = (
                s.execute(
                    select(
                        p["task"].as_string().label("task"),
                        func.count().label("responses"),
                        func.sum(
                            case((p["completed"].as_boolean() == True, 1), else_=0)
                        ).label("completed_without_assistance"),
                        func.avg(p["rating"].as_float()).label("average_ease_rating"),
                    )
                    .where(Resource.kind == "pilot_feedback")
                    .group_by(p["task"].as_string())
                )
                .mappings()
                .all()
            )
            raw_size = s.scalar(
                select(
                    func.coalesce(
                        func.sum(payload_type(s)["byte_size"].as_integer()), 0
                    )
                ).where(Resource.kind == "pdf_document")
            )
        return {
            "database": "reachable",
            "market": market.state(),
            "upstox_connected": connected,
            "upstox_use": "private internal analysis only; redistribution is disabled",
            "email_channel": delivery_status(),
            "independently_compared_indicators": validation["compared_indicators"],
            "required_indicators": validation["required_indicators"],
            "last_scheduler_completion": latest,
            "feedback_count": feedback_count,
            "feedback_by_task": [dict(row) for row in task_outcomes],
            "pdf_raw_bytes": raw_size,
            "paid_model_required": False,
            "free_storage_cap_bytes": 48 * 1024 * 1024,
            "backup_restore_status": "Run the encrypted logical backup drill; a successful drill must be recorded separately.",
            "commercial_ready": False,
        }

    return r


def payload_type(session):
    return (
        type_coerce(Resource.payload, JSON)
        if session.bind.dialect.name == "sqlite"
        else cast(Resource.payload, JSON)
    )
