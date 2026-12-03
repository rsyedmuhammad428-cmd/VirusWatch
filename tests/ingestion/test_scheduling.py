"""Scheduling policy, freshness rules and the scheduler loop (no network, no database)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date, timedelta
from uuid import UUID, uuid4

import pytest

from app.ingestion.errors import IngestionError
from app.ingestion.models import RunStatus, RunSummary
from app.ingestion.scheduler import SourceSchedule, SourceScheduler, schedulable_slugs
from app.ingestion.scheduling import (
    RETRY_BASE,
    acquisition,
    classify_freshness,
    next_check,
    overall_freshness,
)

TWELVE_HOURS = timedelta(hours=12)


def run(coro):
    return asyncio.run(coro)


class TestNextCheck:
    @pytest.mark.parametrize(
        "status", [RunStatus.SUCCEEDED, RunStatus.PARTIAL, RunStatus.SKIPPED_UNCHANGED]
    )
    def test_source_answered_resumes_normal_interval_and_resets_failures(self, status):
        assert next_check(status, interval=TWELVE_HOURS, failures_before=3) == (TWELVE_HOURS, 0)

    def test_failures_back_off_exponentially(self):
        delays = []
        failures = 0
        for _ in range(4):
            delay, failures = next_check(
                RunStatus.FAILED, interval=TWELVE_HOURS, failures_before=failures
            )
            delays.append(delay)
        assert delays == [RETRY_BASE, RETRY_BASE * 2, RETRY_BASE * 4, RETRY_BASE * 8]
        assert failures == 4

    def test_backoff_never_exceeds_the_normal_interval(self):
        delay, failures = next_check(RunStatus.FAILED, interval=TWELVE_HOURS, failures_before=50)
        assert delay == TWELVE_HOURS
        assert failures == 51

    def test_already_running_retries_soon_without_counting_a_failure(self):
        assert next_check(
            RunStatus.SKIPPED_ALREADY_RUNNING, interval=TWELVE_HOURS, failures_before=2
        ) == (RETRY_BASE, 2)


class TestFreshness:
    TODAY = date(2026, 11, 13)

    @pytest.mark.parametrize(
        ("latest", "expected"),
        [
            (date(2026, 11, 8), "fresh"),  # WHO FluNet on 2026-11-13: week ending 8 Nov
            (date(2026, 10, 30), "fresh"),  # exactly 14 days
            (date(2026, 10, 17), "delayed"),  # CDC FluView files: 27 days old
            (date(2026, 10, 1), "stale"),
        ],
    )
    def test_weekly_source_judged_on_reporting_period(self, latest, expected):
        assert classify_freshness("weekly", latest, self.TODAY) == expected

    def test_no_data_is_reported_as_such(self):
        assert classify_freshness("weekly", None, self.TODAY) == "no_data"

    def test_static_dataset_is_never_called_stale(self):
        assert classify_freshness("static", date(2020, 1, 1), self.TODAY) == "static"

    @pytest.mark.parametrize("frequency", [None, "irregular"])
    def test_unverified_cadence_is_unknown_not_fresh(self, frequency):
        assert classify_freshness(frequency, self.TODAY, self.TODAY) == "unknown"

    def test_overall_is_the_worst_connected_source(self):
        assert overall_freshness(["fresh", "delayed", "static"]) == "delayed"
        assert overall_freshness(["fresh", "stale", "no_data"]) == "stale"
        assert overall_freshness(["static", "unknown"]) == "unknown"
        assert overall_freshness([]) == "unknown"


class TestAcquisition:
    def test_modes(self):
        assert acquisition(fetch_mode="remote", frequency="weekly") == "automatic"
        assert acquisition(fetch_mode="local_files", frequency="weekly") == "manual_upload"
        assert acquisition(fetch_mode=None, frequency="weekly") == "not_connected"
        assert acquisition(fetch_mode="remote", frequency="static") == "static"

    def test_only_remote_connectors_are_ever_scheduled(self):
        slugs = schedulable_slugs()
        assert "who_flunet" in slugs
        assert "pk_nih_weekly_bulletin" in slugs
        assert "cdc_fluview" not in slugs  # reads hand-downloaded files


# --- scheduler loop ---------------------------------------------------------------------------


@dataclass
class FakeScheduleRepo:
    due: list[SourceSchedule] = field(default_factory=list)
    schedules: dict[str, SourceSchedule] = field(default_factory=dict)
    claimed_with: list[list[str]] = field(default_factory=list)
    outcomes: dict[UUID, tuple[timedelta | None, int]] = field(default_factory=dict)

    async def claim_due(self, slugs: list[str]) -> list[SourceSchedule]:
        self.claimed_with.append(slugs)
        due, self.due = [d for d in self.due if d.slug in slugs], []
        return due

    async def get_schedule(self, slug: str) -> SourceSchedule | None:
        return self.schedules.get(slug)

    async def record_outcome(
        self, source_id: UUID, *, delay: timedelta | None, consecutive_failures: int
    ) -> None:
        self.outcomes[source_id] = (delay, consecutive_failures)


def schedule(slug: str, *, interval: int | None = 720, failures: int = 0) -> SourceSchedule:
    return SourceSchedule(uuid4(), slug, interval, failures)


def summary(slug: str, status: RunStatus, *, dry_run: bool = False) -> RunSummary:
    return RunSummary(status, uuid4(), slug, dry_run)


class ScriptedRunner:
    def __init__(self, results: dict[str, RunStatus | BaseException]) -> None:
        self.results = results
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, slug: str, triggered_by: str) -> RunSummary:
        self.calls.append((slug, triggered_by))
        result = self.results[slug]
        if isinstance(result, BaseException):
            raise result
        return summary(slug, result)


class TestSourceScheduler:
    def test_claims_only_schedulable_sources_and_runs_them_as_scheduled(self):
        flunet = schedule("who_flunet")
        repo = FakeScheduleRepo(due=[flunet])
        runner = ScriptedRunner({"who_flunet": RunStatus.SUCCEEDED})
        results = run(SourceScheduler(repo, runner).run_due())

        assert repo.claimed_with == [schedulable_slugs()]
        assert runner.calls == [("who_flunet", "scheduled")]
        assert [r.status for r in results] == [RunStatus.SUCCEEDED]
        assert repo.outcomes[flunet.id] == (timedelta(minutes=720), 0)

    def test_nothing_due_runs_nothing(self):
        repo = FakeScheduleRepo()
        runner = ScriptedRunner({})
        assert run(SourceScheduler(repo, runner).run_due()) == []
        assert runner.calls == []

    def test_one_failing_source_does_not_stop_the_others(self):
        nih, flunet = schedule("pk_nih_weekly_bulletin", failures=1), schedule("who_flunet")
        repo = FakeScheduleRepo(due=[nih, flunet])
        runner = ScriptedRunner(
            {"pk_nih_weekly_bulletin": RunStatus.FAILED, "who_flunet": RunStatus.SKIPPED_UNCHANGED}
        )
        run(SourceScheduler(repo, runner).run_due())

        assert repo.outcomes[nih.id] == (RETRY_BASE * 2, 2)  # second consecutive failure
        assert repo.outcomes[flunet.id] == (timedelta(minutes=720), 0)

    def test_crash_before_a_run_row_exists_still_backs_off(self):
        flunet = schedule("who_flunet")
        repo = FakeScheduleRepo(due=[flunet])
        runner = ScriptedRunner({"who_flunet": RuntimeError("connector exploded")})
        assert run(SourceScheduler(repo, runner).run_due()) == []
        assert repo.outcomes[flunet.id] == (RETRY_BASE, 1)

    def test_manual_refresh_resets_the_schedule(self):
        flunet = schedule("who_flunet", failures=3)
        repo = FakeScheduleRepo(schedules={"who_flunet": flunet})
        runner = ScriptedRunner({"who_flunet": RunStatus.SUCCEEDED})
        result = run(SourceScheduler(repo, runner).refresh("who_flunet"))

        assert result.status is RunStatus.SUCCEEDED
        assert runner.calls == [("who_flunet", "manual")]
        assert repo.outcomes[flunet.id] == (timedelta(minutes=720), 0)

    def test_manual_refresh_of_an_unscheduled_source_only_tracks_failures(self):
        fluview = schedule("cdc_fluview", interval=None)
        repo = FakeScheduleRepo(schedules={"cdc_fluview": fluview})
        runner = ScriptedRunner({"cdc_fluview": RunStatus.FAILED})
        run(SourceScheduler(repo, runner).refresh("cdc_fluview"))
        assert repo.outcomes[fluview.id] == (None, 1)

    def test_manual_refresh_while_another_run_is_active_leaves_schedule_alone(self):
        flunet = schedule("who_flunet")
        repo = FakeScheduleRepo(schedules={"who_flunet": flunet})
        runner = ScriptedRunner({"who_flunet": RunStatus.SKIPPED_ALREADY_RUNNING})
        run(SourceScheduler(repo, runner).refresh("who_flunet"))
        assert repo.outcomes == {}

    def test_manual_refresh_of_unknown_source_is_an_error(self):
        with pytest.raises(IngestionError):
            run(SourceScheduler(FakeScheduleRepo(), ScriptedRunner({})).refresh("nope"))

    def test_run_forever_stops_when_asked_and_survives_a_failing_tick(self):
        class FlakyRepo(FakeScheduleRepo):
            ticks = 0

            async def claim_due(self, slugs):
                FlakyRepo.ticks += 1
                if FlakyRepo.ticks == 1:
                    raise ConnectionError("database briefly unreachable")
                stop.set()
                return []

        stop = asyncio.Event()

        async def main():
            scheduler = SourceScheduler(FlakyRepo(), ScriptedRunner({}))
            await asyncio.wait_for(scheduler.run_forever(tick_seconds=0.01, stop=stop), 5)

        run(main())
        assert FlakyRepo.ticks == 2


class TestAnalysisAfterChanges:
    def scheduler(self, results, calls):
        async def after():
            calls.append("analysis")

        due = [schedule(slug) for slug in results]
        return SourceScheduler(FakeScheduleRepo(due=due), ScriptedRunner(results), after_changes=after)

    def test_runs_once_when_a_source_changed_data(self):
        calls: list[str] = []

        class Writing(ScriptedRunner):
            async def __call__(self, slug, triggered_by):
                s = await super().__call__(slug, triggered_by)
                return RunSummary(s.status, s.run_id, slug, False, observations_inserted=5)

        due = [schedule("who_flunet"), schedule("pk_nih_weekly_bulletin")]

        async def after():
            calls.append("analysis")

        runner = Writing({"who_flunet": RunStatus.SUCCEEDED, "pk_nih_weekly_bulletin": RunStatus.SUCCEEDED})
        run(SourceScheduler(FakeScheduleRepo(due=due), runner, after_changes=after).run_due())
        assert calls == ["analysis"]

    def test_skipped_when_nothing_changed(self):
        calls: list[str] = []
        run(self.scheduler({"who_flunet": RunStatus.SKIPPED_UNCHANGED}, calls).run_due())
        run(self.scheduler({"who_flunet": RunStatus.FAILED}, calls).run_due())
        assert calls == []

    def test_analysis_failure_never_breaks_the_pass(self):
        class Writing(ScriptedRunner):
            async def __call__(self, slug, triggered_by):
                s = await super().__call__(slug, triggered_by)
                return RunSummary(s.status, s.run_id, slug, False, observations_updated=1)

        async def boom():
            raise RuntimeError("analysis down")

        flunet = schedule("who_flunet")
        repo = FakeScheduleRepo(due=[flunet])
        results = run(
            SourceScheduler(repo, Writing({"who_flunet": RunStatus.SUCCEEDED}), after_changes=boom).run_due()
        )
        assert [r.status for r in results] == [RunStatus.SUCCEEDED]
        assert repo.outcomes[flunet.id][1] == 0
