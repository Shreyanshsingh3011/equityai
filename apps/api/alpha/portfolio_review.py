"""Owner-scoped portfolio exposure, user limits and hypothetical sensitivities."""

from __future__ import annotations
import hashlib, json, math
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from . import market
from .data import CATALOG, current_cutoff
from .portfolio import ledger
from .scoring import universe
from .stock_chat import DISCLAIMER
from .store import Resource, db, audit, now

Percent = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
Shock = Annotated[float, Field(ge=-100, le=500, allow_inf_nan=False)]
SCENARIO_KIND = "portfolio_scenario"
SCENARIO_LIMIT = 20


class LimitsBody(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    revision: int = Field(ge=0)
    position_limit_pct: Percent | None = None
    sector_limit_pct: Percent | None = None
    top_three_limit_pct: Percent | None = None


class ScenarioMoves(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    market_shock_pct: Shock = 0
    sector_shocks: dict[str, Shock] = Field(default_factory=dict, max_length=20)

    @field_validator("sector_shocks")
    @classmethod
    def named_sectors(cls, value):
        if any(not name.strip() or len(name) > 100 for name in value):
            raise ValueError("Use valid sector names")
        return value


class StressBody(ScenarioMoves):
    portfolio_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class SavedScenarioBody(ScenarioMoves):
    request_id: UUID
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value):
        return value.strip() if isinstance(value, str) else value


def scenario_id(user, request_id):
    return f"portfolio-scenario:{user.id}:{request_id.hex}"


def saved_scenarios(session, user):
    return session.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == SCENARIO_KIND)
        .order_by(Resource.created_at.desc(), Resource.id.desc())
        .limit(SCENARIO_LIMIT + 1)
    ).all()


def scenario_item(row):
    return {**json.loads(row.payload), "created_at": row.created_at}


def today_india():
    return (
        datetime.fromisoformat(now())
        .astimezone(timezone(timedelta(hours=5, minutes=30)))
        .date()
        .isoformat()
    )


def limits_for(session, user):
    row = session.get(Resource, "portfolio-limits:" + user.id)
    if row is None:
        return {
            "revision": 0,
            "position_limit_pct": None,
            "sector_limit_pct": None,
            "top_three_limit_pct": None,
            "updated_at": None,
        }
    if row.user_id != user.id or row.kind != "portfolio_limits":
        raise HTTPException(409, "Portfolio settings are unavailable")
    return json.loads(row.payload)


def guard_source(user, current):
    if current["mode"] != "demo" and user.role != "admin":
        raise HTTPException(
            403, "Internal source portfolio observations are restricted to the owner"
        )


def review(session, user):
    current = market.state()
    guard_source(user, current)
    cutoff = current_cutoff()
    rows = session.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == "transaction")
        # Match the existing ledger reader; random resource IDs do not define trade order.
        .order_by(Resource.created_at)
        .limit(10001)
    ).all()
    if len(rows) > 10000:
        raise HTTPException(409, "Portfolio transaction limit exceeded")
    tx = [json.loads(row.payload) for row in rows]
    try:
        book = ledger(tx)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "Review the transaction ledger: " + str(exc)) from None
    marks = universe(cutoff, current["version"])
    positions = []
    for symbol, holding in book["holdings"].items():
        if holding["quantity"] <= 1e-8:
            continue
        if symbol not in marks or marks[symbol]["price"] is None:
            raise HTTPException(
                409,
                "A held company has no available valuation. Review its source before continuing.",
            )
        stock = marks[symbol]
        value = holding["quantity"] * stock["price"]
        positions.append(
            {
                "symbol": symbol,
                "name": stock["name"],
                "sector": stock["sector"],
                "quantity": holding["quantity"],
                "cost": holding["cost"],
                "price": stock["price"],
                "price_date": stock["as_of"],
                "value": value,
            }
        )
    nav = math.fsum(row["value"] for row in positions)
    sectors = {}
    for row in positions:
        row["weight_pct"] = row["value"] / nav * 100 if nav else 0
        sectors[row["sector"]] = sectors.get(row["sector"], 0) + row["value"]
    positions.sort(key=lambda row: (-row["value"], row["symbol"]))
    sector_rows = sorted(
        [
            {
                "sector": name,
                "value": value,
                "weight_pct": value / nav * 100 if nav else 0,
            }
            for name, value in sectors.items()
        ],
        key=lambda row: (-row["value"], row["sector"]),
    )
    hhi = math.fsum((row["weight_pct"] / 100) ** 2 for row in positions)
    limits = limits_for(session, user)
    top_three = math.fsum(row["weight_pct"] for row in positions[:3])
    breaches = []
    for key, values, label in [
        ("position_limit_pct", positions, "position"),
        ("sector_limit_pct", sector_rows, "sector"),
    ]:
        cap = limits[key]
        if cap is not None:
            for value in values:
                if value["weight_pct"] > cap + 1e-9:
                    breaches.append(
                        {
                            "kind": label,
                            "name": value.get("symbol", value.get("sector")),
                            "observed_pct": value["weight_pct"],
                            "limit_pct": cap,
                        }
                    )
    if (
        limits["top_three_limit_pct"] is not None
        and positions
        and top_three > limits["top_three_limit_pct"] + 1e-9
    ):
        breaches.append(
            {
                "kind": "top_three",
                "name": "Three largest positions",
                "observed_pct": top_three,
                "limit_pct": limits["top_three_limit_pct"],
            }
        )
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "owner": user.id,
                "transactions": [(row.id, row.payload) for row in rows],
                "dataset_version": current["version"],
                "cutoff": cutoff,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    if market.state()["version"] != current["version"]:
        raise HTTPException(409, "The source changed. Refresh the portfolio review.")
    return {
        "positions": positions,
        "sectors": sector_rows,
        "nav": nav,
        "holding_count": len(positions),
        "largest_position_pct": positions[0]["weight_pct"] if positions else None,
        "top_three_pct": top_three if positions else None,
        "effective_positions": 1 / hhi if hhi else None,
        "concentration_hhi": hhi if positions else None,
        "limits": limits,
        "breaches": breaches,
        "portfolio_fingerprint": fingerprint,
        "dataset_version": current["version"],
        "data_status": current["status"],
        "as_of": cutoff,
        "generated_at": now(),
        "disclaimer": DISCLAIMER,
        "limitations": [
            "Valuations use available closing prices and your manual transaction ledger.",
            "Concentration measures allocation; it does not capture correlations or guarantee diversification.",
            "Limits are your own settings, not recommended allocations.",
        ],
    }


def sensitivity(report, body):
    if body.portfolio_fingerprint != report["portfolio_fingerprint"]:
        raise HTTPException(
            409,
            "Your holdings or source changed. Refresh before previewing another scenario.",
        )
    if not report["positions"]:
        raise HTTPException(422, "Add holdings before previewing a scenario")
    sectors = {row["sector"] for row in report["sectors"]}
    if any(name not in sectors for name in body.sector_shocks):
        raise HTTPException(422, "Sector overrides must match the current portfolio")
    market_factor = 1 + body.market_shock_pct / 100
    position_changes = {sector: [] for sector in sectors}
    rows = []
    for p in report["positions"]:
        shock = body.sector_shocks.get(p["sector"], body.market_shock_pct)
        projected = p["value"] * (1 + shock / 100)
        position_changes[p["sector"]].append((p["value"], projected))
        rows.append(
            {
                **p,
                "shock_pct": shock,
                "projected_value": projected,
                "change": projected - p["value"],
            }
        )
    total = math.fsum(row["projected_value"] for row in rows)
    sector_effects = []
    for item in report["sectors"]:
        sector = item["sector"]
        positions = position_changes[sector]
        value = math.fsum(current for current, _ in positions)
        projected = math.fsum(after for _, after in positions)
        market_only = value * market_factor
        applied_shock = body.sector_shocks.get(sector, body.market_shock_pct)
        sector_effects.append(
            {
                "sector": sector,
                "weight_pct": item["weight_pct"],
                "shock_pct": applied_shock,
                "is_override": sector in body.sector_shocks,
                "current_value": value,
                "market_only_value": market_only,
                "projected_value": projected,
                "change": projected - value,
                "override_effect": value
                * (applied_shock - body.market_shock_pct)
                / 100,
            }
        )
    market_only = report["nav"] * market_factor
    return {
        "positions": rows,
        "sector_effects": sector_effects,
        "market_only_value": market_only,
        "override_effect": math.fsum(row["override_effect"] for row in sector_effects),
        "current_value": report["nav"],
        "projected_value": total,
        "change": total - report["nav"],
        "change_pct": (total / report["nav"] - 1) * 100,
        "assumptions": {
            "market_shock_pct": body.market_shock_pct,
            "sector_shocks": body.sector_shocks,
            "sector_override": "replaces the market move for that sector",
            "quantities": "unchanged",
        },
        "portfolio_fingerprint": report["portfolio_fingerprint"],
        "dataset_version": report["dataset_version"],
        "as_of": report["as_of"],
        "data_status": report["data_status"],
        "disclaimer": DISCLAIMER,
        "limitations": [
            "Hypothetical sensitivity only; not a forecast, backtest or recommendation.",
            "Fixed holdings; excludes fees, taxes, liquidity, rebalancing and second-order effects.",
        ],
    }


def router(current_user, lock_account):
    r = APIRouter(prefix="/api/v1", tags=["Portfolio review"])

    @r.get("/portfolio-review")
    def portfolio_review(user=Depends(current_user)):
        with db() as session:
            return review(session, user)

    @r.put("/portfolio-review/limits")
    def save_limits(body: LimitsBody, user=Depends(current_user)):
        with db() as session:
            lock_account(session, user)
            previous = limits_for(session, user)
            if previous["revision"] != body.revision:
                raise HTTPException(
                    409, "Limits changed in another window. Refresh before saving."
                )
            value = {
                **body.model_dump(),
                "revision": body.revision + 1,
                "updated_at": now(),
            }
            row = session.get(Resource, "portfolio-limits:" + user.id)
            if row:
                row.payload = json.dumps(value, allow_nan=False)
            else:
                session.add(
                    Resource(
                        id="portfolio-limits:" + user.id,
                        user_id=user.id,
                        kind="portfolio_limits",
                        payload=json.dumps(value, allow_nan=False),
                    )
                )
            audit(
                session,
                user.id,
                "portfolio_limits.updated",
                {"revision": value["revision"]},
            )
            return value

    @r.post("/portfolio-review/stress")
    def stress(body: StressBody, user=Depends(current_user)):
        with db() as session:
            return sensitivity(review(session, user), body)

    @r.get("/portfolio-review/scenarios")
    def list_scenarios(user=Depends(current_user)):
        with db() as session:
            return {
                "items": [scenario_item(row) for row in saved_scenarios(session, user)],
                "limit": SCENARIO_LIMIT,
            }

    @r.post("/portfolio-review/scenarios", status_code=201)
    def save_scenario(body: SavedScenarioBody, user=Depends(current_user)):
        sectors = {row[2] for row in CATALOG}
        if not body.sector_shocks.keys() <= sectors:
            raise HTTPException(
                422, "Choose sectors from the EquityAI company catalogue"
            )
        value = body.model_dump(mode="json")
        with db() as session:
            lock_account(session, user)
            identifier = scenario_id(user, body.request_id)
            existing = session.get(Resource, identifier)
            if existing:
                if (
                    existing.user_id != user.id
                    or existing.kind != SCENARIO_KIND
                    or json.loads(existing.payload) != value
                ):
                    raise HTTPException(
                        409, "This save request already names another scenario"
                    )
                return scenario_item(existing)
            rows = saved_scenarios(session, user)
            if len(rows) >= SCENARIO_LIMIT:
                raise HTTPException(
                    429, "Remove a saved scenario to make room for another"
                )
            if any(
                json.loads(row.payload)["name"].casefold() == body.name.casefold()
                for row in rows
            ):
                raise HTTPException(409, "A saved scenario already uses this name")
            row = Resource(
                id=identifier,
                kind=SCENARIO_KIND,
                user_id=user.id,
                created_at=now(),
                payload=json.dumps(value, allow_nan=False),
            )
            session.add(row)
            audit(
                session,
                user.id,
                "portfolio_scenario.saved",
                {"id": str(body.request_id)},
            )
            return scenario_item(row)

    @r.delete("/portfolio-review/scenarios/{request_id}")
    def remove_scenario(request_id: UUID, user=Depends(current_user)):
        with db() as session:
            lock_account(session, user)
            row = session.get(Resource, scenario_id(user, request_id))
            if not row or row.user_id != user.id or row.kind != SCENARIO_KIND:
                raise HTTPException(404, "Saved scenario not found")
            session.delete(row)
            audit(
                session, user.id, "portfolio_scenario.deleted", {"id": str(request_id)}
            )
        return {"ok": True}

    @r.get("/review-centre")
    def review_centre(user=Depends(current_user)):
        today = today_india()
        with db() as session:
            rows = session.scalars(
                select(Resource)
                .where(
                    Resource.user_id == user.id,
                    Resource.kind.in_(["research_note", "alert"]),
                )
                .order_by(Resource.created_at.desc(), Resource.id.desc())
                .limit(250)
            ).all()
            due = []
            triggered = []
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
                            "overdue_days": (
                                datetime.fromisoformat(today)
                                - datetime.fromisoformat(value["review_on"])
                            ).days,
                        }
                    )
                elif row.kind == "alert" and value.get("triggered"):
                    triggered.append(
                        {
                            "id": row.id,
                            "symbol": value["symbol"],
                            "kind": value.get("kind", "price"),
                            "headline": value.get("event_headline"),
                            "triggered_at": value.get("triggered_at"),
                            "evaluated_at": value.get("evaluated_at"),
                            "data_status": value.get("data_status"),
                            "source_url": value.get("event_source_url"),
                        }
                    )
            due.sort(key=lambda row: (row["review_on"], row["id"]))
            portfolio = None
            portfolio_error = None
            try:
                portfolio = review(session, user)
            except HTTPException as exc:
                portfolio_error = {"status": exc.status_code, "message": exc.detail}
            return {
                "today": today,
                "timezone": "Asia/Kolkata",
                "due_notes": due,
                "triggered_alerts": triggered,
                "portfolio_breaches": portfolio["breaches"] if portfolio else [],
                "portfolio_available": portfolio is not None,
                "portfolio_error": portfolio_error,
                "source_version": portfolio["dataset_version"] if portfolio else None,
                "generated_at": now(),
                "notice": "This view refreshes on opening or manual refresh. It does not send email or push notifications.",
                "disclaimer": DISCLAIMER,
            }

    return r
