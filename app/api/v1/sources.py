"""Data-source metadata and ingestion status."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

import asyncio
import logging

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.deps import get_db, public_conn, require_admin, service_conn
from app.api.v1.common import fetch
from app.core.auth import AuthenticatedUser
from app.core.errors import AppError
from app.db import Database
from app.ingestion.connectors import fetch_mode
from app.surveillance import queries, service
from app.surveillance import schemas as s

log = logging.getLogger(__name__)
router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=s.SourcesResponse, summary="Registered data sources")
async def list_sources(conn: Annotated[AsyncConnection, Depends(public_conn)]) -> s.SourcesResponse:
    """Publisher, URL, update cadence and whether the source's terms have been reviewed."""
    return service.build_sources(await fetch(conn, queries.SOURCES, {}), datetime.now(UTC))


@router.get("/status", response_model=s.SourceStatusResponse, summary="Data freshness per source")
async def source_status(
    conn: Annotated[AsyncConnection, Depends(service_conn)],
) -> s.SourceStatusResponse:
    """Last successful run and newest reporting period per source. Error text is not exposed."""
    return service.build_source_status(
        await fetch(conn, queries.SOURCE_STATUS, {}), datetime.now(UTC)
    )


@router.get("/{source_id}/runs", response_model=s.RunsResponse, summary="Ingestion runs (admin)")
async def source_runs(
    source_id: UUID,
    _: Annotated[AuthenticatedUser, Depends(require_admin)],
    conn: Annotated[AsyncConnection, Depends(service_conn)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> s.RunsResponse:
    rows = await fetch(conn, queries.SOURCE_RUNS, {"source_id": str(source_id), "limit": limit})
    return service.build_runs(rows, datetime.now(UTC))


class RefreshAccepted(BaseModel):
    status: str
    source: str
    acquisition: str
    message: str


@router.post(
    "/{slug}/refresh",
    response_model=RefreshAccepted,
    status_code=202,
    summary="Fetch the latest data for one source now (admin)",
)
async def refresh_source(
    slug: str,
    request: Request,
    _: Annotated[AuthenticatedUser, Depends(require_admin)],
    db: Annotated[Database, Depends(get_db)],
) -> RefreshAccepted:
    """Starts a refresh in the background and returns immediately. Progress and outcome appear
    in /sources/status and /sources/{id}/runs. Unchanged downloads are skipped and re-ingested
    rows are upserted, so refreshing repeatedly never duplicates data."""
    mode = fetch_mode(slug)
    if mode is None:
        raise AppError(404, "no_connector", f"No connector is implemented for source {slug!r}.")

    tasks: dict[str, asyncio.Task[object]] = request.app.state.refresh_tasks
    running = tasks.get(slug)
    if running is not None and not running.done():
        raise AppError(409, "refresh_in_progress", f"A refresh of {slug!r} is already running.")

    from app.ingestion.scheduler import build_scheduler

    scheduler = build_scheduler(db, request.app.state.settings)

    async def _run() -> object:
        try:
            summary = await scheduler.refresh(slug)
            log.info("manual_refresh_finished", extra={"source": slug, "status": summary.status})
            return summary
        except Exception:
            log.exception("manual_refresh_failed", extra={"source": slug})
            return None
        finally:
            tasks.pop(slug, None)

    tasks[slug] = asyncio.create_task(_run(), name=f"refresh-{slug}")
    message = (
        "Downloading the latest data from the publisher."
        if mode == "remote"
        else "Re-reading the files placed on the server; this source has no endpoint to download from."
    )
    return RefreshAccepted(
        status="started",
        source=slug,
        acquisition="automatic" if mode == "remote" else "manual_upload",
        message=message,
    )
