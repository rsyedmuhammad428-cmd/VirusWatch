"""/api diseases, series, geographies, observations, export, anomalies, reports, notifications.

These routes used to return hard-coded example records. They now read the database; each test
pins that the response is built only from the rows the database returned, runs under the right
database role, and that empty tables give empty answers rather than example data.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.deps import public_conn, require_user, service_conn, user_conn, viewer_conn
from app.config import Settings
from app.core.auth import AuthenticatedUser
from app.main import create_app
from tests.api.test_frontend_status_endpoints import FakeConn

USER_ID = UUID("00000000-0000-0000-0000-0000000000aa")


def obs_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "observation_id": "o1",
        "country_code": "PK",
        "country_name": "Pakistan",
        "region_name": None,
        "geographic_resolution": "country",
        "geography_id": "g1",
        "disease": "influenza",
        "pathogen": None,
        "indicator": "influenza_positivity",
        "indicator_type": "laboratory_positivity",
        "surveillance_stream": "sentinel",
        "period_start": date(2026, 11, 2),
        "period_end": date(2026, 11, 8),
        "value": Decimal("12.5"),
        "unit": "percent",
        "numerator": Decimal("5"),
        "denominator": Decimal("40"),
        "data_status": "reported",
        "quality_flags": "[]",
        "published_at": None,
        "retrieved_at": datetime(2026, 11, 13, 17, 45, tzinfo=UTC),
        "source_url": "https://xmart-api-public.who.int/FLUMART/VIW_FNT",
        "source_slug": "who_flunet",
        "source_name": "WHO FluNet",
        "source_publisher": "World Health Organization",
        "license_name": None,
        "terms_verified": False,
        "total_count": 1,
    }
    row.update(overrides)
    return row


def make_client(answers: dict[str, list[dict[str, Any]]], *, signed_in: bool = False):
    conn = FakeConn(answers)
    app = create_app(Settings(environment="test", supabase_db_url=""))

    async def override():
        yield conn

    for dep in (public_conn, service_conn, user_conn, viewer_conn):
        app.dependency_overrides[dep] = override
    if signed_in:
        app.dependency_overrides[require_user] = lambda: AuthenticatedUser(
            id=USER_ID, email="u@example.org", role="authenticated", is_anonymous=False,
            claims={},
        )
    return TestClient(app), conn


class TestDiseases:
    ROW = {
        "disease": "ili_syndrome",
        "observation_count": 4,
        "geography_count": 1,
        "source_names": ["Pakistan NIH Weekly Public Health Bulletin"],
        "indicators": ["suspected_cases_reported"],
        "countries": ["Pakistan"],
        "first_period_start": date(2026, 9, 21),
        "latest_period_end": date(2026, 10, 18),
    }

    def test_lists_only_diseases_with_stored_data(self):
        client, conn = make_client({"DISEASES": [self.ROW]})
        body = client.get("/api/diseases").json()
        assert conn.params["DISEASES"] == {"disease": None}
        assert body == [
            {
                "id": "ili_syndrome",
                "slug": "ili_syndrome",
                "name": "ILI Syndrome",
                "category": None,
                "description": "4 stored observations from Pakistan NIH Weekly Public Health "
                "Bulletin (Pakistan), reporting periods 2026-09-21 to 2026-10-18.",
                "observation_count": 4,
                "sources": ["Pakistan NIH Weekly Public Health Bulletin"],
                "countries": ["Pakistan"],
                "indicators": ["suspected_cases_reported"],
                "latest_period_end": "2026-10-18",
            }
        ]

    def test_detail_accepts_hyphenated_slug_and_404s_without_data(self):
        client, conn = make_client({"DISEASES": [self.ROW]})
        assert client.get("/api/diseases/ili-syndrome").status_code == 200
        assert conn.params["DISEASES"] == {"disease": "ili_syndrome"}

        client, _ = make_client({"DISEASES": []})
        assert client.get("/api/diseases/rsv").status_code == 404
        assert client.get("/api/diseases/..%2Fetc").status_code == 404

    def test_empty_database_is_an_empty_list(self):
        client, _ = make_client({"DISEASES": []})
        assert client.get("/api/diseases").json() == []


GEO = "08241e1c-a064-4a76-9db2-d572f0d70e45"


def catalog_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "source_slug": "who_flunet",
        "source_name": "WHO FluNet",
        "source_publisher": "World Health Organization",
        "source_page_url": "https://www.who.int/tools/flunet",
        "source_access": "public",
        "reporting_frequency": "weekly",
        "geography_id": GEO,
        "country_code": "PK",
        "country_name": "Pakistan",
        "region_name": None,
        "geographic_resolution": "country",
        "disease": "influenza",
        "pathogen": None,
        "indicator": "influenza_positivity",
        "indicator_type": "laboratory_positivity",
        "surveillance_stream": "sentinel",
        "unit": "percent",
        "n_rows": 3,
        "n_values": 2,
        "n_missing": 1,
        "n_flagged": 0,
        "first_period_start": date(2026, 10, 19),
        "last_period_end": date(2026, 11, 15),
        "last_retrieved_at": datetime(2026, 11, 13, 17, 45, tzinfo=UTC),
    }
    row.update(overrides)
    return row


def data_row(start: date, value: Any, **overrides: Any) -> dict[str, Any]:
    row = {
        "observation_id": f"o-{start.isoformat()}",
        "period_start": start,
        "period_end": start + timedelta(days=6),
        "value": value,
        "numerator": None,
        "denominator": None,
        "data_status": "reported" if value is not None else "missing",
        "quality_flags": "[]",
        "published_at": None,
        "retrieved_at": datetime(2026, 11, 13, 17, 45, tzinfo=UTC),
        "source_url": "https://xmart-api-public.who.int/FLUMART/VIW_FNT",
        "non_reporting_provinces": None,
    }
    row.update(overrides)
    return row


POINTS = [
    data_row(date(2026, 10, 19), None),
    data_row(date(2026, 10, 26), Decimal("10")),
    data_row(date(2026, 11, 2), Decimal("12.5")),
]


class TestDiseaseSeries:
    def test_uses_one_full_series_key_never_mixing_sources_or_pathogens(self):
        client, conn = make_client({"SERIES_CATALOG": [catalog_row()], "SERIES_DATA": POINTS})
        points = client.get("/api/diseases/influenza/series").json()
        params = conn.params["SERIES_DATA"]
        assert (params["source"], params["pathogen"], params["stream"], params["unit"]) == (
            "who_flunet", None, "sentinel", "percent"
        )
        assert [p["period"] for p in points] == ["2026-W43", "2026-W44", "2026-W45"]
        assert points[0]["value"] is None and points[0]["data_status"] == "missing"
        assert {p["source_name"] for p in points} == {"WHO FluNet"}

    def test_default_prefers_the_total_rate_over_the_largest_count_series(self):
        counts = catalog_row(indicator="influenza_positive_count", unit="specimens", n_rows=545,
                             n_values=521)
        subtype = catalog_row(pathogen="influenza_a", n_rows=600, n_values=600)
        rate = catalog_row(n_rows=97, n_values=73)
        client, conn = make_client({"SERIES_CATALOG": [counts, subtype, rate], "SERIES_DATA": POINTS})
        client.get("/api/diseases/influenza/series?country=PK")
        params = conn.params["SERIES_DATA"]
        assert (params["indicator"], params["unit"], params["pathogen"]) == (
            "influenza_positivity", "percent", None)
        assert conn.params["SERIES_CATALOG"]["country"] == "PK"

    def test_no_data(self):
        client, _ = make_client({"SERIES_CATALOG": []})
        assert client.get("/api/diseases/influenza/series").json() == []


class TestSeriesExplorer:
    def test_catalog_reports_coverage_and_freshness(self):
        client, conn = make_client({"SERIES_CATALOG": [catalog_row()]})
        item = client.get("/api/series?disease=influenza&country=pk").json()[0]
        assert conn.params["SERIES_CATALOG"]["country"] == "PK"
        assert item["key"] == {
            "source": "who_flunet", "geography_id": GEO, "disease": "influenza", "pathogen": None,
            "indicator": "influenza_positivity", "stream": "sentinel", "unit": "percent",
        }
        assert item["coverage"]["periods_expected"] == 4
        assert item["coverage"]["periods_absent"] == 1
        assert item["coverage"]["periods_missing"] == 1
        assert item["geography"]["level"] == "national"

    def test_points_summary_and_limitations_come_from_returned_rows(self):
        client, _ = make_client({"SERIES_CATALOG": [catalog_row()], "SERIES_DATA": POINTS})
        body = client.get(
            f"/api/series/points?source=who_flunet&geography_id={GEO}&disease=influenza"
            "&indicator=influenza_positivity&stream=sentinel&unit=percent"
        ).json()
        assert body["summary"]["latest"] == {"period": "2026-W45", "value": 12.5}
        assert body["summary"]["change"] == 2.5 and body["summary"]["change_pct"] == 25.0
        assert body["summary"]["periods_without_value"] == 1
        assert any("gaps, not zero" in n for n in body["limitations"])
        assert any("Sentinel surveillance only" in n for n in body["limitations"])

    def test_unknown_or_invisible_series_is_404(self):
        client, _ = make_client({"SERIES_CATALOG": []})
        r = client.get(
            f"/api/series/points?source=pk_nih_weekly_bulletin&geography_id={GEO}"
            "&disease=malaria&indicator=suspected_cases_reported"
        )
        assert r.status_code == 404

    def test_heatmap_is_like_for_like_and_keeps_missing_distinct(self):
        nih = catalog_row(
            source_slug="pk_nih_weekly_bulletin", source_name="NIH", source_access="restricted",
            indicator="suspected_cases_reported", surveillance_stream="undefined", unit="count",
        )
        rows = [
            {"disease": "malaria", "pathogen": None, "period_start": date(2026, 10, 5),
             "period_end": date(2026, 10, 11), "value": Decimal("76188"), "data_status": "reported"},
            {"disease": "dengue", "pathogen": None, "period_start": date(2026, 10, 5),
             "period_end": date(2026, 10, 11), "value": None, "data_status": "missing"},
            {"disease": "dengue", "pathogen": None, "period_start": date(2026, 10, 12),
             "period_end": date(2026, 10, 18), "value": Decimal("1762"), "data_status": "reported"},
        ]
        client, _ = make_client({"SERIES_CATALOG": [nih], "HEATMAP": rows})
        body = client.get(
            f"/api/heatmap?source=pk_nih_weekly_bulletin&geography_id={GEO}"
            "&indicator=suspected_cases_reported&stream=undefined&unit=count"
        ).json()
        assert [p["period"] for p in body["periods"]] == ["2026-W41", "2026-W42"]
        by = {r["disease"]: r["cells"] for r in body["rows"]}
        assert by["dengue"][0] == {"value": None, "data_status": "missing"}  # stored, missing
        assert by["malaria"][1] is None  # nothing stored for that week
        assert body["source"]["access"] == "restricted"

    def test_completeness_includes_province_reporting(self):
        provinces = [
            {"period_start": date(2026, 10, 12), "period_end": date(2026, 10, 18),
             "reporting_provinces": '["Sindh", "KP"]', "non_reporting_provinces": '["Punjab"]',
             "n_rows": 26}
        ]
        client, _ = make_client({"SERIES_CATALOG": [catalog_row()], "PROVINCE_REPORTING": provinces})
        body = client.get(f"/api/completeness?source=pk_nih_weekly_bulletin&geography_id={GEO}").json()
        week = body["province_reporting"][0]
        assert week["not_reported_provinces"] == ["Punjab"]
        assert week["reporting_share"] == round(2 / 3, 3)


class TestGeographies:
    def test_maps_stored_geographies(self):
        rows = [
            {
                "geography_id": "g1",
                "country_code": "PK",
                "country_name": "Pakistan",
                "geographic_resolution": "country",
                "region_name": None,
                "code_system": "ISO3166-1-alpha2",
                "observation_count": 1126,
                "first_period_start": date(2024, 12, 30),
                "latest_period_end": date(2026, 11, 8),
            }
        ]
        client, _ = make_client({"GEOGRAPHIES": rows})
        assert client.get("/api/geographies").json() == [
            {
                "id": "g1",
                "name": "Pakistan",
                "level": "national",
                "country": "Pakistan",
                "parent_name": None,
                "observation_count": 1126,
                "latest_period_end": "2026-11-08",
            }
        ]


class TestObservations:
    def test_paginates_real_rows_with_provenance(self):
        client, conn = make_client({"OBSERVATIONS": [obs_row(total_count=2275)]})
        body = client.get(
            "/api/observations?page=3&page_size=10&disease=Influenza&quality=reported"
            "&sort=value&order=asc"
        ).json()

        params = conn.params["OBSERVATIONS"]
        assert params["offset"] == 20 and params["limit"] == 10
        assert params["disease"] == "influenza"
        assert params["data_status"] == "reported"
        assert (params["sort"], params["order"]) == ("value", "asc")
        assert body["total"] == 2275 and body["page"] == 3
        item = body["items"][0]
        assert item["source_name"] == "WHO FluNet"
        assert item["value"] == 12.5
        assert item["geographic_level"] == "national"

    def test_rejects_unknown_quality_value(self):
        client, _ = make_client({"OBSERVATIONS": []})
        assert client.get("/api/observations?quality=fake").status_code == 422

    def test_empty(self):
        client, _ = make_client({"OBSERVATIONS": []})
        assert client.get("/api/observations").json() == {
            "items": [], "total": 0, "page": 1, "page_size": 25
        }

    def test_export_is_csv_of_stored_rows_with_blanks_kept_blank(self):
        client, conn = make_client({"OBSERVATIONS": [obs_row(value=None, total_count=1)]})
        response = client.get("/api/observations/export?disease=influenza")
        assert response.headers["content-type"].startswith("text/csv")
        assert response.headers["x-total-count"] == "1"
        lines = response.text.strip().splitlines()
        assert lines[0].startswith("id,disease_name,")
        assert lines[1].split(",")[5] == ""  # value column: blank, not 0
        assert conn.params["OBSERVATIONS"]["limit"] == 50_000
        assert response.headers["x-truncated"] == "false"
        assert response.headers["x-restricted-excluded"] == "true"
        header = lines[0].split(",")
        for column in ("pathogen", "surveillance_stream", "source_publisher", "license_name"):
            assert column in header  # attribution travels with every exported row

    def test_export_follows_the_table_sort_and_reports_truncation(self):
        client, conn = make_client({"OBSERVATIONS": [obs_row(total_count=60_000)]})
        response = client.get("/api/observations/export?sort=value&order=asc")
        assert conn.params["OBSERVATIONS"]["sort"] == "value"
        assert conn.params["OBSERVATIONS"]["order"] == "asc"
        assert response.headers["x-truncated"] == "true"
        assert response.headers["x-total-count"] == "60000"

    def test_export_neutralises_spreadsheet_formulas(self):
        client, _ = make_client(
            {"OBSERVATIONS": [obs_row(source_name="=HYPERLINK(1)", total_count=1)]}
        )
        response = client.get("/api/observations/export")
        assert "'=HYPERLINK(1)" in response.text


class TestAnomalies:
    def analysis(self, **overrides: Any) -> dict[str, Any]:
        row = {
            "analysis_id": "a1",
            "country_code": "PK",
            "country_name": "Pakistan",
            "region_name": None,
            "geographic_resolution": "country",
            "geography_id": "g1",
            "disease": "influenza",
            "pathogen": None,
            "indicator": "influenza_positivity",
            "surveillance_stream": "sentinel",
            "analysis_type": "baseline_comparison",
            "status": "elevated",
            "period_start": date(2026, 11, 2),
            "period_end": date(2026, 11, 8),
            "baseline_start": None,
            "baseline_end": None,
            "latest_observation_end": date(2026, 11, 8),
            "observed_value": Decimal("15"),
            "baseline_value": Decimal("10"),
            "effect_size": None,
            "score": Decimal("2.4"),
            "threshold": Decimal("2"),
            "uncertainty": "{}",
            "methodology_version": "analysis-1",
            "missing_data_handling": None,
            "limitations": "Single indicator.",
            "input_count": 12,
            "explanation": "Above the seasonal baseline.",
            "computed_at": datetime(2026, 11, 13, tzinfo=UTC),
        }
        row.update(overrides)
        return row

    def test_only_flagged_results_are_listed(self):
        rows = [self.analysis(), self.analysis(analysis_id="a2", status="normal")]
        client, conn = make_client({"LATEST_ANALYSES": rows, "SERIES_CATALOG": []})
        body = client.get("/api/anomalies").json()
        assert [a["id"] for a in body] == ["a1"]
        assert body[0]["direction"] == "increase"
        assert body[0]["magnitude"] == "+50%"
        assert body[0]["status"] == "elevated"
        assert body[0]["detection_method"] == "baseline_comparison (analysis-1)"
        assert conn.params["LATEST_ANALYSES"] == {
            "country": None, "disease": None, "indicator": None, "stream": None
        }

    def test_history_is_the_same_series_when_unambiguous(self):
        series = catalog_row(geography_id="g1")
        client, conn = make_client(
            {"LATEST_ANALYSES": [self.analysis()], "SERIES_CATALOG": [series], "SERIES_DATA": POINTS}
        )
        body = client.get("/api/anomalies").json()[0]
        assert [h["value"] for h in body["history"]] == [None, 10.0, 12.5]
        assert body["unit"] == "percent" and body["source_name"] == "WHO FluNet"
        assert conn.params["SERIES_DATA"]["date_to"] == date(2026, 11, 8)

    def test_one_card_per_series_with_every_detection_method(self):
        rows = [
            self.analysis(analysis_id="a1", analysis_type="baseline_comparison", status="elevated"),
            self.analysis(analysis_id="a2", analysis_type="anomaly_detection",
                          status="possible_anomaly", score=Decimal("3.1"), baseline_value=None),
            self.analysis(analysis_id="a3", geography_id="g2", country_name="United States"),
        ]
        client, _ = make_client({"LATEST_ANALYSES": rows, "SERIES_CATALOG": []})
        body = client.get("/api/anomalies").json()
        assert len(body) == 2  # two series, not three flags
        pk = next(a for a in body if a["geography_name"] == "Pakistan")
        assert pk["status"] == "possible_anomaly"  # the more severe result leads
        assert [m["analysis_type"] for m in pk["detection_methods"]] == [
            "anomaly_detection", "baseline_comparison"]
        assert pk["detection_method"] == "anomaly_detection (analysis-1); baseline_comparison (analysis-1)"

    def test_no_history_when_two_sources_could_match(self):
        a, b = catalog_row(geography_id="g1"), catalog_row(geography_id="g1", source_slug="cdc_fluview")
        client, _ = make_client({"LATEST_ANALYSES": [self.analysis()], "SERIES_CATALOG": [a, b]})
        assert client.get("/api/anomalies").json()[0]["history"] is None

    def test_none_stored(self):
        client, _ = make_client({"LATEST_ANALYSES": [], "SERIES_CATALOG": []})
        assert client.get("/api/anomalies").json() == []


class TestReports:
    def test_lists_approved_documents(self):
        rows = [
            {
                "id": "d1",
                "title": "IDSRS Week 42 Bulletin",
                "publisher": "National Institute of Health, Pakistan",
                "source_url": "https://www.nih.org.pk/x.pdf",
                "document_type": "bulletin",
                "authority_level": "official",
                "country_code": "PK",
                "disease": None,
                "published_at": None,
                "summary": None,
                "reporting_period": "2026-W42",
            }
        ]
        client, conn = make_client({"DOCUMENTS": rows})
        body = client.get("/api/reports").json()
        assert conn.params["DOCUMENTS"] == {"limit": 200}
        assert body[0]["geographic_scope"] == "Pakistan"
        assert body[0]["download_url"] == "https://www.nih.org.pk/x.pdf"

    def test_none_approved(self):
        client, _ = make_client({"DOCUMENTS": []})
        assert client.get("/api/reports").json() == []


class TestNotifications:
    def test_requires_sign_in(self):
        client, _ = make_client({"MY_NOTIFICATIONS": []})
        assert client.get("/api/notifications").status_code == 401

    def test_reads_only_the_callers_history(self):
        rows = [
            {
                "id": "n1",
                "notification_type": "digest",
                "subject": "VirusWatch weekly digest",
                "status": "sent",
                "created_at": datetime(2026, 11, 10, tzinfo=UTC),
                "sent_at": datetime(2026, 11, 10, 4, tzinfo=UTC),
                "disease": None,
                "geography": None,
            }
        ]
        client, conn = make_client({"MY_NOTIFICATIONS": rows}, signed_in=True)
        body = client.get("/api/notifications").json()
        assert conn.params["MY_NOTIFICATIONS"] == {"user_id": str(USER_ID), "limit": 100}
        assert body[0]["evidence_summary"] == "VirusWatch weekly digest"
        assert body[0]["delivery_status"] == "sent"


@pytest.mark.parametrize(
    "path",
    [
        "/api/diseases",
        "/api/diseases/influenza/series",
        "/api/geographies",
        "/api/observations",
        "/api/observations/export",
        "/api/anomalies",
        "/api/reports",
    ],
)
def test_without_a_database_nothing_is_invented(path):
    client = TestClient(create_app(Settings(environment="test", supabase_db_url="")))
    assert client.get(path).status_code == 503


def test_removed_demo_routes_are_gone():
    client = TestClient(create_app(Settings(environment="test", supabase_db_url="")))
    for method, path in [
        ("get", "/api/notifications/preferences"),
        ("put", "/api/notifications/preferences"),
        ("post", "/api/ai/ask"),
        ("post", "/api/ai/ask/stream"),
    ]:
        assert getattr(client, method)(path).status_code in (404, 405), path
