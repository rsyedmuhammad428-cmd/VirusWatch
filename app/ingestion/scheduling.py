"""Pure scheduling and freshness rules (no I/O), shared by the scheduler, the CLI and the API.

Two separate clocks are involved and must never be confused:

  * the FETCH clock: when we last checked the publisher, and when we will check again;
  * the REPORTING clock: the newest reporting period the publisher has actually released.

Freshness is judged on the reporting clock only. A source we checked five minutes ago whose
newest data is for a week that ended a month ago is "stale", not "fresh": the UI must show the
real reporting date, never the time of our last download dressed up as an update date.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from app.ingestion.models import RunStatus

ReportingFrequency = Literal["daily", "weekly", "monthly", "irregular", "static"]
Freshness = Literal["fresh", "delayed", "stale", "no_data", "static", "unknown"]
Acquisition = Literal["automatic", "manual_upload", "not_connected", "static"]

#: First retry after a failure; doubles per consecutive failure, capped at the normal interval.
RETRY_BASE = timedelta(minutes=15)

#: How old the newest reporting period may be before a source counts as delayed. It is the
#: publisher's period plus its usual release lag (weekly surveillance is typically published
#: one to two weeks after the week ends). Twice this is "stale".
EXPECTED_MAX_AGE: dict[str, timedelta] = {
    "daily": timedelta(days=3),
    "weekly": timedelta(days=14),
    "monthly": timedelta(days=62),
}


def next_check(
    status: RunStatus, *, interval: timedelta, failures_before: int
) -> tuple[timedelta, int]:
    """(delay until the next check, consecutive failures after this run).

    Failures retry sooner than the normal interval but back off exponentially (15 min, 30 min,
    1 h, ...) so an outage or a rate limit is not hammered. Retry-After from the publisher is
    already honoured inside a single run by app.ingestion.http.fetch_with_retries."""
    if status is RunStatus.FAILED:
        failures = failures_before + 1
        backoff = RETRY_BASE * (2 ** min(failures - 1, 16))
        return min(backoff, interval), failures
    if status is RunStatus.SKIPPED_ALREADY_RUNNING:
        return min(RETRY_BASE, interval), failures_before
    # succeeded / partial / skipped_unchanged: the source answered; resume the normal cadence.
    return interval, 0


def classify_freshness(
    frequency: str | None, latest_period_end: date | None, today: date
) -> Freshness:
    """Freshness of the newest REPORTING PERIOD held, relative to the publisher's cadence."""
    if frequency == "static":
        return "static"
    if latest_period_end is None:
        return "no_data"
    allowed = EXPECTED_MAX_AGE.get(frequency or "")
    if allowed is None:
        return "unknown"  # cadence not verified or irregular: do not pretend to know
    age = today - latest_period_end
    if age <= allowed:
        return "fresh"
    if age <= allowed * 2:
        return "delayed"
    return "stale"


def acquisition(
    *, fetch_mode: str | None, frequency: str | None
) -> Acquisition:
    """How data reaches VirusWatch for one source."""
    if frequency == "static":
        return "static"
    if fetch_mode == "remote":
        return "automatic"
    if fetch_mode == "local_files":
        return "manual_upload"
    return "not_connected"


_SEVERITY: dict[str, int] = {"stale": 3, "delayed": 2, "no_data": 1, "fresh": 0}


def overall_freshness(statuses: list[str]) -> str:
    """Worst freshness among connected sources; 'unknown' when there is nothing to judge."""
    judged = [s for s in statuses if s in _SEVERITY]
    if not judged:
        return "unknown"
    return max(judged, key=lambda s: _SEVERITY[s])
