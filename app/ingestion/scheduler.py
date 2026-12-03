"""Scheduled and manual source refreshes.

Every fetch goes through app.ingestion.runner.run_ingestion, so scheduled, manual and CLI runs
share the same guarantees: checksum-based skip of unchanged downloads, upsert by natural key (no
duplicate observations), one live run per source, and nothing persisted on failure.

This module only decides WHEN to run and records WHEN to run next:

  * only enabled sources with a remote connector and a fetch interval are ever scheduled;
  * a source is claimed (its next_fetch_at pushed forward) before it is fetched, so several
    workers -- API processes, a cron-driven CLI -- can run the scheduler without double fetches;
  * after each run the next check is set from app.ingestion.scheduling.next_check (normal
    interval on success/unchanged, exponential backoff on failure).

Runs can be driven three ways, all equivalent: the in-process loop started with the API when
INGESTION_SCHEDULER_ENABLED=true, `python -m app.cli scheduler` (long-running worker) or
`python -m app.cli ingest-due` (one pass, for an external cron).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Protocol
from uuid import UUID

from app.config import Settings
from app.db import Database
from app.ingestion.connectors import available_sources, fetch_mode, get_connector
from app.ingestion.countries import resolve_countries
from app.ingestion.errors import IngestionError
from app.ingestion.models import IngestRequest, RunStatus, RunSummary
from app.ingestion.scheduling import next_check

log = logging.getLogger(__name__)

#: Incremental runs re-read the current and previous ISO year (late reports and revisions).
LOOKBACK_YEARS = 1

RunSource = Callable[[str, str], Awaitable[RunSummary]]  # (slug, triggered_by) -> summary
AfterChanges = Callable[[], Awaitable[object]]  # e.g. re-run the statistical analysis


def changed_data(summary: RunSummary) -> bool:
    """True when a real (non-dry) run wrote new or revised observations."""
    return (
        not summary.dry_run
        and summary.status in (RunStatus.SUCCEEDED, RunStatus.PARTIAL)
        and (summary.observations_inserted + summary.observations_updated) > 0
    )


@dataclass(frozen=True)
class SourceSchedule:
    id: UUID
    slug: str
    interval_minutes: int | None
    consecutive_failures: int


class ScheduleRepository(Protocol):
    async def claim_due(self, slugs: list[str]) -> list[SourceSchedule]: ...

    async def get_schedule(self, slug: str) -> SourceSchedule | None: ...

    async def record_outcome(
        self, source_id: UUID, *, delay: timedelta | None, consecutive_failures: int
    ) -> None: ...


def schedulable_slugs() -> list[str]:
    """Sources whose connector downloads from the publisher (never local-file connectors)."""
    return [slug for slug in available_sources() if fetch_mode(slug) == "remote"]


class SourceScheduler:
    def __init__(
        self,
        repo: ScheduleRepository,
        run_source: RunSource,
        *,
        after_changes: AfterChanges | None = None,
    ) -> None:
        self._repo = repo
        self._run_source = run_source
        self._after_changes = after_changes

    async def run_due(self) -> list[RunSummary]:
        """One pass: claim every due source and refresh each in turn (sequentially, to keep the
        load on publishers minimal). One source failing never stops the others."""
        due = await self._repo.claim_due(schedulable_slugs())
        summaries: list[RunSummary] = []
        for source in due:
            summary = await self._run_and_reschedule(source, "scheduled")
            if summary is not None:
                summaries.append(summary)
        await self._follow_up(summaries)
        return summaries

    async def _follow_up(self, summaries: list[RunSummary]) -> None:
        """Once per pass, after any run changed data (so results never describe stale inputs).
        A failure here is logged and never undoes or blocks ingestion."""
        if self._after_changes is None or not any(changed_data(s) for s in summaries):
            return
        try:
            await self._after_changes()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("post_ingestion_analysis_failed")

    async def refresh(self, slug: str) -> RunSummary:
        """Manual refresh, regardless of `enabled` or the schedule. Resets the schedule so the
        next automatic check is one full interval after this one."""
        schedule = await self._repo.get_schedule(slug)
        if schedule is None:
            raise IngestionError(f"Source {slug!r} is not registered.")
        summary = await self._run_and_reschedule(schedule, "manual")
        if summary is None:
            raise IngestionError(f"Refresh of {slug!r} failed unexpectedly; see the server log.")
        await self._follow_up([summary])
        return summary

    async def _run_and_reschedule(
        self, source: SourceSchedule, triggered_by: str
    ) -> RunSummary | None:
        summary: RunSummary | None = None
        try:
            summary = await self._run_source(source.slug, triggered_by)
            status = summary.status
        except asyncio.CancelledError:
            raise
        except Exception:
            # run_ingestion records its own failures; this catches failures before a run row
            # exists (e.g. connector construction), which must still back off.
            log.exception("source_refresh_crashed", extra={"source": source.slug})
            status = RunStatus.FAILED

        if summary is not None and summary.dry_run:
            return summary
        if status is RunStatus.SKIPPED_ALREADY_RUNNING and triggered_by == "manual":
            return summary  # someone else's run is in progress; leave its schedule alone

        if source.interval_minutes:
            delay, failures = next_check(
                status,
                interval=timedelta(minutes=source.interval_minutes),
                failures_before=source.consecutive_failures,
            )
        else:  # never scheduled: only track failures
            delay = None
            failures = source.consecutive_failures + 1 if status is RunStatus.FAILED else 0
        await self._repo.record_outcome(source.id, delay=delay, consecutive_failures=failures)
        log.info(
            "source_rescheduled",
            extra={
                "source": source.slug,
                "status": status.value,
                "next_check_in_s": delay.total_seconds() if delay else None,
                "consecutive_failures": failures,
            },
        )
        return summary

    async def run_forever(self, *, tick_seconds: float, stop: asyncio.Event) -> None:
        """Poll for due sources every `tick_seconds` until `stop` is set."""
        while not stop.is_set():
            try:
                await self.run_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                # e.g. the database is briefly unreachable: log and try again next tick.
                log.exception("scheduler_tick_failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=tick_seconds)
            except TimeoutError:
                pass


# --- Production wiring ---------------------------------------------------------------------


def default_request(settings: Settings, triggered_by: str, *, today: date) -> IngestRequest:
    return IngestRequest(
        countries=resolve_countries(settings.ingestion_default_countries.split(",")),
        since_year=today.isocalendar().year - LOOKBACK_YEARS,
        triggered_by=triggered_by,  # type: ignore[arg-type]
    )


def make_source_runner(db: Database, settings: Settings) -> RunSource:
    """The production RunSource: real connector, real HTTP, real repository."""

    async def run_source(slug: str, triggered_by: str) -> RunSummary:
        from app.ingestion.http import RetryPolicy
        from app.ingestion.httpx_fetcher import HttpxFetcher
        from app.ingestion.runner import RunnerConfig, run_ingestion
        from app.ingestion.sql_repository import SqlIngestionRepository

        connector = get_connector(
            slug,
            retry_policy=RetryPolicy(max_attempts=settings.ingestion_max_attempts),
            max_bytes=settings.ingestion_max_download_mb * 1024 * 1024,
            timeout_seconds=settings.ingestion_timeout_seconds,
        )
        request = default_request(settings, triggered_by, today=datetime.now(UTC).date())
        async with HttpxFetcher(user_agent=settings.ingestion_user_agent) as fetcher:
            return await run_ingestion(
                connector,
                SqlIngestionRepository(db),
                fetcher,
                request,
                RunnerConfig(max_reject_fraction=settings.ingestion_max_reject_fraction),
            )

    return run_source


def build_scheduler(db: Database, settings: Settings) -> SourceScheduler:
    from app.ingestion.sql_repository import SqlScheduleRepository

    return SourceScheduler(
        SqlScheduleRepository(db),
        make_source_runner(db, settings),
        after_changes=make_analysis_runner(db),
    )


def make_analysis_runner(db: Database) -> AfterChanges:
    """Re-run the stored statistical analysis (same as `python -m app.cli analyze`)."""

    async def run() -> object:
        from app.analysis.models import AnalysisConfig
        from app.analysis.service import run_analysis
        from app.analysis.sql_repository import SqlAnalysisRepository

        summary = await run_analysis(
            SqlAnalysisRepository(db), AnalysisConfig(), datetime.now(UTC).date(), dry_run=False
        )
        log.info(
            "post_ingestion_analysis_finished",
            extra={"results_inserted": summary.results_inserted},
        )
        return summary

    return run
