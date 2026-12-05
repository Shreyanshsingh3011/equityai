from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import os
import secrets
import time
from bisect import bisect_left, bisect_right
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response, Depends, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, model_validator, ConfigDict
from sqlalchemy import select, delete, func, update
from sqlalchemy.exc import IntegrityError

from . import store
from .chart_patterns import PATTERN_HISTORY, scan_chart
from .order_blocks import VERSION as ORDER_BLOCK_VERSION, analyze_order_blocks, liquidity_board
from .store import (
    User,
    Session,
    Resource,
    Audit,
    Observation,
    Job,
    Usage,
    db,
    audit,
    now,
    uid,
    insert_once,
    AuthState,
    AuthAction,
)
from .data import (
    adapter,
    CATALOG,
    CUTOFF,
    DATASET_VERSION,
    provenance,
    CSVAdapter,
    current_cutoff,
)
from .metrics import REGISTRY, CATEGORIES, COUNTS
from .scoring import universe, score, summary, WEIGHTS
from .backtest import BacktestConfig, run, temporal_splits
from .portfolio import Transaction, analyze
from .research import provider
from .branding import PRODUCT_NAME
from .security import verify_totp
from .market import state as market_state

log = logging.getLogger("alpha")
ALLOWED_ORIGINS = set(
    os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://testserver",
    ).split(",")
)
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
limits = defaultdict(deque)


@asynccontextmanager
async def lifespan(app):
    store.initialize()
    # Warm only the reusable analytics cache; no external IO at startup.
    if market_state()["mode"] == "demo":
        universe()
    yield


app = FastAPI(
    title=f"{PRODUCT_NAME} API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


@app.middleware("http")
async def protect(request: Request, call_next):
    start = time.perf_counter()
    request_id = uid()
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if (
            origin
            and origin not in ALLOWED_ORIGINS
            and origin != str(request.base_url).rstrip("/")
        ):
            return JSONResponse(
                {
                    "error": {
                        "code": "ORIGIN_FORBIDDEN",
                        "message": "Untrusted request origin",
                    }
                },
                403,
            )
        length = request.headers.get("content-length", "0")
        try:
            maximum = (
                4_194_304
                if request.url.path == "/api/v1/pdf-documents/upload"
                else 2_100_000
            )
            too_large = int(length) > maximum
        except ValueError:
            too_large = True
        if too_large:
            return JSONResponse(
                {
                    "error": {
                        "code": "BODY_TOO_LARGE",
                        "message": "Request exceeds 2 MB",
                    }
                },
                413,
            )
    # Production uses an atomic database counter; local development may use memory.
    ip = request.client.host if request.client else "unknown"
    sensitive = request.method == "POST" and (
        "/auth/" in request.url.path or "/account/mfa/" in request.url.path
    )
    key = (ip, "auth" if sensitive else "general")
    from . import rate_limit

    capacity = 30 if sensitive else 600
    retry_after = 60
    try:
        if rate_limit.backend() == "database":
            accepted, retry_after = rate_limit.allow(ip, key[1], capacity)
        else:
            q = limits[key]
            t = time.monotonic()
            while q and q[0] < t - 60:
                q.popleft()
            accepted = len(q) < capacity
            if accepted:
                q.append(t)
            if len(limits) > 10000:
                limits.clear()
    except Exception:
        log.exception("Request throttling unavailable; request_id=%s", request_id)
        return JSONResponse(
            {
                "error": {
                    "code": "RATE_LIMIT_UNAVAILABLE",
                    "message": "Request throttling is temporarily unavailable",
                }
            },
            503,
        )
    if not accepted:
        return JSONResponse(
            {
                "error": {
                    "code": "RATE_LIMITED",
                    "message": "Please retry after the current request window",
                }
            },
            429,
            headers={"Retry-After": str(retry_after)},
        )
    data_paths = (
        "/api/v1/instruments",
        "/api/v1/market",
        "/api/v1/screens/run",
        "/api/v1/admin/quality",
        "/api/v1/research",
        "/api/v1/portfolios",
        "/api/v1/watchlists",
        "/api/v1/alerts",
        "/api/v1/backtests",
        "/api/v1/reports",
        "/api/v1/stock-chat",
    )
    if request.url.path.startswith(data_paths) and market_state()["mode"] != "demo":
        try:
            operator = current_user(request)
            if operator.role != "admin":
                raise HTTPException(
                    403,
                    "Upstox internal development data is restricted to the owner account",
                )
        except HTTPException as exc:
            return JSONResponse(
                {"error": {"code": "INTERNAL_DATA_RESTRICTED", "message": exc.detail}},
                exc.status_code,
            )
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = (
        "no-store"
        if ("auth" in request.url.path or request.cookies.get("alpha_session"))
        else "private, max-age=15"
    )
    response.headers["Server-Timing"] = (
        f"app;dur={(time.perf_counter()-start)*1000:.2f}"
    )
    return response


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(
        {"error": {"code": f"HTTP_{exc.status_code}", "message": exc.detail}},
        exc.status_code,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(
        {
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Invalid request",
                "fields": [
                    {"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
                    for e in exc.errors()
                ],
            }
        },
        422,
    )


def cutoff_date(value=None):
    value = value or current_cutoff()
    try:
        date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, "Use an ISO date")
    if value < "2013-01-01" or value > current_cutoff():
        raise HTTPException(422, "Cutoff outside dataset")
    return value


def require_symbol(symbol):
    if symbol not in {x[0] for x in CATALOG}:
        raise HTTPException(404, "Instrument not found")
    return symbol


def current_user(request: Request):
    token = request.cookies.get("alpha_session", "")
    if not token:
        raise HTTPException(401, "Sign in or start an isolated demo session")
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db() as s:
        session = s.get(Session, digest)
        if not session or session.expires_at < now():
            raise HTTPException(401, "Session expired")
        user = s.get(User, session.user_id)
        if not user:
            raise HTTPException(401, "Account not found")
        return user


def admin(user=Depends(current_user)):
    if user.role != "admin":
        raise HTTPException(403, "Admin role required")
    return user


def user_json(user):
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "plan": user.plan,
        "demo": bool(user.demo),
    }


def issue_session(s, user, response):
    token = secrets.token_urlsafe(40)
    s.add(
        Session(
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            user_id=user.id,
            expires_at=(datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        )
    )
    response.set_cookie(
        "alpha_session",
        token,
        httponly=True,
        samesite="strict",
        secure=COOKIE_SECURE,
        max_age=604800,
        path="/",
    )


class Credentials(BaseModel):
    email: str = Field(
        min_length=5, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$"
    )
    password: str = Field(min_length=12, max_length=128)
    name: str = Field(default="Researcher", min_length=1, max_length=80)
    consent: bool = False
    totp_code: str = Field(default="", max_length=64)


@app.post("/api/v1/auth/register")
def register(body: Credentials, response: Response):
    if not body.consent:
        raise HTTPException(422, "Consent to terms and privacy policy is required")
    try:
        with db() as s:
            user = User(
                id=uid(),
                email=body.email.lower(),
                name=body.name,
                password_hash=store.hash_password(body.password),
                role="user",
            )
            s.add(user)
            s.flush()
            issue_session(s, user, response)
            audit(
                s,
                user.id,
                "account.register",
                {
                    "consent_version": "terms-2026-11-v1",
                    "email_verification": "not_configured",
                },
            )
            result = user_json(user)
        return result
    except IntegrityError:
        raise HTTPException(409, "Account cannot be created with these details")


@app.post("/api/v1/auth/login")
def login(body: Credentials, response: Response):
    with db() as s:
        user = s.scalar(select(User).where(User.email == body.email.lower()))
        stored = (
            user.password_hash
            if user
            else store.hash_password("constant-dummy-password")
        )
        valid = store.verify_password(body.password, stored)
        if not user or not valid:
            raise HTTPException(401, "Invalid email or password")
        if not verify_totp(s, user.id, body.totp_code):
            raise HTTPException(401, "A fresh authenticator code is required")
        issue_session(s, user, response)
        audit(s, user.id, "account.login")
        return user_json(user)


@app.post("/api/v1/auth/demo")
def demo(response: Response):
    if market_state()["mode"] != "demo":
        raise HTTPException(
            403, "Demo sessions are disabled in the internal provider workspace"
        )
    with db() as s:
        user = User(
            id=uid(),
            email=f"demo-{uid()}@demo.invalid",
            name="Demo researcher",
            password_hash="disabled",
            demo=1,
        )
        s.add(user)
        s.flush()
        issue_session(s, user, response)
        for sym in ["TCS", "INFY", "HDFCBANK", "RELIANCE"]:
            s.add(
                Resource(
                    user_id=user.id,
                    kind="watchlist",
                    payload=json.dumps({"symbol": sym}),
                )
            )
        for sym, q, p in [
            ("TCS", 35, 3090.0),
            ("INFY", 50, 1610.0),
            ("HDFCBANK", 40, 1595.0),
            ("SUNPHARMA", 20, 1690.0),
        ]:
            s.add(
                Resource(
                    user_id=user.id,
                    kind="transaction",
                    payload=json.dumps(
                        {
                            "symbol": sym,
                            "side": "BUY",
                            "date": "2025-01-02",
                            "quantity": q,
                            "price": p,
                            "fees": 15,
                        }
                    ),
                )
            )
        audit(s, user.id, "demo.created")
        return user_json(user)


@app.get("/api/v1/auth/me")
def me(user=Depends(current_user)):
    return user_json(user)


@app.post("/api/v1/auth/logout")
def logout(request: Request, response: Response, user=Depends(current_user)):
    with db() as s:
        digest = hashlib.sha256(
            request.cookies.get("alpha_session", "").encode()
        ).hexdigest()
        row = s.get(Session, digest)
        if row:
            s.delete(row)
        audit(s, user.id, "account.logout")
    response.delete_cookie("alpha_session", path="/")
    return {"ok": True}


@app.get("/api/v1/account/export")
def account_export(user=Depends(current_user)):
    with db() as s:
        records = s.scalars(select(Resource).where(Resource.user_id == user.id)).all()
        return {
            "user": user_json(user),
            "usage": [
                {"date": r.day, "feature": r.feature, "count": r.count}
                for r in s.scalars(select(Usage).where(Usage.user_id == user.id))
            ],
            "records": [
                {
                    "id": r.id,
                    "kind": r.kind,
                    "data": (
                        {
                            "original_file_download": "/api/v1/pdf-documents/"
                            + r.id.split(":")[0]
                            + "/file"
                        }
                        if r.kind == "pdf_file"
                        else json.loads(r.payload)
                    ),
                }
                for r in records
            ],
        }


@app.delete("/api/v1/account")
def delete_account(response: Response, user=Depends(current_user)):
    with db() as s:
        s.execute(delete(Session).where(Session.user_id == user.id))
        s.execute(delete(Resource).where(Resource.user_id == user.id))
        s.execute(delete(Usage).where(Usage.user_id == user.id))
        s.execute(delete(AuthState).where(AuthState.user_id == user.id))
        s.execute(delete(AuthAction).where(AuthAction.user_id == user.id))
        s.delete(s.get(User, user.id))
        audit(
            s,
            "deleted:" + hashlib.sha256(user.id.encode()).hexdigest()[:16],
            "account.deleted",
            {"retained": "pseudonymous operational audit only"},
        )
    response.delete_cookie("alpha_session", path="/")
    return {"ok": True}


@app.get("/api/v1/health")
def health():
    current = market_state()
    with db() as s:
        setup_required = (
            s.scalar(select(User.id).where(User.role == "admin").limit(1)) is None
        )
    return {
        "status": "ok",
        "product": PRODUCT_NAME,
        "dataset": current["version"],
        "data_status": current["status"],
        "market_mode": current["mode"],
        "cutoff": current_cutoff(),
        "setup_required": setup_required,
        "owner_setup_available": os.getenv("APP_ENV") == "production",
        "ai_gateway_authentication_available": bool(
            os.getenv("AI_GATEWAY_API_KEY") or os.getenv("VERCEL_OIDC_TOKEN")
        ),
        "live_execution": False,
    }


@app.get("/api/v1/market/order-blocks")
def market_order_blocks(as_of: str | None = None):
    cutoff = cutoff_date(as_of)
    state = market_state()
    return {
        **liquidity_board(state["version"], cutoff),
        "cutoff": cutoff,
        "source": state["version"],
        "source_mode": state["mode"],
        "data_status": state["status"],
        "frequency": "daily",
        "method": ORDER_BLOCK_VERSION,
    }


@app.get("/api/v1/market/overview")
def market_overview():
    import numpy as np
    from .market import datasets

    current = market_state()
    pinned = datasets(current["version"])
    catalog = [
        (d.instrument["symbol"], d.instrument["name"], d.instrument["sector"])
        for d in pinned
    ]
    bars = {d.instrument["symbol"]: d.bars[-253:] for d in pinned}
    if not bars:
        raise HTTPException(422, "Sync market observations first")
    common = set.intersection(*({b["date"] for b in rows} for rows in bars.values()))
    dates = sorted(common)
    if len(dates) < 2:
        raise HTTPException(422, "At least two common price sessions are required")
    bars = {
        symbol: [b for b in rows if b["date"] in common]
        for symbol, rows in bars.items()
    }

    def index(symbols):
        a = np.array([[b["close"] for b in bars[s]] for s in symbols])
        values = np.mean(a / a[:, 0, None], axis=0) * 100
        return {
            "value": round(float(values[-1]), 3),
            "change": float((values[-1] / values[-2] - 1) * 100),
            "values": values.tolist(),
        }

    sectors = []
    for sector in sorted({s[2] for s in catalog}):
        selected = [s[0] for s in catalog if s[2] == sector]
        sectors.append({"name": sector, "symbols": selected, **index(selected)})
    full = index(list(bars))
    stocks = universe(current_cutoff(), current["version"])
    return {
        "index": full,
        "dates": dates,
        "sectors": sectors,
        "breadth": {
            "advancing": sum(
                s["change"] is not None and s["change"] > 0 for s in stocks.values()
            ),
            "declining": sum(
                s["change"] is not None and s["change"] < 0 for s in stocks.values()
            ),
            "total": len(catalog),
        },
        "data_status": current["status"],
        "as_of": current_cutoff(),
        "benchmark_name": (
            "Synthetic equal-weight universe (base 100)"
            if current["mode"] == "demo"
            else "Available Upstox companies · equal-weight price index (base 100)"
        ),
    }


@app.get("/api/v1/instruments")
def instruments(
    q: str = Query("", max_length=100),
    sector: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    as_of: str | None = None,
):
    rows = [
        s
        for s in universe(cutoff_date(as_of)).values()
        if (q.lower() in (s["symbol"] + " " + s["name"] + " " + s["isin"]).lower())
        and (not sector or s["sector"] == sector)
    ]
    return {
        "items": [summary(s) for s in rows[offset : offset + limit]],
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "data_status": market_state()["status"],
    }


@app.get("/api/v1/instruments/{symbol}")
def instrument(symbol: str, as_of: str | None = None):
    return summary(universe(cutoff_date(as_of))[require_symbol(symbol)])


@app.get("/api/v1/instruments/{symbol}/ohlcv")
def ohlcv(
    symbol: str, sessions: int = Query(252, ge=20, le=3500), as_of: str | None = None
):
    cutoff = cutoff_date(as_of)
    d = adapter.load(require_symbol(symbol)).as_of(cutoff)
    state = market_state()
    recent = d.bars[-PATTERN_HISTORY:]
    tags = None
    pattern_status = "adjusted_history_required"
    if state["mode"] == "demo":
        tags = scan_chart({bar["date"]: bar["close"] for bar in recent}, [bar["date"] for bar in recent], cutoff)
        pattern_status = "insufficient_history" if tags is None else "ready"
    return {
        "items": d.bars[-sessions:],
        "data_status": state["status"],
        "source": state["version"],
        "chart_patterns": {"status": pattern_status, "tags": tags or [], "source_mode": state["mode"]},
        "order_blocks": {
            **analyze_order_blocks(d.bars),
            "method": ORDER_BLOCK_VERSION,
            "source_mode": state["mode"],
        },
        "calendar": (
            "synthetic weekdays; not exchange calendar"
            if state["mode"] == "demo"
            else "provider-reported sessions; corporate action adjustments unverified"
        ),
    }


@app.get("/api/v1/instruments/{symbol}/fundamentals")
def fundamentals(symbol: str, as_of: str | None = None):
    d = adapter.load(require_symbol(symbol)).as_of(cutoff_date(as_of))
    return {
        "items": d.financials,
        "unit": "INR millions except per-share amounts and counts",
        "basis": "annual consolidated",
        "data_status": market_state()["status"],
    }


@app.get("/api/v1/instruments/{symbol}/metrics")
def metrics(symbol: str, as_of: str | None = None, category: str = ""):
    stock = universe(cutoff_date(as_of))[require_symbol(symbol)]
    return {
        "items": [
            m
            for m in stock["metrics"].values()
            if not category or m["category"] == category
        ],
        "coverage": stock["coverage"],
        "as_of": cutoff_date(as_of),
        "financial_period": stock["financial_period"],
        "data_status": market_state()["status"],
    }


@app.get("/api/v1/instruments/{symbol}/scores")
def scores(
    symbol: str,
    model: Literal["long_term", "swing", "intraday"] = "long_term",
    as_of: str | None = None,
):
    return score(require_symbol(symbol), model, cutoff_date(as_of))


@app.get("/api/v1/instruments/{symbol}/provenance")
def sources(symbol: str, as_of: str | None = None):
    d = adapter.load(require_symbol(symbol)).as_of(cutoff_date(as_of))
    items = []
    for f in d.financials[-3:]:
        p = provenance(
            symbol, "reported_financials", f["period_end"], f["published_at"]
        )
        items.append(
            p
            | {
                "value": {k: v for k, v in f.items() if isinstance(v, (float, int))},
                "unit": "INR millions; per-share INR; count where defined",
            }
        )
    if d.bars:
        items.append(
            provenance(symbol, "ohlcv", d.bars[-1]["date"], d.bars[-1]["published_at"])
            | {"value": d.bars[-1]}
        )
    for o in d.ownership[-2:]:
        items.append(
            provenance(symbol, "ownership", o["period_end"], o["published_at"])
            | {"value": o, "unit": "percent of shares; board member counts where named"}
        )
    return {
        "items": items,
        "entitlement": (
            "synthetic-demo-only"
            if market_state()["mode"] == "demo"
            else "internal-development-only"
        ),
        "isin": d.instrument["isin"],
    }


@app.get("/api/v1/registry")
def registry():
    return {
        "items": [m.spec() for m in REGISTRY.values()],
        "categories": dict(zip(CATEGORIES, COUNTS)),
        "total": 270,
    }


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["and", "or"] | None = None
    rules: list["Rule"] | None = Field(default=None, max_length=20)
    metric: str | None = None
    op: Literal[
        "gt", "gte", "lt", "lte", "eq", "between", "percentile_gte", "percentile_lte"
    ] = "gte"
    value: float = 0
    upper: float | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.mode:
            if self.metric or not self.rules:
                raise ValueError("Group needs nonempty rules and no metric")
        else:
            if self.rules or self.metric not in REGISTRY:
                raise ValueError("Leaf needs a valid metric")
            if self.op == "between" and (self.upper is None or self.upper < self.value):
                raise ValueError("Between needs ordered upper bound")
        return self


class Screen(BaseModel):
    rule: Rule
    sector: str = ""
    name: str = Field(default="My screen", max_length=80)


def validate_rule_depth(rule: Rule, depth=0):
    if depth > 5:
        raise HTTPException(422, "Maximum rule nesting is 5")
    for child in rule.rules or ():
        validate_rule_depth(child, depth + 1)


def _rule_match(stock, rule: Rule, peer_values):
    if rule.mode:
        children = (_rule_match(stock, r, peer_values) for r in rule.rules)
        return all(children) if rule.mode == "and" else any(children)
    value = stock["metrics"][rule.metric]["value"]
    if value is None:
        return False
    if rule.op.startswith("percentile"):
        peers = peer_values(stock["sector"], rule.metric)
        if len(peers) < 3:
            return False
        left = bisect_left(peers, value)
        right = bisect_right(peers, value)
        value = (left + 0.5 * (right - left)) / len(peers) * 100
    return {
        "gt": lambda: value > rule.value,
        "gte": lambda: value >= rule.value,
        "lt": lambda: value < rule.value,
        "lte": lambda: value <= rule.value,
        "eq": lambda: value == rule.value,
        "between": lambda: rule.value <= value <= rule.upper,
        "percentile_gte": lambda: value >= rule.value,
        "percentile_lte": lambda: value <= rule.value,
    }[rule.op]()


def screen_matcher(rule: Rule, stocks):
    validate_rule_depth(rule)
    peers = {}

    def peer_values(sector, metric):
        key = (sector, metric)
        if key not in peers:
            peers[key] = sorted(
                value
                for stock in stocks
                if stock["sector"] == sector
                and (value := stock["metrics"][metric]["value"]) is not None
            )
        return peers[key]

    def matches(stock):
        return _rule_match(stock, rule, peer_values)

    return matches


@app.post("/api/v1/screens/run")
def screen_run(body: Screen):
    source = market_state()
    cutoff = current_cutoff(source["mode"])
    stocks = universe(cutoff, source["version"]).values()
    matches = screen_matcher(body.rule, stocks)
    rows = [
        summary(s)
        for s in stocks
        if (not body.sector or s["sector"] == body.sector) and matches(s)
    ]
    return {
        "items": sorted(
            rows,
            key=lambda x: x["score"] if x["score"] is not None else -1,
            reverse=True,
        ),
        "total": len(rows),
        "rule": body.rule.model_dump(),
        "description": "Null and not-applicable observations do not match any condition. Percentiles are raw ascending sector midranks.",
        "data_status": source["status"],
        "as_of": cutoff,
    }


def get_resources(s, user, kind):
    return s.scalars(
        select(Resource)
        .where(Resource.user_id == user.id, Resource.kind == kind)
        .order_by(Resource.created_at)
    ).all()


def lock_account(s, user):
    # A harmless UPDATE acquires a row/write lock on both PostgreSQL and SQLite.
    # Acquire it before validating inventory or limits so concurrent mutations serialize.
    changed = s.execute(
        update(User).where(User.id == user.id).values(name=User.name)
    ).rowcount
    if changed != 1:
        raise HTTPException(401, "Account no longer exists")


def save_resource(s, user, kind, payload):
    r = Resource(
        id=uid(),
        user_id=user.id,
        kind=kind,
        payload=json.dumps(payload, allow_nan=False),
    )
    s.add(r)
    audit(s, user.id, kind + ".created", {"resource_id": r.id})
    return r


@app.get("/api/v1/screens")
def saved_screens(user=Depends(current_user)):
    with db() as s:
        return {
            "items": [
                {"id": r.id, **json.loads(r.payload)}
                for r in get_resources(s, user, "screen")
            ]
        }


@app.post("/api/v1/screens")
def save_screen(body: Screen, user=Depends(current_user)):
    # Validate recursion depth before saving.
    validate_rule_depth(body.rule)
    with db() as s:
        if len(get_resources(s, user, "screen")) >= 20:
            raise HTTPException(403, "Maximum 20 saved screens")
        r = save_resource(s, user, "screen", body.model_dump())
        return {"id": r.id}


@app.get("/api/v1/watchlists")
def watchlist(user=Depends(current_user)):
    with db() as s:
        return {
            "items": [
                {"id": r.id, **summary(universe()[json.loads(r.payload)["symbol"]])}
                for r in get_resources(s, user, "watchlist")
            ]
        }


class SymbolBody(BaseModel):
    symbol: str


@app.post("/api/v1/watchlists")
def watch_add(body: SymbolBody, user=Depends(current_user)):
    require_symbol(body.symbol)
    with db() as s:
        existing = get_resources(s, user, "watchlist")
        if any(json.loads(r.payload)["symbol"] == body.symbol for r in existing):
            return {"ok": True, "duplicate": True}
        if len(existing) >= 50:
            raise HTTPException(403, "Watchlist limit reached")
        r = save_resource(s, user, "watchlist", body.model_dump())
        return {"id": r.id}


@app.delete("/api/v1/resources/{id}")
def remove_resource(id: str, user=Depends(current_user)):
    with db() as s:
        r = s.get(Resource, id)
        if not r or r.user_id != user.id:
            raise HTTPException(404, "Resource not found")
        if r.kind not in ("watchlist", "alert", "screen"):
            raise HTTPException(403, "Use the owning workflow to change this record")
        audit(s, user.id, r.kind + ".deleted", {"id": r.id})
        s.delete(r)
        return {"ok": True}


@app.get("/api/v1/portfolios")
def portfolio(user=Depends(current_user)):
    with db() as s:
        return analyze(
            [json.loads(r.payload) for r in get_resources(s, user, "transaction")]
        )


@app.post("/api/v1/portfolios/transactions")
def transaction(body: Transaction, user=Depends(current_user)):
    with db() as s:
        lock_account(s, user)
        tx = [json.loads(r.payload) for r in get_resources(s, user, "transaction")]
        if len(tx) >= 10000:
            raise HTTPException(403, "Transaction limit reached")
        try:
            result = analyze(tx + [body.model_dump()])
        except ValueError as e:
            raise HTTPException(422, str(e))
        save_resource(s, user, "transaction", body.model_dump())
        return result


class CSVBody(BaseModel):
    content: str = Field(max_length=2_000_000)


@app.post("/api/v1/portfolios/import")
def import_transactions(body: CSVBody, user=Depends(current_user)):
    try:
        parsed = []
        for row in csv.DictReader(io.StringIO(body.content)):
            if len(parsed) >= 1000:
                raise ValueError("Maximum 1000 rows per import")
            parsed.append(Transaction(**row).model_dump())
        if not parsed:
            raise ValueError("No transactions")
        with db() as s:
            lock_account(s, user)
            tx = [json.loads(r.payload) for r in get_resources(s, user, "transaction")]
            if len(tx) + len(parsed) > 10000:
                raise ValueError("Transaction limit reached")
            result = analyze(tx + parsed)
            for row in parsed:
                save_resource(s, user, "transaction", row)
            return result | {"imported": len(parsed)}
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))


@app.post("/api/v1/import/ohlcv/validate")
def validate_csv(body: CSVBody, user=Depends(current_user)):
    try:
        rows = CSVAdapter.parse(body.content)
    except (ValueError, KeyError, OverflowError) as e:
        raise HTTPException(422, str(e))
    return {
        "valid": True,
        "rows": len(rows),
        "preview": rows[:3],
        "status": "validated_only",
        "notice": "Validation does not replace the synthetic research universe. Admin ingestion requires a source entitlement.",
    }


class AlertBody(BaseModel):
    symbol: str
    kind: Literal["price", "score", "event"] = "price"
    op: Literal["above", "below"] = "above"
    price: float | None = Field(default=None, gt=0, le=1e8)
    score_threshold: float | None = Field(default=None, ge=0, le=100)
    model: Literal["long_term", "swing"] = "long_term"
    event_type: Literal[
        "any", "earnings", "dividend", "board_meeting", "split", "bonus", "other"
    ] = "any"

    @model_validator(mode="after")
    def required_threshold(self):
        if self.kind == "price" and self.price is None:
            raise ValueError("Price threshold required")
        if self.kind == "score" and self.score_threshold is None:
            raise ValueError("Score threshold required")
        return self


@app.get("/api/v1/alerts")
def alerts(user=Depends(current_user)):
    from .alerts import evaluate_all

    evaluate_all(user.id)
    with db() as s:
        return {
            "items": [
                {"id": r.id, **json.loads(r.payload)}
                for r in get_resources(s, user, "alert")
            ]
        }


@app.post("/api/v1/alerts")
def create_alert(body: AlertBody, user=Depends(current_user)):
    from .alerts import evaluate

    require_symbol(body.symbol)
    with db() as s:
        lock_account(s, user)
        if len(get_resources(s, user, "alert")) >= 50:
            raise HTTPException(403, "Alert limit reached")
        created = now()
        payload = body.model_dump() | {
            "market_mode": market_state()["mode"],
            "triggered": False,
            "delivery": "in-app",
            "data_status": market_state()["status"],
        }
        observed, triggered = evaluate(payload, created, s)
        payload.update(observed)
        payload["triggered"] = triggered
        if triggered:
            payload["triggered_at"] = created
        r = save_resource(s, user, "alert", payload)
        return {"id": r.id, "triggered": triggered}


PLAN_LIMITS = {
    "Free": {"reports": 10, "backtests": 3},
    "Pro": {"reports": 100, "backtests": 30},
    "Premium": {"reports": 500, "backtests": 100},
}


def meter(s, user, feature):
    day = datetime.now(timezone.utc).date().isoformat()
    id = f"usage:{user.id}:{day}:{feature}"
    insert_once(
        s,
        Usage,
        {"id": id, "user_id": user.id, "day": day, "feature": feature, "count": 0},
    )
    changed = s.execute(
        update(Usage)
        .where(Usage.id == id, Usage.count < PLAN_LIMITS[user.plan][feature])
        .values(count=Usage.count + 1)
    ).rowcount
    if changed != 1:
        raise HTTPException(403, f"{feature} daily limit reached")


class ResearchBody(BaseModel):
    use_ai: bool = False
    symbols: list[str] = Field(
        default_factory=lambda: ["TCS"], min_length=1, max_length=4
    )
    question: str = Field(
        default="Explain the fundamentals, valuation and risks.",
        min_length=1,
        max_length=1000,
    )
    as_of: str | None = None


@app.post("/api/v1/reports")
def research(body: ResearchBody, user=Depends(current_user)):
    body.as_of = cutoff_date(body.as_of)
    for sym in body.symbols:
        require_symbol(sym)
    if any(not adapter.load(sym).as_of(body.as_of).financials for sym in body.symbols):
        raise HTTPException(
            422, "No financial statements had been published by this cutoff"
        )
    if body.use_ai and user.role != "admin":
        raise HTTPException(403, "External model access is restricted to the owner")
    # Count model attempts before external IO, including rejected or failed answers.
    with db() as s:
        meter(s, user, "reports")
    result = provider.report(body.symbols, body.question, body.as_of)
    if body.use_ai:
        from .grounded_ai import explain

        try:
            answer = explain(body.symbols, body.question, body.as_of)
            result.update(
                grounded_answer=answer,
                mode="grounded_model_with_structured_report",
                model_id=answer["model"],
                limitations=answer["note"],
            )
            result["risk_flags"] = [
                v for v in result["risk_flags"] if v != "NO_EXTERNAL_MODEL"
            ]
        except ValueError as e:
            result.update(
                ai_error=str(e), mode="deterministic_fallback_after_model_error"
            )
    with db() as s:
        record = save_resource(s, user, "report", result)
        audit(
            s,
            user.id,
            "research.generated",
            {
                "report_id": record.id,
                "mode": result["mode"],
                "model": result["model_id"],
            },
        )
        return result | {"report_id": record.id, "created_at": now()}


@app.post("/api/v1/backtests")
def backtest(body: BacktestConfig, user=Depends(current_user)):
    with db() as s:
        meter(s, user, "backtests")
        try:
            result = run(body)
        except ValueError as e:
            raise HTTPException(422, str(e))
        record = save_resource(s, user, "backtest", result)
        return result | {
            "run_id": record.id,
            "temporal_splits": temporal_splits(body.start, body.end),
        }


@app.get("/api/v1/entitlements")
def entitlements(user=Depends(current_user)):
    with db() as s:
        usage = [
            {"date": r.day, "feature": r.feature, "count": r.count}
            for r in s.scalars(
                select(Usage).where(
                    Usage.user_id == user.id,
                    Usage.day == datetime.now(timezone.utc).date().isoformat(),
                )
            )
        ]
    return {
        "plan": user.plan,
        "limits": PLAN_LIMITS[user.plan],
        "usage": usage,
        "payments": "unconfigured",
        "live_execution": False,
        "email_verification": False,
        "plans": PLAN_LIMITS,
        "research_only": True,
    }


@app.post("/api/v1/billing/checkout")
def checkout(user=Depends(current_user)):
    raise HTTPException(
        503, "Merchant provider is not configured. No payment has been taken."
    )


@app.post("/api/v1/billing/webhook")
async def webhook(request: Request):
    secret = os.getenv("BILLING_TEST_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "Test webhook secret is not configured")
    raw = await request.body()
    signature = request.headers.get("x-alpha-signature", "")
    if not hmac.compare_digest(
        signature, hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    ):
        raise HTTPException(401, "Invalid signature")
    try:
        event = json.loads(raw)
        if (
            event["mode"] != "test"
            or event["type"]
            not in ("invoice.test", "refund.test", "subscription.cancel.test")
            or len(str(event["id"])) > 80
        ):
            raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "Only supported test-mode billing events are accepted")
    with db() as s:
        id = "billing:" + str(event["id"])
        if not insert_once(
            s,
            Resource,
            {
                "id": id,
                "user_id": "billing-system",
                "kind": "billing_event",
                "payload": json.dumps(event),
                "created_at": now(),
            },
        ):
            return {"ok": True, "duplicate": True, "mode": "test"}
        audit(
            s,
            "billing-system",
            "billing.test",
            {"event_id": event["id"], "mode": "test"},
        )
    return {"ok": True, "mode": "test", "subscription_changed": False}


@app.get("/api/v1/admin/quality")
def quality():
    all_ = universe()
    implemented = sum(m.calculate is not None for m in REGISTRY.values())
    return {
        "dataset": market_state()["version"],
        "data_status": market_state()["status"],
        "as_of": current_cutoff(),
        "symbols": len(all_),
        "registry_count": 270,
        "implemented_formulas": implemented,
        "source_blocked": 270 - implemented,
        "coverage_by_symbol": {s: v["coverage"] for s, v in all_.items()},
        "adapters": [
            {
                "name": market_state()["version"],
                "status": "healthy",
                "mode": market_state()["mode"],
            },
            {"name": "licensed_exchange_vendor", "status": "not_configured"},
        ],
        "quality": {
            "duplicate_price_dates": 0,
            "unmatched_fixture_symbols": 0,
            "reconciliation": "deterministic fixtures only; no independent source reconciliation",
        },
        "gates": {
            "live_market_feed": False,
            "live_trading": False,
            "real_payments": False,
            "email_delivery": False,
            "legal_review": False,
        },
        "staleness_days": (
            max(
                (date.today() - date.fromisoformat(v["as_of"])).days
                for v in all_.values()
            )
            if all_
            else None
        ),
    }


@app.get("/api/v1/admin/audit")
def audit_log(user=Depends(admin)):
    with db() as s:
        return {
            "items": [
                {
                    "id": r.id,
                    "user_id": r.user_id,
                    "action": r.action,
                    "created_at": r.created_at,
                    "payload": json.loads(r.payload),
                }
                for r in s.scalars(
                    select(Audit).order_by(Audit.created_at.desc()).limit(100)
                )
            ]
        }


class IngestBody(BaseModel):
    symbol: str
    content: str = Field(max_length=2_000_000)
    source_name: str = Field(min_length=2, max_length=100)
    licence_tag: str = Field(min_length=2, max_length=100)


@app.post("/api/v1/admin/ingestion")
def ingestion(body: IngestBody, user=Depends(admin)):
    require_symbol(body.symbol)
    try:
        rows = CSVAdapter.parse(body.content)
    except ValueError as e:
        raise HTTPException(422, str(e))
    payload = body.model_dump()
    payload.pop("content")
    payload["rows"] = rows
    key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    with db() as s:
        if s.get(Job, key):
            return {"job_id": key, "duplicate": True}
        s.add(Job(id=key, kind="ohlcv_ingest", payload=json.dumps(payload)))
        audit(s, user.id, "ingestion.queued", {"job_id": key})
    return {
        "job_id": key,
        "status": "pending",
        "notice": "Staged immutable source records; activation into the analytics universe requires an adapter integration.",
    }


@app.get("/api/v1/admin/jobs")
def jobs(user=Depends(admin)):
    with db() as s:
        return {
            "items": [
                {
                    "id": j.id,
                    "kind": j.kind,
                    "status": j.status,
                    "attempts": j.attempts,
                    "error": j.error,
                }
                for j in s.scalars(
                    select(Job).order_by(Job.created_at.desc()).limit(100)
                )
            ]
        }


@app.get("/api/v1/broker/status")
def broker():
    return {
        "mode": "read_only_design",
        "connected": False,
        "paper_trading": False,
        "live_execution": False,
        "reason": "BROKER_AGREEMENTS_AND_USER_AUTHORIZATION_REQUIRED",
    }


@app.post("/api/v1/broker/orders")
def trade():
    raise HTTPException(403, "Live trade execution is disabled")


from . import account_routes, provider_routes

app.include_router(account_routes.router(current_user, issue_session, user_json))
app.include_router(provider_routes.router(admin, current_user, require_symbol))


@app.get("/api/v1/internal/jobs")
def scheduled_jobs(request: Request):
    expected = os.getenv("CRON_SECRET", "")
    if not expected or not hmac.compare_digest(
        request.headers.get("authorization", ""), "Bearer " + expected
    ):
        raise HTTPException(403, "Scheduler authorization required")
    with db() as s:
        ids = list(
            s.scalars(
                select(Job.id)
                .where(Job.kind == "upstox_sync", Job.status.in_(["pending", "retry"]))
                .order_by(Job.created_at)
                .limit(2)
            )
        )
    result = []
    for id in ids:
        try:
            result.append(provider_routes.run_ingestion_job(id))
        except ValueError:
            result.append({"job_id": id, "status": "retry_or_dead_letter"})
    from .maintenance import run as maintain

    from .research_pilot import daily_emails

    maintained = maintain()
    email_result = daily_emails()
    with db() as s:
        audit(
            s,
            "scheduler",
            "scheduler.completed",
            {
                "email_status": email_result["status"],
                "emails_sent": email_result["sent"],
            },
        )
    return {"jobs": result, "maintenance": maintained, "briefing_email": email_result}


from . import event_routes

app.include_router(event_routes.router(admin, require_symbol))

from . import grounded_ai

app.include_router(grounded_ai.router(admin, current_user))

from . import release_validation

app.include_router(release_validation.router(admin))

from . import stock_chat

app.include_router(stock_chat.router(current_user))

from . import workspace

app.include_router(workspace.router(current_user))

from . import portfolio_review

app.include_router(portfolio_review.router(current_user, lock_account))

from . import research_library

app.include_router(research_library.router(current_user, lock_account))

from . import pdf_documents

app.include_router(pdf_documents.router(current_user, lock_account))

from . import research_pilot

app.include_router(research_pilot.router(current_user, admin, lock_account))

from . import issuer_filings

app.include_router(issuer_filings.router(current_user, lock_account))

from . import financial_evidence

app.include_router(financial_evidence.router(current_user, lock_account))

from . import commitments, valuation_lab, research_boards

app.include_router(commitments.router(current_user, lock_account))
app.include_router(valuation_lab.router(current_user, lock_account))
app.include_router(research_boards.router(current_user, lock_account))

from . import operating_metrics

app.include_router(operating_metrics.router(current_user, lock_account))
