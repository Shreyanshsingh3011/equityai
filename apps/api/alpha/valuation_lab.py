"""Bounded equity cash-flow scenarios and inverse expectations, no market feed."""

import json
from datetime import date
from decimal import Decimal, localcontext
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from .data import CATALOG
from .financial_evidence import checked, store_value
from .portfolio_review import today_india
from .research_library import digest, owned
from .stock_chat import DISCLAIMER
from .store import Resource, audit, db, now

KIND = "equity_valuation_model"
POLICY = "equity-cash-flow-v1"
NOTICE = "Hypothetical equity cash-flow model using your assumptions, not a price target, forecast or independently verified valuation. No market price is fetched and no shared scores or holdings change."


class Assumptions(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )
    symbol: str = Field(pattern=r"^[A-Z0-9&.\-]{1,32}$")
    title: str = Field(min_length=3, max_length=100)
    valuation_on: date
    currency: Literal["INR", "USD"]
    annual_fcfe_millions: Decimal = Field(
        gt=0, le=Decimal("1000000000"), max_digits=18, decimal_places=6
    )
    diluted_shares_millions: Decimal = Field(
        gt=0, le=Decimal("1000000000"), max_digits=18, decimal_places=6
    )
    growth_pct: Decimal = Field(ge=-50, le=100, max_digits=8, decimal_places=4)
    cost_of_equity_pct: Decimal = Field(ge=1, le=50, max_digits=8, decimal_places=4)
    terminal_growth_pct: Decimal = Field(ge=-5, le=8, max_digits=8, decimal_places=4)
    years: Literal[5, 10]
    reference_price: Decimal | None = Field(
        default=None, gt=0, le=Decimal("1000000000"), max_digits=18, decimal_places=6
    )
    basis_note: str = Field(min_length=12, max_length=1500)
    acknowledged: Literal[True]

    @model_validator(mode="after")
    def consistent(self):
        if self.cost_of_equity_pct - self.terminal_growth_pct < Decimal("0.5"):
            raise ValueError(
                "Cost of equity must exceed terminal growth by at least 0.5 percentage points"
            )
        if self.valuation_on.isoformat() > today_india():
            raise ValueError("Use today or an earlier valuation date")
        return self


class SavedModel(Assumptions):
    request_id: UUID = Field(default_factory=uuid4)


def equity_value(body, growth=None, discount=None):
    growth = body.growth_pct / 100 if growth is None else growth / 100
    discount = body.cost_of_equity_pct / 100 if discount is None else discount / 100
    terminal_growth = body.terminal_growth_pct / 100
    if discount - terminal_growth < Decimal("0.005") or discount <= 0:
        return None
    cash = body.annual_fcfe_millions
    present = Decimal(0)
    schedule = []
    for year in range(1, body.years + 1):
        cash *= 1 + growth
        pv = cash / (1 + discount) ** year
        present += pv
        schedule.append(
            {
                "year": year,
                "equity_cash_flow_millions": str(cash),
                "present_value_millions": str(pv),
            }
        )
    terminal = cash * (1 + terminal_growth) / (discount - terminal_growth)
    terminal_pv = terminal / (1 + discount) ** body.years
    total = present + terminal_pv
    return {
        "equity_value_millions": str(total),
        "value_per_share": str(total / body.diluted_shares_millions),
        "terminal_value_millions": str(terminal),
        "terminal_present_value_millions": str(terminal_pv),
        "terminal_share_pct": str(terminal_pv / total * 100),
        "schedule": schedule,
    }


def calculate(body):
    with localcontext() as context:
        context.prec = 40
        base = equity_value(body)
        sensitivity = []
        for move in (-2, 0, 2):
            discount = body.cost_of_equity_pct + move
            cells = []
            for delta in (-2, 0, 2):
                growth = body.growth_pct + delta
                result = (
                    equity_value(body, growth, discount)
                    if -50 <= growth <= 100 and 1 <= discount <= 50
                    else None
                )
                cells.append(
                    {
                        "growth_pct": str(growth),
                        "value_per_share": (
                            result["value_per_share"] if result else None
                        ),
                        "reason": (
                            None
                            if result
                            else "Outside model bounds or discount-rate/terminal-growth guard"
                        ),
                    }
                )
            sensitivity.append({"cost_of_equity_pct": str(discount), "cells": cells})
        reverse = {"status": "not_requested"}
        if body.reference_price is not None:
            lower, upper = Decimal(-50), Decimal(100)
            low_value = Decimal(equity_value(body, lower)["value_per_share"])
            high_value = Decimal(equity_value(body, upper)["value_per_share"])
            if not low_value <= body.reference_price <= high_value:
                reverse = {
                    "status": "outside_model_range",
                    "lower_growth_pct": "-50",
                    "upper_growth_pct": "100",
                    "lower_value_per_share": str(low_value),
                    "upper_value_per_share": str(high_value),
                    "reason": "No constant-growth solution exists inside the supported growth range for these other assumptions.",
                }
            else:
                for _ in range(90):
                    middle = (lower + upper) / 2
                    trial = Decimal(equity_value(body, middle)["value_per_share"])
                    if trial < body.reference_price:
                        lower = middle
                    else:
                        upper = middle
                implied = (lower + upper) / 2
                implied_value = equity_value(body, implied)
                reverse = {
                    "status": "solved",
                    "implied_growth_pct": str(implied),
                    "matched_value_per_share": implied_value["value_per_share"],
                    "reference_price": str(body.reference_price),
                    "absolute_price_residual": str(
                        abs(
                            Decimal(implied_value["value_per_share"])
                            - body.reference_price
                        )
                    ),
                    "notice": "This is the constant FCFE growth required by this model with every other assumption held fixed; it is not a forecast or probability.",
                }
        result = {
            "policy_version": POLICY,
            "assumptions": body.model_dump(mode="json", exclude={"request_id"}),
            "base": base,
            "sensitivity": sensitivity,
            "reverse_dcf": reverse,
            "formula": "Equity value = sum(FCFE_t / (1 + cost_of_equity)^t) + [FCFE_N × (1 + terminal_growth) / (cost_of_equity − terminal_growth)] / (1 + cost_of_equity)^N; value/share = equity value / diluted shares",
            "units": "FCFE and equity value in currency millions; diluted shares in millions; per-share result in the selected currency.",
            "terminal_dependence_notice": "A high terminal-value share makes this model particularly sensitive to distant assumptions.",
            "limitations": [
                "FCFE is cash available to equity after reinvestment and net borrowing effects; operating cash flow or net income is not substituted for it.",
                "Discount rate is cost of equity, not WACC. No additional cash/debt adjustment is added to this equity model.",
                "Constant forecast growth, constant share count and an abrupt stable-growth terminal phase are simplifying assumptions.",
                "Positive starting FCFE only. This model is unsuitable without a defensible cash-flow basis and stable financing assumptions.",
                "All figures, share count, reference price and rates are user-entered assumptions, not source-verified company data.",
            ],
            "methodology_sources": [
                "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/fcfe.html",
                "https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/val.html",
            ],
            "notice": NOTICE,
            "disclaimer": DISCLAIMER,
        }
        result["evidence_hash"] = digest(result)
        return result


def router(current_user, lock_account):
    r = APIRouter(
        prefix="/api/v1/valuation-lab", tags=["Private valuation assumptions"]
    )

    @r.post("/calculate")
    def compute(body: Assumptions, user=Depends(current_user)):
        if body.symbol not in {row[0] for row in CATALOG}:
            raise HTTPException(404, "Unknown company")
        return calculate(body)

    @r.get("/models")
    def models(
        symbol: str = Query(min_length=1, max_length=32), user=Depends(current_user)
    ):
        with db() as s:
            rows = s.scalars(
                select(Resource)
                .where(Resource.user_id == user.id, Resource.kind == KIND)
                .order_by(Resource.created_at.desc(), Resource.id.desc())
                .limit(21)
            ).all()
            if len(rows) > 20:
                raise HTTPException(409, "Saved model allowance exceeded")
            values = [checked(row) for row in rows]
            for value in values:
                if value["result"]["evidence_hash"] != digest(
                    {k: v for k, v in value["result"].items() if k != "evidence_hash"}
                ):
                    raise HTTPException(409, "Saved calculation integrity check failed")
            return {
                "items": [v for v in values if v["symbol"] == symbol],
                "limit": 20,
                "notice": NOTICE,
            }

    @r.post("/models", status_code=201)
    def save_model(body: SavedModel, user=Depends(current_user)):
        if body.symbol not in {row[0] for row in CATALOG}:
            raise HTTPException(404, "Unknown company")
        request_hash = digest(body.model_dump(mode="json"))
        id = "valuation:" + user.id + ":" + body.request_id.hex
        with db() as s:
            lock_account(s, user)
            previous = s.get(Resource, id)
            if previous:
                value = checked(owned(s, user, id, KIND))
                if value["request_hash"] != request_hash:
                    raise HTTPException(
                        409, "Request ID already names a different model"
                    )
                return value
            if (
                s.scalar(
                    select(func.count())
                    .select_from(Resource)
                    .where(Resource.user_id == user.id, Resource.kind == KIND)
                )
                >= 20
            ):
                raise HTTPException(429, "Private limit: 20 saved model snapshots")
            result = calculate(body)
            value = {
                "symbol": body.symbol,
                "title": body.title,
                "created_at": now(),
                "result": result,
                "request_hash": request_hash,
                "independently_validated": False,
            }
            row = Resource(id=id, user_id=user.id, kind=KIND)
            store_value(row, value)
            s.add(row)
            audit(s, user.id, "valuation.saved", {"id": id, "policy_version": POLICY})
            return checked(row)

    @r.delete("/models/{id}")
    def remove(id: str, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            s.delete(owned(s, user, id, KIND))
            audit(s, user.id, "valuation.deleted", {"id": id})
        return {"ok": True}

    return r
