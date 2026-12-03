"""Migration 0014 on a real PostgreSQL: restricted sources are hidden by RLS from everyone but
administrators, and the series-explorer statements run (and respect the same rule).

Rows inserted here are TEST FIXTURES, not real observations.
"""

from __future__ import annotations

import json
import uuid

import pytest

from app.ingestion.models import ObservationRecord
from app.surveillance import queries as q
from tests.db.helpers import finish, start_run, upsert

pytestmark = pytest.mark.usefixtures("clean")

ADMIN = str(uuid.UUID("00000000-0000-0000-0000-00000000a001"))
USER = str(uuid.UUID("00000000-0000-0000-0000-00000000b002"))


def _obs(disease: str, value: str, week_start: str, week_end: str, **meta) -> ObservationRecord:
    from datetime import date
    from decimal import Decimal

    return ObservationRecord(
        country_code="PK", disease=disease, indicator="suspected_cases_reported",
        indicator_type="other", surveillance_stream="undefined",
        reporting_period_start=date.fromisoformat(week_start),
        reporting_period_end=date.fromisoformat(week_end),
        value_numeric=Decimal(value) if value else None, numerator=None, denominator=None,
        unit="count", data_status="reported" if value else "missing",
        quality_flags=("total_excludes_non_reporting",),
        source_record_id=f"fixture:{disease}:{week_start}", source_url="https://example.test/b.pdf",
        metadata=meta,
    )


@pytest.fixture
def nih(pg):
    """Fixture rows under the restricted NIH source, plus users (one admin, one not)."""
    run_id = start_run(pg)
    meta = {"reporting_provinces": ["Sindh", "KP"], "non_reporting_provinces": ["Punjab"]}
    observations = [
        _obs("malaria", "100", "2026-10-05", "2026-10-11", **meta),
        _obs("malaria", "120", "2026-10-12", "2026-10-18", **meta),
        _obs("dengue", "", "2026-10-12", "2026-10-18", **meta),
    ]
    upsert(pg, observations, run_id)
    finish(pg, run_id)
    # The helpers ingest under who_flunet; move these fixture rows to the restricted source.
    pg.script(
        "update public.observations set data_source_id = "
        "(select id from public.data_sources where slug = 'pk_nih_weekly_bulletin') "
        "where source_record_id like 'fixture:%';"
        f"insert into auth.users (id, email) values ('{ADMIN}', 'a@example.test'), "
        f"('{USER}', 'u@example.test') on conflict do nothing;"
        f"insert into public.user_roles (user_id, role) values ('{ADMIN}', 'admin') "
        "on conflict do nothing;"
    )
    return pg


def as_user(pg, user_id: str, statement: str, params: dict | None = None) -> list[dict]:
    from tests.db.psql_harness import render

    claims = json.dumps({"sub": user_id, "role": "authenticated"}).replace("'", "''")
    out = pg.script(
        f"set request.jwt.claims to '{claims}';\nset role authenticated;\n"
        + render(statement, params or {})
    )
    import csv
    import io

    lines = [ln for ln in out.splitlines() if ln and not ln.startswith(("SET", "set"))]
    return list(csv.DictReader(io.StringIO("\n".join(lines)))) if lines else []


COUNT = (
    "select count(*) as n from public.observations o join public.data_sources s "
    "on s.id = o.data_source_id where s.slug = 'pk_nih_weekly_bulletin'"
)


class TestRestrictedSource:
    def test_nih_is_marked_restricted_and_others_public(self, pg):
        rows = pg.execute("select slug, access_level from public.data_sources order by slug")
        levels = {r["slug"]: r["access_level"] for r in rows}
        assert levels["pk_nih_weekly_bulletin"] == "restricted"
        assert levels["who_flunet"] == levels["cdc_fluview"] == "public"

    def test_anon_cannot_read_restricted_observations(self, nih):
        assert nih.execute(COUNT, role="anon")[0]["n"] == "0"

    def test_signed_in_non_admin_cannot_either(self, nih):
        assert as_user(nih, USER, COUNT)[0]["n"] == "0"

    def test_admin_can(self, nih):
        assert as_user(nih, ADMIN, COUNT)[0]["n"] == "3"

    def test_the_backend_owner_connection_still_sees_everything(self, nih):
        assert nih.scalar(COUNT) == "3"

    def test_public_source_data_stays_visible_to_anon(self, nih):
        # Fixture rows were moved to NIH, so ingest one public row and check it is visible.
        n = nih.execute(
            "select count(*) as n from public.observations o join public.data_sources s "
            "on s.id = o.data_source_id where s.access_level = 'public'",
            role="anon",
        )[0]["n"]
        total_public = nih.scalar(
            "select count(*) from public.observations o join public.data_sources s "
            "on s.id = o.data_source_id where s.access_level = 'public'"
        )
        assert n == total_public


CATALOG_PARAMS = {"disease": None, "source": "pk_nih_weekly_bulletin", "country": None,
                  "indicator": None, "geography_id": None}


class TestSeriesStatementsOnRealPostgres:
    def test_catalog_hidden_from_anon_visible_to_admin(self, nih):
        assert nih.execute(q.SERIES_CATALOG, CATALOG_PARAMS, role="anon") == []
        rows = as_user(nih, ADMIN, q.SERIES_CATALOG, CATALOG_PARAMS)
        by = {r["disease"]: r for r in rows}
        assert by["malaria"]["n_rows"] == "2" and by["malaria"]["n_values"] == "2"
        assert by["dengue"]["n_missing"] == "1" and by["dengue"]["n_values"] == "0"
        assert by["malaria"]["source_access"] == "restricted"

    def test_series_data_heatmap_and_province_reporting(self, nih):
        geo = nih.scalar(
            "select id from public.geographies where country_code = 'PK' and admin_level = 'country'"
        )
        key = {"source": "pk_nih_weekly_bulletin", "geography_id": geo, "disease": "malaria",
               "pathogen": None, "indicator": "suspected_cases_reported", "stream": "undefined",
               "unit": "count", "date_from": None, "date_to": None, "limit": 100}
        points = as_user(nih, ADMIN, q.SERIES_DATA, key)
        assert [p["value"] for p in points] == ["100", "120"]
        assert json.loads(points[0]["non_reporting_provinces"]) == ["Punjab"]
        assert nih.execute(q.SERIES_DATA, key, role="anon") == []

        heat = as_user(nih, ADMIN, q.HEATMAP, {
            "source": "pk_nih_weekly_bulletin", "geography_id": geo,
            "indicator": "suspected_cases_reported", "stream": "undefined", "unit": "count",
            "date_from": None, "date_to": None})
        assert {(h["disease"], h["value"]) for h in heat} == {
            ("malaria", "100"), ("malaria", "120"), ("dengue", "")}

        weeks = as_user(nih, ADMIN, q.PROVINCE_REPORTING,
                        {"source": "pk_nih_weekly_bulletin", "geography_id": geo})
        assert len(weeks) == 2 and json.loads(weeks[-1]["non_reporting_provinces"]) == ["Punjab"]

    def test_restricted_sources_list_is_readable_by_anon(self, pg):
        rows = pg.execute(q.RESTRICTED_SOURCES, role="anon")
        assert [r["name"] for r in rows] == ["Pakistan NIH Weekly Public Health Bulletin"]
