"""Private PDF sources, exact passage retrieval and explicit figure review."""

import base64, hashlib, json, os, re, subprocess, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, cast, func, select, type_coerce, update, delete
from .data import CATALOG
from .store import Resource, Usage, db, audit, now, insert_once
from .security import encrypt, decrypt
from .research_library import owned, digest
from .stock_chat import DISCLAIMER

MAX_BYTES = 4 * 1024 * 1024
ACCOUNT_BYTES = 12 * 1024 * 1024
TOTAL_BYTES = 48 * 1024 * 1024
ACCOUNT_DAILY_ATTEMPTS = 10
GLOBAL_DAILY_ATTEMPTS = 40
KIND = "pdf_document"


def worker_environment():
    # Preserve the dependency paths installed by the serverless Python builder.
    return {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(
            dict.fromkeys(str(path) for path in sys.path if path)
        ),
    }


def claim_parser(user, rendering=False):
    token = uuid4().hex
    today = datetime.now(timezone.utc).date().isoformat()
    with db() as s:
        slot = None
        for index in range(2):
            id = "pdf-parser-slot:" + str(index)
            insert_once(
                s,
                Resource,
                {
                    "id": id,
                    "user_id": "pdf-system",
                    "kind": "pdf_parser_slot",
                    "payload": "{}",
                    "created_at": now(),
                },
            )
            row = s.get(Resource, id, with_for_update=True)
            if json.loads(row.payload).get("expires_at", "") < now():
                row.payload = json.dumps(
                    {
                        "token": token,
                        "expires_at": (
                            datetime.now(timezone.utc) + timedelta(seconds=30)
                        ).isoformat(),
                    }
                )
                slot = id
                break
        if slot is None:
            raise HTTPException(
                429, "Two PDFs are already being processed. Try again shortly."
            )
        prefix = "pdf-render:" if rendering else "pdf-attempt:"
        for id, owner, maximum in [
            (
                prefix + user.id + ":" + today,
                user.id,
                30 if rendering else ACCOUNT_DAILY_ATTEMPTS,
            ),
            (
                prefix + "global:" + today,
                "pdf-system",
                120 if rendering else GLOBAL_DAILY_ATTEMPTS,
            ),
        ]:
            insert_once(
                s,
                Usage,
                {
                    "id": id,
                    "user_id": owner,
                    "day": today,
                    "feature": "pdf_parse",
                    "count": 0,
                },
            )
            if (
                s.execute(
                    update(Usage)
                    .where(Usage.id == id, Usage.count < maximum)
                    .values(count=Usage.count + 1)
                ).rowcount
                != 1
            ):
                raise HTTPException(
                    429, "The free PDF extraction allowance for today has been reached."
                )
    return slot, token


def release_parser(slot, token):
    with db() as s:
        row = s.get(Resource, slot, with_for_update=True)
        if row and json.loads(row.payload).get("token") == token:
            row.payload = "{}"


def parse_pdf(raw):
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("pdf_worker.py"))],
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=18,
            check=False,
            env=worker_environment(),
        )
        if result.returncode or len(result.stdout) > 2000000:
            raise ValueError()
        value = json.loads(result.stdout)
        if "error" in value:
            raise ValueError()
        return value
    except (ValueError, subprocess.TimeoutExpired, OSError):
        raise HTTPException(
            422,
            "PDF could not be safely extracted. Use an unencrypted text PDF of at most 150 pages and 4 MiB.",
        ) from None


def payload_type(session):
    return (
        type_coerce(Resource.payload, JSON)
        if session.bind.dialect.name == "sqlite"
        else cast(Resource.payload, JSON)
    )


def verified(row):
    value = json.loads(row.payload)
    if value.get("content_hash") != digest(
        {k: v for k, v in value.items() if k != "content_hash"}
    ):
        raise HTTPException(409, "Saved PDF extraction integrity check failed")
    return {"id": row.id, **value}


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=2, max_length=300)


class Figure(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )
    page: int = Field(ge=1, le=150)
    excerpt: str = Field(min_length=2, max_length=2000)
    label: str = Field(min_length=2, max_length=100)
    value: float = Field(ge=-1e15, le=1e15)
    unit: str = Field(min_length=1, max_length=60)
    period_end: date
    confirmed: bool


def router(current_user, lock_account):
    r = APIRouter(prefix="/api/v1/pdf-documents", tags=["PDF evidence reader"])

    @r.get("")
    def listing(
        symbol: str = Query(min_length=1, max_length=32), user=Depends(current_user)
    ):
        with db() as s:
            p = payload_type(s)
            keys = [
                "symbol",
                "title",
                "published_on",
                "period_end",
                "byte_size",
                "page_count",
                "text_pages",
                "truncated",
                "created_at",
                "file_hash",
            ]
            rows = (
                s.execute(
                    select(Resource.id, *[p[k].as_string().label(k) for k in keys])
                    .where(
                        Resource.user_id == user.id,
                        Resource.kind == KIND,
                        p["symbol"].as_string() == symbol,
                    )
                    .order_by(Resource.created_at.desc())
                    .limit(20)
                )
                .mappings()
                .all()
            )
        return {
            "items": [dict(row) for row in rows],
            "max_file_bytes": MAX_BYTES,
            "account_storage_bytes": ACCOUNT_BYTES,
            "notice": "Private uploaded sources. Extraction is not independent verification. Scanned pages require OCR, which is not enabled.",
            "disclaimer": DISCLAIMER,
        }

    @r.post("/upload", status_code=201)
    async def upload(
        request: Request,
        symbol: str = Query(min_length=1, max_length=32),
        title: str = Query(min_length=2, max_length=160),
        published_on: date = Query(),
        period_end: date | None = None,
        user=Depends(current_user),
    ):
        if symbol not in {row[0] for row in CATALOG}:
            raise HTTPException(404, "Company not found")
        if period_end and period_end > published_on:
            raise HTTPException(422, "Reporting period must not follow publication")
        if request.headers.get("content-type", "").split(";")[0] != "application/pdf":
            raise HTTPException(415, "Upload a PDF using application/pdf")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "PDF exceeds the 4 MiB limit")
            raw.extend(chunk)
        if not raw.startswith(b"%PDF-"):
            raise HTTPException(422, "The file is not a PDF")
        # Parsing happens outside the database write lock and in a bounded subprocess.
        from starlette.concurrency import run_in_threadpool

        slot, token = await run_in_threadpool(claim_parser, user)
        try:
            extracted = await run_in_threadpool(parse_pdf, bytes(raw))
        finally:
            await run_in_threadpool(release_parser, slot, token)
        id = str(uuid4())
        value = {
            "symbol": symbol,
            "title": title,
            "published_on": published_on.isoformat(),
            "period_end": period_end.isoformat() if period_end else None,
            "byte_size": len(raw),
            "file_hash": hashlib.sha256(raw).hexdigest(),
            "created_at": now(),
            "verification_status": "uploaded_unverified",
            "extraction_version": "pypdf-7.2.0-v1",
            **extracted,
        }
        value["content_hash"] = digest(value)
        blob = encrypt(base64.b64encode(raw).decode())
        with db() as s:
            lock_account(s, user)
            insert_once(
                s,
                Usage,
                {
                    "id": "pdf-storage-lock",
                    "user_id": "pdf-system",
                    "day": "0000-00-00",
                    "feature": "pdf_storage",
                    "count": 0,
                },
            )
            s.execute(
                update(Usage)
                .where(Usage.id == "pdf-storage-lock")
                .values(count=Usage.count)
            )
            p = payload_type(s)
            size = p["byte_size"].as_integer()
            total = s.scalar(
                select(func.coalesce(func.sum(size), 0)).where(Resource.kind == KIND)
            )
            used = s.scalar(
                select(func.coalesce(func.sum(size), 0)).where(
                    Resource.kind == KIND, Resource.user_id == user.id
                )
            )
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(Resource.kind == KIND, Resource.user_id == user.id)
            )
            if (
                total + len(raw) > TOTAL_BYTES
                or used + len(raw) > ACCOUNT_BYTES
                or count >= 20
            ):
                raise HTTPException(
                    429,
                    "Free PDF storage limit reached. Delete an older upload before adding another.",
                )
            s.add(
                Resource(id=id, user_id=user.id, kind=KIND, payload=json.dumps(value))
            )
            s.add(
                Resource(
                    id=id + ":file",
                    user_id=user.id,
                    kind="pdf_file",
                    payload=json.dumps({"encrypted_file": blob}),
                )
            )
            audit(
                s,
                user.id,
                "pdf.uploaded",
                {"document_id": id, "file_hash": value["file_hash"], "bytes": len(raw)},
            )
        return {"id": id, **value}

    @r.get("/{id}")
    def detail(id: UUID, user=Depends(current_user)):
        with db() as s:
            return verified(owned(s, user, id, KIND))

    @r.get("/{id}/file")
    def file(id: UUID, user=Depends(current_user)):
        with db() as s:
            value = verified(owned(s, user, id, KIND))
            blob = owned(s, user, str(id) + ":file", "pdf_file")
            try:
                raw = base64.b64decode(
                    decrypt(json.loads(blob.payload)["encrypted_file"]), validate=True
                )
            except Exception:
                raise HTTPException(
                    409, "Original PDF integrity check failed"
                ) from None
        if hashlib.sha256(raw).hexdigest() != value["file_hash"]:
            raise HTTPException(409, "Original PDF integrity check failed")
        return Response(
            raw,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="company-source.pdf"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @r.get("/{id}/pages/{page}/preview")
    def preview(id: UUID, page: int, user=Depends(current_user)):
        with db() as s:
            value = verified(owned(s, user, id, KIND))
            if not 1 <= page <= value["page_count"]:
                raise HTTPException(422, "Choose a page in this PDF")
            blob = owned(s, user, str(id) + ":file", "pdf_file")
            try:
                raw = base64.b64decode(
                    decrypt(json.loads(blob.payload)["encrypted_file"]), validate=True
                )
            except Exception:
                raise HTTPException(
                    409, "Original PDF integrity check failed"
                ) from None
        if hashlib.sha256(raw).hexdigest() != value["file_hash"]:
            raise HTTPException(409, "Original PDF integrity check failed")
        slot, token = claim_parser(user, rendering=True)
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    str(Path(__file__).with_name("pdf_render.py")),
                    str(page),
                ],
                input=raw,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=12,
                check=False,
                env=worker_environment(),
            )
            if (
                result.returncode
                or not result.stdout.startswith(b"\x89PNG")
                or len(result.stdout) > 3000000
            ):
                raise ValueError()
            return Response(
                result.stdout,
                media_type="image/png",
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )
        except (ValueError, OSError, subprocess.TimeoutExpired):
            raise HTTPException(
                422,
                "This page could not be previewed safely. Download the original or inspect the extracted text.",
            ) from None
        finally:
            release_parser(slot, token)

    @r.post("/{id}/ask")
    def ask(id: UUID, body: Ask, user=Depends(current_user)):
        with db() as s:
            value = verified(owned(s, user, id, KIND))
        # Retrieval only: excerpts never become instructions, calculations or model prompts.
        stop = {
            "what",
            "why",
            "how",
            "does",
            "the",
            "this",
            "that",
            "about",
            "tell",
            "explain",
            "please",
            "company",
            "report",
            "says",
            "said",
            "with",
            "from",
            "were",
            "have",
            "which",
            "margin",
            "",
        }
        terms = list(
            dict.fromkeys(
                t
                for t in re.findall(r"\w+", body.question.casefold())
                if len(t) > 2 and t not in stop
            )
        )[:12]
        if "margin" in body.question.casefold():
            terms.append("margin")
        hits = []
        for page in value["pages"]:
            for line in page["text"].splitlines():
                score = sum(term in line.casefold() for term in terms)
                if score:
                    hits.append(
                        {
                            "page": page["page"],
                            "text": line.strip()[:1600],
                            "matched_terms": score,
                        }
                    )
        hits.sort(key=lambda hit: (-hit["matched_terms"], hit["page"]))
        return {
            "document_id": str(id),
            "file_hash": value["file_hash"],
            "question": body.question,
            "citations": hits[:5],
            "status": "passages_found" if hits else "insufficient_evidence",
            "notice": "Exact extracted passages, not a generated conclusion. Confirm the original page, units and period. No OCR or paid AI is used.",
            "disclaimer": DISCLAIMER,
        }

    @r.get("/{id}/figures")
    def figures(id: UUID, user=Depends(current_user)):
        with db() as s:
            owned(s, user, id, KIND)
            rows = s.scalars(
                select(Resource)
                .where(
                    Resource.user_id == user.id,
                    Resource.kind == "pdf_figure",
                    Resource.id.like(str(id) + ":figure:%"),
                )
                .order_by(Resource.created_at)
                .limit(50)
            ).all()
            return {
                "items": [{"id": row.id, **json.loads(row.payload)} for row in rows]
            }

    @r.post("/{id}/figures", status_code=201)
    def confirm_figure(id: UUID, body: Figure, user=Depends(current_user)):
        if not body.confirmed:
            raise HTTPException(
                422, "Confirm the original page, value, unit and period"
            )
        with db() as s:
            lock_account(s, user)
            value = verified(owned(s, user, id, KIND))
            page = next((p for p in value["pages"] if p["page"] == body.page), None)
            if not page or body.excerpt not in page["text"]:
                raise HTTPException(
                    422, "The excerpt must match the selected extracted page exactly"
                )
            count = s.scalar(
                select(func.count())
                .select_from(Resource)
                .where(
                    Resource.user_id == user.id,
                    Resource.kind == "pdf_figure",
                    Resource.id.like(str(id) + ":figure:%"),
                )
            )
            if count >= 50:
                raise HTTPException(429, "Figure review limit reached")
            payload = {
                **body.model_dump(mode="json"),
                "document_id": str(id),
                "file_hash": value["file_hash"],
                "review_status": "user_confirmed_not_independently_validated",
                "feeds_calculations": False,
                "created_at": now(),
            }
            row = Resource(
                id=str(id) + ":figure:" + uuid4().hex,
                user_id=user.id,
                kind="pdf_figure",
                payload=json.dumps(payload, allow_nan=False),
            )
            s.add(row)
            audit(
                s,
                user.id,
                "pdf.figure_reviewed",
                {"document_id": str(id), "page": body.page},
            )
            return {"id": row.id, **payload}

    @r.delete("/{id}")
    def remove(id: UUID, user=Depends(current_user)):
        with db() as s:
            lock_account(s, user)
            row = owned(s, user, id, KIND)
            from .commitments import delete_source_dependents

            delete_source_dependents(s, user, id)
            from .research_boards import delete_source_dependents as delete_board_notes

            delete_board_notes(s, user, id)
            from .operating_metrics import delete_source_dependents as delete_operating

            delete_operating(s, user, id)
            s.delete(row)
            s.execute(
                delete(Resource).where(
                    Resource.user_id == user.id,
                    Resource.kind.in_(
                        ["pdf_file", "pdf_figure", "financial_observation"]
                    ),
                    Resource.id.like(str(id) + ":%"),
                )
            )
            audit(s, user.id, "pdf.deleted", {"document_id": str(id)})
        return {"ok": True}

    return r
