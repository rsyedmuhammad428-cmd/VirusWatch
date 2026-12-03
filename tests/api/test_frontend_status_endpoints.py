"""/api/sources, /api/freshness, /api/summary and /api/activity report stored data only.

These endpoints used to return hard-coded example values (record counts, ingestion times, an
activity feed). They now read the database; these tests pin that every value shown comes from
the rows the database returned, that freshness follows the REPORTING period rather than the
download time, and that nothing is reported when there is no data.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.deps import service_conn, viewer_conn
from app.config import Settings
from app.main import create_app
from app.surveillance import queries

NOW = datetime.now(UTC)
TODAY = NOW.date()


def status_row(slug: str, **overrides: Any) -> dict[str, Any]:
    row = {
        "source_id": f"id-{slug}",
        "slug": slug,
        "name": slug.replace("_", " ").title(),
        "enabled": False,
        "update_cadence": None,
        "last_successful_run_at": None,
        "last_run_status": None,
        "latest_reporting_period_end": None,
        "latest_published_at": None,
        "latest_retrieved_at": None,
        "publisher": "Publisher",
        "source_url": "https://example.org",
        "terms_verified": False,
        "reporting_frequency": "weekly",
        "fetch_interval_minutes": None,
        "next_fetch_at": None,
        "consecutive_failures": 0,
        "last_attempt_at": None,
        "latest_source_published_at": None,
        "observation_count": 0,
    }
    row.update(overrides)
    return row


FLUNET = status_row(
    "who_flunet",
    enabled=True,
    fetch_interval_minutes=720,
    next_fetch_at=NOW + timedelta(hours=11),
    last_successful_run_at=NOW - timedelta(hours=1),
    last_attempt_at=NOW - timedelta(hours=1),
    last_run_status="succeeded",
    latest_reporting_period_end=TODAY - timedelta(days=5),
    observation_count=2275,
)
FLUVIEW = status_row(
    "cdc_fluview",
    last_successful_run_at=NOW - timedelta(days=1),
    last_attempt_at=NOW - timedelta(days=1),
    last_run_status="succeeded",
    latest_reporting_period_end=TODAY - timedelta(days=27),
    observation_count=477,
)
NWSS = status_row("cdc_nwss")
PANEL = status_row("pk_kp_idsr_district_panel", reporting_frequency="static")


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> _Result:
        return self

    def all(self) -> list[dict[str, Any]]:
        return self._rows


class FakeConn:
    """Answers each known statement with canned rows; unknown SQL fails the test."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.params: dict[str, dict[str, Any]] = {}

    async def execute(self, statement: Any, params: dict[str, Any]) -> _Result:
        sql = str(statement)
        for name, rows in self.answers.items():
            if sql == getattr(queries, name):
                self.params[name] = params
                return _Result(rows)
        raise AssertionError(f"unexpected statement: {sql[:60]}")


@pytest.fixture
def client_for():
    def make(answers: dict[str, list[dict[str, Any]]]) -> tuple[TestClient, FakeConn]:
        answers = {"VIEWER_IS_ADMIN": [{"is_admin": False}], **answers}
        conn = FakeConn(answers)
        app = create_app(Settings(environment="test", supabase_db_url=""))

        async def override():
            yield conn

        app.dependency_overrides[service_conn] = override
        app.dependency_overrides[viewer_conn] = override
        return TestClient(app), conn

    return make


ALL_SOURCES = [FLUVIEW, NWSS, PANEL, FLUNET]


class TestSources:
    def test_every_value_comes_from_the_database(self, client_for):
        coverage = [
            {"source_id": "id-who_flunet", "geographies": ["Pakistan"], "diseases": ["influenza"]}
        ]
        client, _ = client_for({"SOURCE_STATUS": ALL_SOURCES, "SOURCE_COVERAGE": coverage})
        body = {s["slug"]: s for s in client.get("/api/sources").json()}

        flunet = body["who_flunet"]
        assert flunet["record_count"] == 2275
        assert flunet["acquisition"] == "automatic"
        assert flunet["auto_fetch"] is True
        assert flunet["reporting_frequency"] == "weekly"
        assert flunet["freshness_status"] == "fresh"
        assert flunet["next_scheduled_fetch"] is not None
        assert flunet["latest_reporting_period_end"] == (TODAY - timedelta(days=5)).isoformat()
        assert flunet["supported_geographies"] == ["Pakistan"]
        assert flunet["ingestion_error"] is None  # error text is admin-only

        fluview = body["cdc_fluview"]
        assert fluview["acquisition"] == "manual_upload"
        assert fluview["auto_fetch"] is False
        assert fluview["next_scheduled_fetch"] is None
        assert fluview["freshness_status"] == "delayed"  # downloaded yesterday, data 27 days old

        assert body["cdc_nwss"]["acquisition"] == "not_connected"
        assert body["cdc_nwss"]["freshness_status"] == "no_data"
        assert body["cdc_nwss"]["supported_geographies"] == []
        assert body["pk_kp_idsr_district_panel"]["freshness_status"] == "static"

    def test_overdue_schedule_is_flagged(self, client_for):
        late = dict(FLUNET, next_fetch_at=NOW - timedelta(hours=3))
        client, _ = client_for({"SOURCE_STATUS": [late], "SOURCE_COVERAGE": []})
        assert client.get("/api/sources").json()[0]["next_fetch_overdue"] is True

    def test_disabled_remote_source_is_not_shown_as_scheduled(self, client_for):
        paused = dict(FLUNET, enabled=False)
        client, _ = client_for({"SOURCE_STATUS": [paused], "SOURCE_COVERAGE": []})
        card = client.get("/api/sources").json()[0]
        assert card["auto_fetch"] is False
        assert card["next_scheduled_fetch"] is None


class TestFreshness:
    def test_reports_latest_reporting_period_not_current_time(self, client_for):
        client, _ = client_for({"SOURCE_STATUS": ALL_SOURCES})
        body = client.get("/api/freshness").json()
        latest = TODAY - timedelta(days=5)
        assert body["latest_reporting_period_end"] == latest.isoformat()
        assert body["current_reporting_period"] == f"Week ending {latest.isoformat()}"
        assert body["reporting_cadence"] == "weekly"
        # cdc_fluview is connected but switched off: paused, not "delayed"; not-connected and
        # static sources are not judged either
        assert body["freshness_status"] == "fresh"
        assert body["missing_or_delayed_sources"] == []
        assert body["paused_sources"] == ["Cdc Fluview"]
        assert {s["slug"] for s in body["sources"]} == {"who_flunet"}

    def test_worst_active_source_wins(self, client_for):
        active_fluview = dict(FLUVIEW, enabled=True)
        client, _ = client_for({"SOURCE_STATUS": [active_fluview, NWSS, PANEL, FLUNET]})
        body = client.get("/api/freshness").json()
        assert body["freshness_status"] == "delayed"
        assert body["missing_or_delayed_sources"] == ["Cdc Fluview"]
        assert {s["slug"] for s in body["sources"]} == {"who_flunet", "cdc_fluview"}

    def test_no_data_means_nothing_is_claimed(self, client_for):
        client, _ = client_for({"SOURCE_STATUS": [NWSS, PANEL]})
        body = client.get("/api/freshness").json()
        assert body["last_successful_retrieval"] is None
        assert body["current_reporting_period"] is None
        assert body["freshness_status"] == "unknown"


class TestSummary:
    def test_counts_come_from_observations(self, client_for):
        counts = [
            {
                "diseases": 3,
                "regions": 2,
                "latest_period_end": date(2026, 11, 8),
                "validated_anomalies": 0,
            }
        ]
        client, _ = client_for({"SUMMARY_COUNTS": counts, "SOURCE_STATUS": ALL_SOURCES})
        assert client.get("/api/summary").json() == {
            "diseases_monitored": 3,
            "regions_represented": 2,
            "latest_observation_period": "2026-11-08",
            "validated_anomalies": 0,
            "stale_or_incomplete_sources": 0,  # cdc_fluview is delayed but switched off
        }
        active = [dict(FLUVIEW, enabled=True), NWSS, PANEL, FLUNET]
        client, _ = client_for({"SUMMARY_COUNTS": counts, "SOURCE_STATUS": active})
        assert client.get("/api/summary").json()["stale_or_incomplete_sources"] == 1


class TestActivity:
    def run_row(self, **overrides: Any) -> dict[str, Any]:
        row = {
            "run_id": "r1",
            "slug": "who_flunet",
            "name": "WHO FluNet",
            "status": "succeeded",
            "triggered_by": "scheduled",
            "occurred_at": NOW,
            "records_inserted": 12,
            "records_updated": 3,
            "latest_period_end": "2026-11-08",
        }
        row.update(overrides)
        return row

    def test_events_are_real_runs(self, client_for):
        rows = [
            self.run_row(),
            self.run_row(run_id="r2", status="skipped_unchanged", records_inserted=0,
                         records_updated=0, latest_period_end=None),
            self.run_row(run_id="r3", status="failed", triggered_by="manual",
                         records_inserted=0, records_updated=0, latest_period_end=None),
        ]
        client, conn = client_for({"RECENT_RUNS": rows})
        events = client.get("/api/activity?limit=5").json()

        assert conn.params["RECENT_RUNS"] == {"limit": 5}
        assert [e["kind"] for e in events] == ["data_updated", "source_checked", "fetch_failed"]
        assert "12 new and 3 revised" in events[0]["detail"]
        assert "2026-11-08" in events[0]["detail"]
        assert "not released anything new" in events[1]["detail"]
        assert events[2]["detail"].startswith("Manual fetch failed")

    def test_empty_log_is_an_empty_feed(self, client_for):
        client, _ = client_for({"RECENT_RUNS": []})
        assert client.get("/api/activity").json() == []


def test_without_a_database_the_endpoints_say_so_instead_of_inventing_data():
    client = TestClient(create_app(Settings(environment="test", supabase_db_url="")))
    for path in ("/api/sources", "/api/freshness", "/api/summary", "/api/activity"):
        response = client.get(path)
        assert response.status_code == 503, path


def test_overdue_uses_the_database_clock_not_the_api_host_clock(client_for):
    # next check was due 10 minutes ago by the DATABASE clock; the API host clock may be skewed.
    db_now = NOW - timedelta(hours=2)
    row = dict(FLUNET, next_fetch_at=db_now - timedelta(minutes=10), db_now=db_now)
    client, _ = client_for({"SOURCE_STATUS": [row], "SOURCE_COVERAGE": []})
    assert client.get("/api/sources").json()[0]["next_fetch_overdue"] is False


class TestRestrictedCoverage:
    NIH = status_row(
        "pk_nih_weekly_bulletin", enabled=True, access_level="restricted", observation_count=990
    )
    COVERAGE = [
        {"source_id": "id-pk_nih_weekly_bulletin", "geographies": ["Pakistan"],
         "diseases": ["malaria", "dengue"]}
    ]

    def test_disease_list_of_a_restricted_source_is_for_admins_only(self, client_for):
        client, _ = client_for({"SOURCE_STATUS": [self.NIH], "SOURCE_COVERAGE": self.COVERAGE})
        card = client.get("/api/sources").json()[0]
        assert card["supported_indicators"] == [] and card["supported_geographies"] == []
        assert card["record_count"] == 990  # that the source holds data is not hidden

        client, _ = client_for(
            {
                "SOURCE_STATUS": [self.NIH],
                "SOURCE_COVERAGE": self.COVERAGE,
                "VIEWER_IS_ADMIN": [{"is_admin": True}],
            }
        )
        card = client.get("/api/sources").json()[0]
        assert card["supported_indicators"] == ["Malaria", "Dengue"]
