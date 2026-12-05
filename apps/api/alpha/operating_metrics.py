"""Private sector KPIs: exact citations, explicit definitions and bounded comparisons."""

from datetime import date, timedelta
from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, func, select

from . import financial_evidence as evidence
from .commitments import cite
from .data import CATALOG
from .portfolio_review import today_india
from .research_library import digest, owned
from .store import Resource, audit, db, now
from .stock_chat import DISCLAIMER

KIND = "operating_observation"
LIMIT = 400
NOTICE = "Private source-backed operating research, personally reviewed by this account. Publisher, definitions and values are not independently authenticated. No peer ranking, market-data publication or investment recommendation is generated."
DEFINITIONS = {
    "cc_growth_yoy": {
        "label": "Constant-currency revenue growth · YoY",
        "sector": "Information Technology",
        "unit": "%",
        "measurement": "Publisher's year-on-year constant-currency growth for the reporting period",
        "bases": {"publisher_cc_yoy": "Publisher constant-currency YoY method"},
        "low": -100,
        "high": 1000,
    },
    "operating_margin": {
        "label": "Operating margin",
        "sector": "Information Technology",
        "unit": "%",
        "measurement": "Operating profit margin for the reporting period; preserve accounting standard and exclusions",
        "bases": {
            "reported": "Reported, without an adjustment override",
            "adjusted": "Adjusted / excludes specified items",
        },
        "low": -100,
        "high": 100,
    },
    "attrition_ltm": {
        "label": "Voluntary attrition · LTM",
        "sector": "Information Technology",
        "unit": "%",
        "measurement": "Trailing twelve-month voluntary attrition measured at the reporting period end; not the quarter's attrition",
        "bases": {
            "it_services": "IT services workforce",
            "group": "Whole reported group workforce",
        },
        "low": 0,
        "high": 100,
    },
    "headcount": {
        "label": "Closing employee headcount",
        "sector": "Information Technology",
        "unit": "people",
        "measurement": "Employee count at reporting period end; not a period sum",
        "bases": {"employees": "Employees; preserve subsidiary/contractor exclusions"},
        "low": 0,
        "high": 100000000,
    },
    "nim": {
        "label": "Net interest margin",
        "sector": "Banking",
        "unit": "%",
        "measurement": "Publisher's NIM for the period; preserve annualisation and denominator",
        "bases": {
            "average_total_assets": "Average total assets",
            "average_earning_assets": "Average interest-earning assets",
        },
        "low": -100,
        "high": 100,
    },
    "gross_npa": {
        "label": "Gross NPA ratio",
        "sector": "Banking",
        "unit": "%",
        "measurement": "Gross non-performing assets relative to the selected closing denominator; preserve exclusions",
        "bases": {
            "gross_advances": "Closing gross advances",
            "customer_assets": "Closing customer assets",
        },
        "low": 0,
        "high": 100,
    },
    "net_npa": {
        "label": "Net NPA ratio",
        "sector": "Banking",
        "unit": "%",
        "measurement": "Publisher's closing net NPA ratio; preserve net-advances and provision definitions",
        "bases": {"net_advances": "Closing net advances"},
        "low": 0,
        "high": 100,
    },
    "casa": {
        "label": "CASA ratio",
        "sector": "Banking",
        "unit": "%",
        "measurement": "Current and savings account deposits divided by deposits on the selected measurement basis",
        "bases": {
            "closing_deposits": "Closing deposits",
            "average_deposits": "Average deposits",
        },
        "low": 0,
        "high": 100,
    },
}


def company(symbol):
    found = next((r for r in CATALOG if r[0] == symbol), None)
    if found is None:
        raise HTTPException(404, "Unknown company")
    if found[2] not in {"Information Technology", "Banking"}:
        raise HTTPException(
            422, "Operating dashboards currently cover IT services and banks"
        )
    return found


class Candidate(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )
    request_id: UUID = Field(default_factory=uuid4)
    symbol: str = Field(pattern=r"^[A-Z0-9&.\-]{1,32}$")
    metric: Literal[
        "cc_growth_yoy",
        "operating_margin",
        "attrition_ltm",
        "headcount",
        "nim",
        "gross_npa",
        "net_npa",
        "casa",
    ]
    value: Decimal = Field(max_digits=18, decimal_places=6)
    basis: str = Field(min_length=2, max_length=40)
    definition_note: str = Field(min_length=20, max_length=600)
    scope: Literal["consolidated", "standalone"]
    frequency: Literal["quarterly", "annual"]
    period_start: date
    period_end: date
    document_id: UUID
    document_kind: Literal["research_document", "pdf_document"]
    page: int = Field(ge=1, le=10000)
    excerpt: str = Field(min_length=2, max_length=2000)
    supersedes_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def valid(self):
        definition = DEFINITIONS[self.metric]
        if self.basis not in definition["bases"]:
            raise ValueError("Choose a basis defined for this metric")
        if not Decimal(definition["low"]) <= self.value <= Decimal(definition["high"]):
            raise ValueError("Value is outside this metric's supported range")
        if self.metric == "headcount" and self.value != self.value.to_integral_value():
            raise ValueError("Headcount must be a whole number of people")
        days = (self.period_end - self.period_start).days + 1
        low, high = (70, 105) if self.frequency == "quarterly" else (350, 380)
        if not low <= days <= high or self.period_end.isoformat() > today_india():
            raise ValueError("Use an ended quarterly or annual reporting period")
        return self


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    symbol: str = Field(min_length=1, max_length=32)
    scope: Literal["consolidated", "standalone"] = "consolidated"
    frequency: Literal["quarterly", "annual"] = "quarterly"
    source_family: Literal["account_supplied", "illustrative"] = "account_supplied"


class Export(Selection):
    expected_version: str = Field(pattern=r"^[a-f0-9]{64}$")


def identity(v):
    return tuple(
        v[k]
        for k in (
            "symbol",
            "metric",
            "basis",
            "scope",
            "frequency",
            "period_end",
            "source_family",
        )
    )


def source_for(s, user, body):
    definition = DEFINITIONS[body.metric]
    if company(body.symbol)[2] != definition["sector"]:
        raise HTTPException(422, "This metric is not defined for the selected sector")
    source = cite(s, user, body, body.symbol)
    if body.period_end.isoformat() > source["published_on"]:
        raise HTTPException(
            422, "The source must be published on or after the reporting period"
        )
    return source


def inventory(s, user, symbol):
    rows = s.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == KIND)
        .order_by(Resource.created_at, Resource.id)
        .limit(LIMIT + 1)
    ).all()
    if len(rows) > LIMIT:
        raise HTTPException(409, "Operating evidence inventory exceeds its allowance")
    values = [evidence.checked(r) for r in rows]
    values = [v for v in values if v["symbol"] == symbol]
    ids = {v["document_id"] for v in values}
    sources = (
        {
            r.id: r
            for r in s.scalars(
                select(Resource).where(
                    Resource.user_id == user.id,
                    Resource.id.in_(ids),
                    Resource.kind.in_(["research_document", "pdf_document"]),
                )
            )
        }
        if ids
        else {}
    )
    return [{**v, "source": evidence.provenance(v, sources)} for v in values]


def workspace(items, selection):
    row = company(selection.symbol)
    selected = [
        v
        for v in items
        if all(
            v[k] == getattr(selection, k)
            for k in ("scope", "frequency", "source_family")
        )
    ]
    eligible = [
        v for v in selected if v["status"] == "reviewed" and v["source"]["available"]
    ]
    cards = []
    for metric, definition in DEFINITIONS.items():
        if definition["sector"] != row[2]:
            continue
        metric_values = [v for v in eligible if v["metric"] == metric]
        bases = [
            b
            for b in definition["bases"]
            if any(v["basis"] == b for v in metric_values)
        ] or [next(iter(definition["bases"]))]
        for basis in bases:
            series = sorted(
                [v for v in metric_values if v["basis"] == basis],
                key=lambda v: (v["period_end"], v["period_start"]),
                reverse=True,
            )
            current = series[0] if series else None
            prior = None
            reason = "No reviewed observation matches these filters."
            if current:
                expected = (
                    date.fromisoformat(current["period_start"]) - timedelta(days=1)
                ).isoformat()
                adjacent = next(
                    (v for v in series[1:] if v["period_end"] == expected), None
                )
                if (
                    adjacent
                    and adjacent["definition_note"] == current["definition_note"]
                ):
                    prior = adjacent
                    reason = None
                else:
                    reason = "The adjacent reporting period is missing or its reviewed definition differs. No gap is bridged."
            delta = (
                str(Decimal(current["value"]) - Decimal(prior["value"]))
                if prior
                else None
            )
            cards.append(
                {
                    "metric": metric,
                    "label": definition["label"],
                    "unit": definition["unit"],
                    "measurement": definition["measurement"],
                    "basis": basis,
                    "basis_label": definition["bases"][basis],
                    "current": current,
                    "previous": prior,
                    "delta": delta,
                    "delta_unit": (
                        "people" if metric == "headcount" else "percentage points"
                    ),
                    "comparison_reason": reason,
                }
            )
    result = {
        "symbol": row[0],
        "name": row[1],
        "sector": row[2],
        "scope": selection.scope,
        "frequency": selection.frequency,
        "source_family": selection.source_family,
        "rows": cards,
        "items": selected,
        "version": digest(
            [(v["id"], v["content_hash"], v["source"]["available"]) for v in selected]
        ),
        "notice": NOTICE,
        "comparison_notice": "Changes are arithmetic differences in percentage points or people, not relative growth. Only adjacent reporting periods with identical measurement basis and recorded definition are compared. Matching definitions reflect your review, not independent verification. No peer comparisons or averages are calculated.",
        "disclaimer": DISCLAIMER,
    }
    return result


def delete_source_dependents(s, user, document_id):
    s.execute(
        delete(Resource).where(
            Resource.user_id == user.id,
            Resource.kind == KIND,
            Resource.id.like(str(document_id) + ":op:%"),
        )
    )


def router(current_user, lock_account):
    r = APIRouter(
        prefix="/api/v1/operating-metrics", tags=["Private sector operating research"]
    )

    @r.get("/catalog")
    def catalog(user=Depends(current_user)):
        return {
            "metrics": [{"id": k, **v} for k, v in DEFINITIONS.items()],
            "companies": [
                {"symbol": r[0], "name": r[1], "sector": r[2]}
                for r in CATALOG
                if r[2] in {"Information Technology", "Banking"}
            ],
            "limit": LIMIT,
            "notice": NOTICE,
        }

    @r.get("/workspace")
    def dashboard(
        symbol: str = Query(min_length=1, max_length=32),
        scope: Literal["consolidated", "standalone"] = "consolidated",
        frequency: Literal["quarterly", "annual"] = "quarterly",
        source_family: Literal["account_supplied", "illustrative"] = "account_supplied",
        user=Depends(current_user),
    ):
        selection = Selection(
            symbol=symbol, scope=scope, frequency=frequency, source_family=source_family
        )
        company(symbol)
        with db() as s:
            return workspace(inventory(s, user, symbol), selection)

    @r.post("/observations", status_code=201)
    def create(body: Candidate, user=Depends(current_user)):
        id = str(body.document_id) + ":op:" + body.request_id.hex
        payload = body.model_dump(mode="json")
        request_hash = digest(payload)
        with db() as s:
            lock_account(s, user)
            if s.get(Resource, id):
                existing = evidence.checked(owned(s, user, id, KIND))
                if existing["request_hash"] != request_hash:
                    raise HTTPException(
                        409,
                        "This request ID already names a different operating observation",
                    )
                return existing
            if (
                s.scalar(
                    select(func.count())
                    .select_from(Resource)
                    .where(Resource.user_id == user.id, Resource.kind == KIND)
                )
                >= LIMIT
            ):
                raise HTTPException(
                    429, "Private limit: 400 operating observations including history"
                )
            source = source_for(s, user, body)
            host = urlsplit(source.get("source_url", "")).hostname or ""
            family = (
                "illustrative"
                if host in {"example.com", "example.org", "example.net"}
                or host.endswith((".example", ".invalid"))
                else "account_supplied"
            )
            payload.update(
                value=str(body.value),
                source_family=family,
                source_hash=evidence.source_hash(source),
                status="candidate",
                created_at=now(),
                review_history=[],
                request_hash=request_hash,
                independently_validated=False,
                shared_market_calculations=False,
            )
            if body.supersedes_id:
                previous = evidence.checked(owned(s, user, body.supersedes_id, KIND))
                if previous["status"] != "reviewed" or identity(previous) != identity(
                    payload
                ):
                    raise HTTPException(
                        422,
                        "A correction must match the reviewed company, metric, period end, basis, scope, frequency and collection",
                    )
                payload["predecessor_hash"] = previous["content_hash"]
            row = Resource(id=id, user_id=user.id, kind=KIND)
            evidence.store_value(row, payload)
            s.add(row)
            audit(s, user.id, "operating.candidate_created", {"id": id})
            return evidence.checked(row)

    @r.post("/observations/{id}/review")
    def review(id: str, body: evidence.Review, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, id, KIND)
            value = evidence.checked(row)
            if value["content_hash"] != body.expected_hash or body.decision not in {
                "candidate": {"reviewed", "rejected"},
                "reviewed": {"withdrawn"},
            }.get(value["status"], set()):
                raise HTTPException(
                    409, "Observation changed or this transition is unavailable"
                )
            if body.decision == "reviewed":
                source_for(
                    s,
                    user,
                    Candidate.model_validate(
                        {k: value.get(k) for k in Candidate.model_fields}
                    ),
                )
                previous = None
                if value["supersedes_id"]:
                    previous = owned(s, user, value["supersedes_id"], KIND)
                    old = evidence.checked(previous)
                    if (
                        old["status"] != "reviewed"
                        or old["content_hash"] != value["predecessor_hash"]
                        or identity(old) != identity(value)
                    ):
                        raise HTTPException(
                            409, "The observation being corrected is no longer current"
                        )
                for other in inventory(s, user, value["symbol"]):
                    if (
                        other["status"] == "reviewed"
                        and other["source"]["available"]
                        and identity(other) == identity(value)
                        and other["id"] != value["supersedes_id"]
                    ):
                        raise HTTPException(
                            409,
                            "A reviewed observation exists; use an explicit correction",
                        )
                if previous:
                    old.update(status="superseded")
                    old["review_history"].append(
                        {"decision": "superseded", "at": now(), "replacement_id": id}
                    )
                    evidence.store_value(previous, old)
            value["status"] = body.decision
            value["review_history"].append(
                {
                    "decision": body.decision,
                    "at": now(),
                    "reviewer_id": user.id,
                    "method": "personal_source_review",
                    "note": body.note,
                }
            )
            evidence.store_value(row, value)
            audit(s, user.id, "operating." + body.decision, {"id": id})
            return evidence.checked(row)

    @r.delete("/observations/{id}")
    def remove(id: str, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            s.delete(owned(s, user, id, KIND))
            audit(s, user.id, "operating.deleted", {"id": id})
        return {"ok": True}

    @r.post("/export")
    def export(body: Export, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            value = workspace(inventory(s, user, body.symbol), body)
            if value["version"] != body.expected_version:
                raise HTTPException(
                    409, "Operating evidence changed. Refresh before exporting."
                )
        result = {
            "workspace": value,
            "exported_at": now(),
            "notice": "Private source excerpts and personal comparability attestations. Preserve source rights; downloads do not update after deletion.",
            "disclaimer": DISCLAIMER,
        }
        result["content_hash"] = digest(result)
        return result

    return r
