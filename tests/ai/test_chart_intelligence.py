"""AI Chart Intelligence: interpretation, series choice, comparability rules and explanations.

All rows below are TEST FIXTURES shaped like app.surveillance.queries.SERIES_CATALOG rows; they
are not real observations.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

from app.ai import chart
from app.api.deps import public_conn
from app.config import Settings
from app.main import create_app
from app.surveillance import explorer
from tests.api.test_frontend_status_endpoints import FakeConn

TODAY = date(2026, 11, 13)


def row(**o: Any) -> dict[str, Any]:
    base = {
        "source_slug": "who_flunet", "source_name": "WHO FluNet",
        "source_publisher": "World Health Organization",
        "source_page_url": "https://www.who.int/tools/flunet", "source_access": "public",
        "reporting_frequency": "weekly", "geography_id": "g-pk", "country_code": "PK",
        "country_name": "Pakistan", "region_name": None, "geographic_resolution": "country",
        "disease": "influenza", "pathogen": None, "indicator": "influenza_positivity",
        "indicator_type": "laboratory_positivity", "surveillance_stream": "sentinel",
        "unit": "percent", "n_rows": 97, "n_values": 73, "n_missing": 24, "n_flagged": 0,
        "first_period_start": date(2024, 12, 30), "last_period_end": date(2026, 11, 8),
        "last_retrieved_at": datetime(2026, 11, 13, tzinfo=UTC),
    }
    base.update(o)
    return base


CATALOG = [
    row(),
    row(surveillance_stream="nonsentinel", n_values=15),
    row(indicator="influenza_positive_count", unit="specimens", n_values=521),
    row(indicator="influenza_positive_count", unit="specimens", pathogen="influenza_a"),
    row(geography_id="g-us", country_code="US", country_name="United States", n_values=96),
    row(geography_id="g-us", country_code="US", country_name="United States",
        indicator="influenza_positive_count", unit="specimens"),
    row(source_slug="cdc_fluview", source_name="CDC FluView", geography_id="g-us",
        country_code="US", country_name="United States", indicator="ili_pct_weighted",
        n_values=159),
]


class TestInterpretation:
    def test_disease_country_indicator_period(self):
        r = chart.parse_chart_request("Show influenza positivity in Pakistan for the last 12 weeks", TODAY)
        assert (r.disease, r.countries, r.indicator) == ("influenza", ("PK",), "influenza_positivity")
        assert r.date_from == date(2026, 8, 21) and r.period_text == "last 12 weeks"

    def test_year_and_pathogen_and_stream(self):
        r = chart.parse_chart_request("Plot flu A detections in the US non-sentinel in 2025", TODAY)
        assert r.pathogen == "influenza_a" and r.stream == "nonsentinel"
        assert (r.date_from, r.date_to) == (date(2025, 1, 1), date(2025, 12, 31))

    def test_indicator_alone_implies_influenza(self):
        assert chart.parse_chart_request("ILI trend in the United States", TODAY).disease == "influenza"

    def test_generic_count_word_is_not_forced_onto_other_diseases(self):
        r = chart.parse_chart_request("dengue cases in Pakistan", TODAY)
        assert (r.disease, r.indicator) == ("dengue", None)

    def test_who_as_an_english_word_is_not_a_source(self):
        assert chart.parse_chart_request("who reported influenza in Pakistan", TODAY).source is None


class TestPlanning:
    def test_defaults_to_total_sentinel_rate_never_a_subtype(self):
        p = chart.plan_series(chart.parse_chart_request("influenza in Pakistan", TODAY), CATALOG)
        (only,) = p.series
        assert (only["indicator"], only["surveillance_stream"], only["pathogen"]) == (
            "influenza_positivity", "sentinel", None)

    def test_rate_comparison_across_countries_is_like_for_like(self):
        p = chart.plan_series(
            chart.parse_chart_request("compare influenza positivity Pakistan vs United States", TODAY),
            CATALOG,
        )
        assert [s["country_code"] for s in p.series] == ["PK", "US"]
        assert {(s["source_slug"], s["indicator"], s["surveillance_stream"]) for s in p.series} == {
            ("who_flunet", "influenza_positivity", "sentinel")}

    def test_counts_are_not_compared_across_countries(self):
        p = chart.plan_series(
            chart.parse_chart_request("compare influenza detections Pakistan and USA", TODAY), CATALOG
        )
        assert len(p.series) == 1
        assert "not compared across countries" in p.reasons[0]

    def test_source_filter(self):
        p = chart.plan_series(chart.parse_chart_request("CDC influenza in the USA", TODAY), CATALOG)
        assert p.series[0]["source_slug"] == "cdc_fluview"

    def test_no_match_is_reported_not_guessed(self):
        p = chart.plan_series(chart.parse_chart_request("measles in India", TODAY), CATALOG)
        assert p.status == "no_match" and p.series == []


class TestExplanation:
    def test_every_number_comes_from_the_points(self):
        item = explorer.catalog_item(row(), TODAY)
        points = [
            {"period": "2026-W44", "value": 10.0, "quality_flags": []},
            {"period": "2026-W45", "value": None, "quality_flags": []},
            {"period": "2026-W46", "value": 12.5, "quality_flags": []},
        ]
        text = chart.explain(item, explorer.summarise(points))
        assert "12.5% (2026-W46)" in text
        assert "up from 10.0% in 2026-W44 (+2.5 percentage points)" in text
        assert "1 of 3 periods have no value" in text


def _fake_rows() -> dict[str, list[dict[str, Any]]]:
    data = [
        {"observation_id": "o1", "period_start": date(2026, 10, 26), "period_end": date(2026, 11, 1),
         "value": Decimal("10"), "numerator": None, "denominator": None, "data_status": "reported",
         "quality_flags": '["derived_by_viruswatch"]', "published_at": None,
         "retrieved_at": datetime(2026, 11, 13, tzinfo=UTC), "source_url": "https://x",
         "non_reporting_provinces": None},
        {"observation_id": "o2", "period_start": date(2026, 11, 2), "period_end": date(2026, 11, 8),
         "value": None, "numerator": None, "denominator": None, "data_status": "missing",
         "quality_flags": "[]", "published_at": None,
         "retrieved_at": datetime(2026, 11, 13, tzinfo=UTC), "source_url": "https://x",
         "non_reporting_provinces": None},
    ]
    return {
        "RESTRICTED_SOURCES": [{"name": "Pakistan NIH Weekly Public Health Bulletin"}],
        "SERIES_CATALOG": CATALOG,
        "SERIES_DATA": data,
    }


def _client(answers):
    conn = FakeConn(answers)
    app = create_app(Settings(environment="test", supabase_db_url=""))

    async def override():
        yield conn

    app.dependency_overrides[public_conn] = override
    return TestClient(app), conn


class TestRoute:
    def test_chart_is_built_from_returned_rows_with_citations_and_limitations(self):
        client, conn = _client(_fake_rows())
        body = client.post("/api/v1/ai/chart", json={"question": "influenza positivity in Pakistan"}).json()
        assert body["status"] == "ok"
        series = body["chart"]["series"]
        assert [p["value"] for p in series[0]["points"]] == [10.0, None]
        assert body["citations"][0]["source"] == "WHO FluNet"
        assert body["citations"][0]["evidence_type"] == "database observations"
        assert any("gaps, not zero" in n for n in body["limitations"])
        assert any("derived by VirusWatch" in n for n in body["limitations"])
        assert body["excluded_sources"] == ["Pakistan NIH Weekly Public Health Bulletin"]
        assert conn.params["SERIES_CATALOG"]["country"] == "PK"

    def test_no_public_data_says_so_and_names_restricted_sources(self):
        answers = _fake_rows()
        answers["SERIES_CATALOG"] = []
        client, _ = _client(answers)
        body = client.post("/api/v1/ai/chart", json={"question": "malaria in Pakistan"}).json()
        assert body["status"] == "no_data"
        assert "chart" not in body
        assert "NIH" in body["message"]

    def test_bar_chart_uses_latest_values_only(self):
        client, _ = _client(_fake_rows())
        body = client.post(
            "/api/v1/ai/chart",
            json={"question": "bar chart compare influenza positivity Pakistan vs United States"},
        ).json()
        assert body["chart"]["type"] == "bar"
        assert {b["label"] for b in body["chart"]["bars"]} == {"Pakistan", "United States"}
        assert all(b["value"] == 10.0 and b["period"] == "2026-W44" for b in body["chart"]["bars"])

    def test_restricted_data_is_never_queried_with_the_viewers_role(self):
        # The route depends on public_conn (role anon), not viewer_conn: RLS hides restricted
        # sources from it even when an administrator asks.
        from app.api.v1 import ai

        src = open(ai.__file__, encoding="utf-8").read()
        assert "async def chart(body: ChartRequestIn, conn: Conn)" in src
        assert "Conn = Annotated[AsyncConnection, Depends(public_conn)]" in src


class TestCalendarDates:
    def test_periods_straddling_the_requested_year_are_dropped_and_counted(self):
        points = [
            {"period": "2025-W01", "period_start": "2024-12-30", "period_end": "2025-01-05"},
            {"period": "2025-W02", "period_start": "2025-01-06", "period_end": "2025-01-12"},
            {"period": "2025-W52", "period_start": "2025-12-22", "period_end": "2025-12-28"},
            {"period": "2026-W01", "period_start": "2025-12-29", "period_end": "2026-01-04"},
        ]
        kept, cut = chart.within_dates(points, date(2025, 1, 1), date(2025, 12, 31))
        assert [p["period"] for p in kept] == ["2025-W02", "2025-W52"]
        assert cut == 2

    def test_open_ended_ranges(self):
        points = [{"period": "x", "period_start": "2026-01-05", "period_end": "2026-01-11"}]
        assert chart.within_dates(points, None, None) == (points, 0)

    def test_route_states_the_exclusion(self):
        answers = _fake_rows()
        answers["SERIES_DATA"] = [
            dict(answers["SERIES_DATA"][0], period_start=date(2025, 12, 29), period_end=date(2026, 1, 4)),
            dict(answers["SERIES_DATA"][0], period_start=date(2025, 12, 22), period_end=date(2025, 12, 28)),
        ]
        client, _ = _client(answers)
        body = client.post(
            "/api/v1/ai/chart", json={"question": "influenza positivity in Pakistan in 2025"}
        ).json()
        assert [p["period"] for p in body["chart"]["series"][0]["points"]] == ["2025-W52"]
        assert any("straddle the requested dates (2025)" in n for n in body["limitations"])
