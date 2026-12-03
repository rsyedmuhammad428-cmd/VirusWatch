"""Administration console endpoints (administrators only).

- Document processing: the explicit RAG catalog (app.rag.catalog), every stored document with its
  processing stage, background ingestion of catalog entries, and the human review gate.
- Ingestion management: recent ingestion runs of every source, with error text (admins only).
- Processing stages: document-ingestion jobs recorded in public.job_runs.

Every route depends on require_admin, which re-checks public.user_roles on each request. Writes use
the backend's service connection; nothing here accepts a role or a user id from the client.

Stages reported are only the ones actually observed: a job is `running`, `succeeded` or `failed`;
a document is `requires_review` (pending), `indexed` (approved, chunks stored), `rejected` or
`superseded`. Intermediate pipeline steps (download, extract, chunk, embed) run inside one call and
are not reported separately, so they are not shown as if they were tracked.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import text

from app.api.deps import get_db, require_admin
from app.core.auth import AuthenticatedUser
from app.core.errors import AppError
from app.core.logging_config import get_logger
from app.db import Database
from app.rag.catalog import INITIAL_SOURCES, sources_for

log = get_logger(__name__)
router = APIRouter(prefix="/admin", tags=["admin"])

Db = Annotated[Database, Depends(get_db)]

DOCUMENT_JOB = "ingest_documents"

_DOCUMENTS = """
select d.id::text as id, d.title, d.publisher, d.source_url, d.document_type, d.authority_level,
       d.country_code, d.disease, d.review_status, d.retrieved_at, d.updated_at,
       (select count(*) from public.document_chunks c where c.document_id = d.id) as chunk_count
  from public.documents d
 order by d.updated_at desc
 limit :limit
"""

_DOCUMENT_STATUS = """
select d.id::text as id, d.source_url, d.review_status,
       (select count(*) from public.document_chunks c where c.document_id = d.id) as chunk_count
  from public.documents d
 where d.id = cast(:document_id as uuid)
"""

_RESTRICTED_SOURCE_URLS = """
select slug, source_url from public.data_sources where access_level = 'restricted'
"""

_SET_REVIEW = """
update public.documents
   set review_status = :review_status, updated_at = now()
 where id = cast(:document_id as uuid)
   and review_status in ('pending', 'approved', 'rejected')
"""

_JOBS = """
select id::text as id, job_name, started_at, completed_at, status, details, error_summary
  from public.job_runs
 where job_name = :job_name
 order by started_at desc
 limit :limit
"""

_JOB_START = """
insert into public.job_runs (job_name, status, details)
values (:job_name, 'running', cast(:details as jsonb))
returning id::text as id
"""

_JOB_FINISH = """
update public.job_runs
   set status = :status, completed_at = now(), details = cast(:details as jsonb),
       error_summary = :error_summary
 where id = cast(:job_id as uuid)
"""

_INGESTION_RUNS = """
select r.id::text as run_id, s.slug as source_slug, s.name as source_name, r.started_at,
       r.completed_at, r.status, r.triggered_by, r.dry_run, r.records_downloaded,
       r.records_inserted, r.records_updated, r.records_rejected, r.error_summary
  from public.ingestion_runs r
  join public.data_sources s on s.id = r.data_source_id
 where (cast(:source as text) is null or s.slug = :source)
 order by r.started_at desc
 limit :limit
"""


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _host(url: str | None) -> str:
    return (urlsplit(url or "").hostname or "").lower().removeprefix("www.")


def document_stage(review_status: str, chunk_count: int) -> str:
    """Processing stage of a stored document, from what the database actually records."""
    if review_status == "pending":
        return "requires_review"
    if review_status == "approved":
        return "indexed" if chunk_count > 0 else "approved_without_chunks"
    return review_status  # rejected | superseded


def restricted_by(source_url: str, restricted: list[tuple[str, str]]) -> str | None:
    """Slug of a restricted data source published from the same host as this document, if any.

    Approved documents are retrievable by the public AI assistant, so approving one from a
    publisher whose data is restricted would publish that publisher's content."""
    host = _host(source_url)
    for slug, url in restricted:
        if host and host == _host(url):
            return slug
    return None


# --- Document processing ---------------------------------------------------------------


@router.get("/documents/catalog", summary="Documents that may be ingested (explicit catalog)")
async def document_catalog(_: Annotated[AuthenticatedUser, Depends(require_admin)], db: Db) -> list[dict[str, Any]]:
    async with db.session(read_only=True) as conn:
        rows = (await conn.execute(text(_DOCUMENTS), {"limit": 500})).mappings().all()
    stored: dict[str, Any] = {}
    for r in rows:  # newest first: keep the current version per URL
        if r["review_status"] != "superseded":
            stored.setdefault(r["source_url"], r)
    out = []
    for spec in INITIAL_SOURCES:
        doc = stored.get(spec.url)
        out.append(
            {
                "slug": spec.slug,
                "title": spec.title,
                "publisher": spec.publisher,
                "url": spec.url,
                "document_type": spec.document_type,
                "authority_level": spec.authority_level,
                "disease": spec.disease,
                "country_code": spec.country_code,
                "document_id": doc["id"] if doc else None,
                "stage": (
                    document_stage(doc["review_status"], int(doc["chunk_count"]))
                    if doc
                    else "not_ingested"
                ),
            }
        )
    return out


@router.get("/documents", summary="Every stored document with its processing stage")
async def list_documents(
    _: Annotated[AuthenticatedUser, Depends(require_admin)], db: Db, limit: Annotated[int, Query(ge=1, le=500)] = 200
) -> list[dict[str, Any]]:
    async with db.session(read_only=True) as conn:
        rows = (await conn.execute(text(_DOCUMENTS), {"limit": limit})).mappings().all()
        restricted = [
            (r["slug"], r["source_url"])
            for r in (await conn.execute(text(_RESTRICTED_SOURCE_URLS))).mappings().all()
        ]
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "publisher": r["publisher"],
            "source_url": r["source_url"],
            "document_type": r["document_type"],
            "authority_level": r["authority_level"],
            "country_code": r["country_code"],
            "disease": r["disease"],
            "review_status": r["review_status"],
            "chunk_count": int(r["chunk_count"]),
            "stage": document_stage(r["review_status"], int(r["chunk_count"])),
            "restricted_source": restricted_by(r["source_url"], restricted),
            "retrieved_at": _iso(r["retrieved_at"]),
            "updated_at": _iso(r["updated_at"]),
        }
        for r in rows
    ]


class IngestDocumentsIn(BaseModel):
    source: str = "all"


class JobAccepted(BaseModel):
    status: str
    job_id: str
    sources: list[str]
    message: str


@router.post(
    "/documents/ingest",
    response_model=JobAccepted,
    status_code=202,
    summary="Download, extract, chunk and embed catalog documents (background job)",
)
async def ingest_documents(
    body: IngestDocumentsIn, request: Request, user: Annotated[AuthenticatedUser, Depends(require_admin)], db: Db
) -> JobAccepted:
    """Runs the RAG pipeline for catalog entries matching `source` ('all', a slug or a publisher
    keyword). New documents are stored as `pending`: the AI assistant cannot use them until an
    administrator approves them. Only catalog URLs can be ingested; arbitrary URLs cannot."""
    specs = list(sources_for(body.source))
    if not specs:
        raise AppError(404, "no_catalog_entry", f"No catalog document matches {body.source!r}.")
    settings = request.app.state.settings
    api_key = settings.gemini_api_key.get_secret_value()
    if not api_key or not settings.gemini_embedding_model:
        raise AppError(
            503,
            "embeddings_not_configured",
            "GEMINI_API_KEY and GEMINI_EMBEDDING_MODEL must be set to embed documents.",
        )
    tasks: dict[str, asyncio.Task[object]] | None = getattr(
        request.app.state, "document_tasks", None
    )
    if tasks is None:
        tasks = request.app.state.document_tasks = {}
    if any(not t.done() for t in tasks.values()):
        raise AppError(409, "job_in_progress", "A document-processing job is already running.")

    slugs = [s.slug for s in specs]
    async with db.session() as conn:
        job_id = (
            await conn.execute(
                text(_JOB_START),
                {
                    "job_name": DOCUMENT_JOB,
                    "details": json.dumps(
                        {"requested_by": str(user.id), "filter": body.source, "sources": slugs}
                    ),
                },
            )
        ).scalar_one()

    async def _run() -> None:
        from app.ai.gemini import GeminiEmbeddingProvider
        from app.rag.downloader import HttpxDownloader
        from app.rag.models import ChunkingConfig
        from app.rag.pipeline import DefaultExtractor, ingest_sources
        from app.rag.sql_repository import SqlRagRepository

        status, error, results = "failed", None, []
        try:
            report = await ingest_sources(
                specs,
                downloader=HttpxDownloader(user_agent=settings.ingestion_user_agent),
                extractor=DefaultExtractor(),
                embedder=GeminiEmbeddingProvider(
                    api_key, settings.gemini_embedding_model, settings.embedding_dimensions
                ),
                repository=SqlRagRepository(db),
                now=datetime.now(UTC),
                chunking_config=ChunkingConfig(
                    target_chars=settings.rag_chunk_target_chars,
                    overlap_chars=settings.rag_chunk_overlap_chars,
                ),
            )
            results = [
                {
                    "slug": r.slug,
                    "status": r.outcome.status if r.outcome else "failed",
                    "chunks_written": r.outcome.chunks_written if r.outcome else 0,
                    "error": (r.error or "")[:300] or None,
                }
                for r in report.results
            ]
            status = "failed" if report.failed and not report.succeeded else "succeeded"
            if report.failed:
                error = f"{report.failed} of {len(specs)} document(s) failed"
        except Exception as exc:  # noqa: BLE001 - the job row must always be closed
            log.exception("document_job_failed")
            error = f"{type(exc).__name__}: {str(exc)[:300]}"
        finally:
            try:
                async with db.session() as conn:
                    await conn.execute(
                        text(_JOB_FINISH),
                        {
                            "job_id": job_id,
                            "status": status,
                            "error_summary": error,
                            "details": json.dumps(
                                {
                                    "requested_by": str(user.id),
                                    "filter": body.source,
                                    "sources": slugs,
                                    "results": results,
                                }
                            ),
                        },
                    )
            except Exception:  # noqa: BLE001
                log.exception("document_job_close_failed")
            tasks.pop(job_id, None)

    tasks[job_id] = asyncio.create_task(_run(), name=f"documents-{job_id}")
    return JobAccepted(
        status="started",
        job_id=job_id,
        sources=slugs,
        message=(
            f"Processing {len(slugs)} catalog document(s). New documents need approval before "
            "the AI assistant can use them."
        ),
    )


class ReviewIn(BaseModel):
    decision: Literal["approved", "rejected", "pending"]


@router.post("/documents/{document_id}/review", summary="Approve or reject a stored document")
async def review_document(
    document_id: UUID, body: ReviewIn, user: Annotated[AuthenticatedUser, Depends(require_admin)], db: Db
) -> dict[str, Any]:
    """Only approved documents are retrievable by the AI assistant (RLS). Superseded versions
    cannot be re-approved, and a document from the host of a restricted data source cannot be
    approved while that source is restricted (it would become public through AI answers)."""
    async with db.session() as conn:
        row = (
            (await conn.execute(text(_DOCUMENT_STATUS), {"document_id": str(document_id)}))
            .mappings()
            .first()
        )
        if row is None:
            raise AppError(404, "not_found", "No such document.")
        if row["review_status"] == "superseded":
            raise AppError(409, "superseded", "A superseded version cannot be reviewed.")
        if body.decision == "approved":
            restricted = [
                (r["slug"], r["source_url"])
                for r in (await conn.execute(text(_RESTRICTED_SOURCE_URLS))).mappings().all()
            ]
            blocked = restricted_by(row["source_url"], restricted)
            if blocked:
                raise AppError(
                    409,
                    "restricted_source",
                    f"This document comes from the publisher of restricted source {blocked!r}. "
                    "Approving it would expose that publisher's content in public AI answers; "
                    "record redistribution permission (access_level = 'public') first.",
                )
            if int(row["chunk_count"]) == 0:
                raise AppError(409, "no_chunks", "This document has no indexed text to approve.")
        await conn.execute(
            text(_SET_REVIEW), {"document_id": str(document_id), "review_status": body.decision}
        )
    log.info(
        "document_reviewed",
        extra={"document_id": str(document_id), "decision": body.decision, "by": str(user.id)},
    )
    return {
        "id": str(document_id),
        "review_status": body.decision,
        "stage": document_stage(body.decision, int(row["chunk_count"])),
    }


@router.get("/jobs", summary="Document-processing jobs (newest first)")
async def list_jobs(
    _: Annotated[AuthenticatedUser, Depends(require_admin)], db: Db, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[dict[str, Any]]:
    async with db.session(read_only=True) as conn:
        rows = (
            await conn.execute(text(_JOBS), {"job_name": DOCUMENT_JOB, "limit": limit})
        ).mappings().all()
    return [
        {
            "id": r["id"],
            "job_name": r["job_name"],
            "status": r["status"],
            "started_at": _iso(r["started_at"]),
            "completed_at": _iso(r["completed_at"]),
            "details": r["details"],
            "error_summary": r["error_summary"],
        }
        for r in rows
    ]


# --- Ingestion management --------------------------------------------------------------


@router.get("/ingestion-runs", summary="Recent ingestion runs of every source, with errors")
async def ingestion_runs(
    _: Annotated[AuthenticatedUser, Depends(require_admin)],
    db: Db,
    source: Annotated[str | None, Query(pattern=r"^[a-z0-9_]{1,64}$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    async with db.session(read_only=True) as conn:
        rows = (
            await conn.execute(text(_INGESTION_RUNS), {"source": source, "limit": limit})
        ).mappings().all()
    return [{k: _iso(v) for k, v in r.items()} for r in rows]
