"""VirusWatch frontend-facing API router (/api/...), used by the Lovable frontend.

Every route reads the database; there is no in-memory or demo fallback. Without a database the
routes answer 503; with empty tables they answer with empty lists.

- /api/summary, /api/freshness, /api/activity, /api/sources   (role service: chosen fields only)
- /api/diseases, /api/diseases/{slug}, /api/diseases/{slug}/series, /api/geographies,
  /api/observations, /api/observations/export, /api/anomalies, /api/reports   (role anon + RLS)
- /api/notifications   (signed-in user, role authenticated + RLS)

Notification preferences and the AI assistant live under /api/v1 only.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.deps import public_conn, require_user, service_conn, user_conn, viewer_conn
from app.api.v1.common import fetch
from app.core.auth import AuthenticatedUser
from app.core.errors import AppError
from app.core.logging_config import get_logger
from app.ingestion.countries import SUPPORTED_COUNTRIES
from app.ingestion.scheduling import overall_freshness
from app.surveillance import queries
from app.surveillance import explorer
from app.surveillance import service as surveillance_service

log = get_logger("frontend_api")
router = APIRouter(prefix="/api", tags=["frontend"])
_ISO2_NAMES = {c.iso2: c.name for c in SUPPORTED_COUNTRIES.values()}

# --- 2. Overview & Dashboard ---


@router.get("/summary", summary="Overview dashboard KPI cards")
async def get_summary(
    conn: Annotated[AsyncConnection, Depends(service_conn)],
    viewer: Annotated[AsyncConnection, Depends(viewer_conn)],
) -> dict[str, Any]:
    """Counts over observations the caller may see (restricted sources count for admins only).
    Nothing here is estimated or filled in."""
    now = datetime.now(UTC)
    counts = (await fetch(viewer, queries.SUMMARY_COUNTS, {}))[0]
    statuses = await _source_statuses(conn, now)
    latest = counts["latest_period_end"]
    return {
        "diseases_monitored": counts["diseases"],
        "regions_represented": counts["regions"],
        "latest_observation_period": latest.isoformat() if latest else None,
        "validated_anomalies": counts["validated_anomalies"],
        # Only sources that are switched on and connected are expected to update; a paused
        # (disabled) source is listed on the Data Sources page, not counted as overdue here.
        "stale_or_incomplete_sources": sum(
            1
            for st in statuses
            if _is_active(st)
            and (st.freshness in _NEEDS_ATTENTION or st.consecutive_failures > 0)
        ),
    }


@router.get("/freshness", summary="Header freshness badges & overview banner")
async def get_freshness(
    conn: Annotated[AsyncConnection, Depends(service_conn)],
) -> dict[str, Any]:
    """Freshness of the data actually held, judged on reporting periods (not download times).

    Surveillance sources publish periodically (weekly for every connected source today); this
    reports the newest period each one has released, never the current time."""
    all_statuses = await _source_statuses(conn, datetime.now(UTC))
    statuses = [st for st in all_statuses if _is_active(st)]
    paused = [st.name for st in all_statuses if st.acquisition in _CONNECTED and not st.enabled]
    periods = [st.latest_reporting_period_end for st in statuses if st.latest_reporting_period_end]
    retrievals = [st.last_successful_run_at for st in statuses if st.last_successful_run_at]
    published = [st.latest_source_published_at for st in statuses if st.latest_source_published_at]
    frequencies = sorted({st.reporting_frequency for st in statuses if st.reporting_frequency})
    latest_period = max(periods) if periods else None
    noun = "Week" if frequencies == ["weekly"] else "Period"
    return {
        "last_successful_retrieval": max(retrievals) if retrievals else None,
        "last_source_publication_date": max(published) if published else None,
        "current_reporting_period": (
            f"{noun} ending {latest_period.isoformat()}" if latest_period else None
        ),
        "latest_reporting_period_end": latest_period,
        "freshness_status": overall_freshness([st.freshness for st in statuses]),
        "missing_or_delayed_sources": [
            st.name for st in statuses if st.freshness in _NEEDS_ATTENTION
        ],
        "reporting_cadence": ", ".join(frequencies) or None,
        # Connected but switched off: not fetched, so not counted as delayed. Their stored data
        # can still be shown with its own (old) reporting period.
        "paused_sources": paused,
        "sources": [
            {
                "slug": st.slug,
                "name": st.name,
                "reporting_frequency": st.reporting_frequency,
                "latest_reporting_period_end": st.latest_reporting_period_end,
                "freshness": st.freshness,
            }
            for st in statuses
        ],
    }


@router.get("/activity", summary="Recent surveillance event feed on Overview")
async def get_activity(
    conn: Annotated[AsyncConnection, Depends(service_conn)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[dict[str, Any]]:
    """Recent data fetches, straight from the ingestion run log."""
    rows = await fetch(conn, queries.RECENT_RUNS, {"limit": limit})
    return [activity_event(row) for row in rows]


_TRIGGER_LABELS = {
    "scheduled": "Scheduled",
    "manual": "Manual",
    "backfill": "Backfill",
    "test": "Test",
}


def activity_event(row: Any) -> dict[str, Any]:
    name, status = row["name"], row["status"]
    how = _TRIGGER_LABELS.get(row["triggered_by"], "Manual")
    period = (
        f" Newest reporting period ends {row['latest_period_end']}."
        if row["latest_period_end"]
        else ""
    )
    changed = (row["records_inserted"] or 0) + (row["records_updated"] or 0)
    if status in ("succeeded", "partial") and changed:
        kind, title = "data_updated", f"{name}: new data ingested"
        detail = (
            f"{how} fetch: {row['records_inserted']} new and {row['records_updated']} revised "
            f"observations.{period}"
        )
        if status == "partial":
            detail += " Some source rows were rejected."
    elif status in ("succeeded", "partial", "skipped_unchanged"):
        kind, title = "source_checked", f"{name}: checked, no new data"
        detail = f"{how} fetch: the publisher has not released anything new since the last fetch."
    else:
        kind, title = "fetch_failed", f"{name}: fetch failed"
        detail = f"{how} fetch failed; previously ingested data is unchanged."
    return {
        "id": row["run_id"],
        "kind": kind,
        "title": title,
        "detail": detail,
        "occurred_at": row["occurred_at"],
    }


# --- 3. Diseases & Trajectories ---
#
# Everything below reads the database (role `anon` unless stated, so row-level security applies).
# There is no fallback data: an empty table gives an empty list, a missing database a 503.

# anon for visitors; authenticated (+RLS) for signed-in users, so admins see restricted sources.
ViewerConn = Annotated[AsyncConnection, Depends(viewer_conn)]
# Always anon: exports never include restricted sources, whoever asks.
PublicConn = Annotated[AsyncConnection, Depends(public_conn)]
_IDENTIFIER = re.compile(r"^[a-z0-9_]{1,64}$")
_ACRONYMS = frozenset(
    {"ili", "sari", "afp", "alri", "tb", "hiv", "aids", "vh", "avh", "ad", "awd", "cl", "nt",
     "crs", "rsv", "covid", "a", "b", "c", "d", "e", "h1n1", "h3n2", "us"}
)
_LEVELS = {"country": "national", "admin1": "province", "admin2": "district", "admin3": "subdistrict"}


def display_identifier(identifier: str | None) -> str | None:
    """Readable label for a stored identifier, e.g. 'ili_syndrome' -> 'ILI Syndrome'."""
    if not identifier:
        return identifier
    return " ".join(
        part.upper() if part in _ACRONYMS else part.capitalize() for part in identifier.split("_")
    )


def _identifier_or_404(slug: str) -> str:
    identifier = slug.strip().lower().replace("-", "_")
    if not _IDENTIFIER.match(identifier):
        raise AppError(404, "not_found", "No stored data for this disease.")
    return identifier


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None


def disease_item(row: Any) -> dict[str, Any]:
    sources, countries = list(row["source_names"]), list(row["countries"])
    return {
        "id": row["disease"],
        "slug": row["disease"],
        "name": display_identifier(row["disease"]),
        "category": None,  # not recorded in the database; never guessed
        "description": (
            f"{row['observation_count']} stored observations from {', '.join(sources)} "
            f"({', '.join(countries)}), reporting periods {_iso(row['first_period_start'])} "
            f"to {_iso(row['latest_period_end'])}."
        ),
        "observation_count": row["observation_count"],
        "sources": sources,
        "countries": countries,
        "indicators": list(row["indicators"]),
        "latest_period_end": row["latest_period_end"],
    }


@router.get("/diseases", summary="Diseases with stored observations")
async def get_diseases(conn: ViewerConn) -> list[dict[str, Any]]:
    """Only diseases that have observations in the database, most data first."""
    return [disease_item(r) for r in await fetch(conn, queries.DISEASES, {"disease": None})]


@router.get("/diseases/{slug}", summary="Disease detail page")
async def get_disease(slug: str, conn: ViewerConn) -> dict[str, Any]:
    rows = await fetch(conn, queries.DISEASES, {"disease": _identifier_or_404(slug)})
    if not rows:
        raise AppError(404, "not_found", "No stored data for this disease.")
    return disease_item(rows[0])


@router.get("/diseases/{slug}/series", summary="One stored time series for a disease")
async def get_disease_series(
    slug: str,
    conn: ViewerConn,
    country: Annotated[str | None, Query(pattern=r"^[A-Za-z]{2}$")] = None,
    indicator: Annotated[str | None, Query(pattern=r"^[a-z0-9_]{1,64}$")] = None,
    source: Annotated[str | None, Query(pattern=r"^[a-z0-9_]{1,64}$")] = None,
) -> list[dict[str, Any]]:
    """Points of ONE series (source x geography x disease x pathogen x indicator x stream x unit).
    Without filters: the total (not a subtype), preferring a rate, the sentinel stream, then the
    most stored values (explorer.default_rank). Each point names its series.
    Missing periods stay null, never zero. Use /api/series to list every series."""
    catalog = await fetch(
        conn,
        queries.SERIES_CATALOG,
        _catalog_params(
            disease=_identifier_or_404(slug), source=source, country=country, indicator=indicator
        ),
    )
    if not catalog:
        return []
    chosen = min(catalog, key=explorer.default_rank)
    rows = await fetch(conn, queries.SERIES_DATA, _series_params(explorer.series_key(chosen)))
    title = explorer.series_title(chosen)
    return [
        {
            **explorer.point_item(r, chosen["reporting_frequency"]),
            "unit": chosen["unit"],
            "series_title": title,
            "country": chosen["country_name"],
            "indicator": chosen["indicator"],
            "pathogen": chosen["pathogen"],
            "surveillance_stream": chosen["surveillance_stream"],
            "source_name": chosen["source_name"],
            "source_access": chosen["source_access"],
        }
        for r in rows
    ]


# --- 3b. Series explorer: catalog, points, heatmap, completeness ---

_Ident = Annotated[str | None, Query(pattern=r"^[a-z0-9_]{1,64}$")]
_Uuid = Annotated[
    str | None,
    Query(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"),
]
_Text = Annotated[str | None, Query(max_length=64)]


def _catalog_params(
    *,
    disease: str | None = None,
    source: str | None = None,
    country: str | None = None,
    indicator: str | None = None,
    geography_id: str | None = None,
) -> dict[str, Any]:
    return {
        "disease": disease,
        "source": source,
        "country": country.upper() if country else None,
        "indicator": indicator,
        "geography_id": geography_id,
    }


def _series_params(
    key: dict[str, Any], date_from: date | None = None, date_to: date | None = None
) -> dict[str, Any]:
    return {
        "source": key["source"],
        "geography_id": key["geography_id"],
        "disease": key["disease"],
        "pathogen": key["pathogen"],
        "indicator": key["indicator"],
        "stream": key["stream"],
        "unit": key["unit"],
        "date_from": date_from,
        "date_to": date_to,
        "limit": 5000,
    }


@router.get("/series", summary="Every stored series the caller may see")
async def list_series(
    conn: ViewerConn,
    disease: _Ident = None,
    source: _Ident = None,
    country: Annotated[str | None, Query(pattern=r"^[A-Za-z]{2}$")] = None,
    indicator: _Ident = None,
    geography_id: _Uuid = None,
) -> list[dict[str, Any]]:
    """Series with coverage (periods stored, with a value, missing, expected, absent),
    freshness of the newest period, source, unit and geographic level."""
    rows = await fetch(
        conn,
        queries.SERIES_CATALOG,
        _catalog_params(
            disease=disease, source=source, country=country, indicator=indicator,
            geography_id=geography_id,
        ),
    )
    today = datetime.now(UTC).date()
    return [explorer.catalog_item(r, today) for r in rows]


async def _one_series(conn: AsyncConnection, key: dict[str, Any]) -> Any:
    rows = await fetch(
        conn,
        queries.SERIES_CATALOG,
        _catalog_params(
            disease=key["disease"], source=key["source"], indicator=key["indicator"],
            geography_id=key["geography_id"],
        ),
    )
    for row in rows:
        if explorer.series_key(row) == key:
            return row
    raise AppError(404, "not_found", "No such series, or it is not visible to you.")


@router.get("/series/points", summary="Points of exactly one series, with summary and limitations")
async def series_points_route(
    conn: ViewerConn,
    source: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,64}$")],
    geography_id: Annotated[str, Query(pattern=r"^[0-9a-fA-F-]{36}$")],
    disease: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,64}$")],
    indicator: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,64}$")],
    pathogen: _Ident = None,
    stream: Annotated[str | None, Query(pattern=r"^(sentinel|nonsentinel|undefined)$")] = None,
    unit: _Text = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    key = {
        "source": source, "geography_id": geography_id, "disease": disease, "pathogen": pathogen,
        "indicator": indicator, "stream": stream, "unit": unit,
    }
    row = await _one_series(conn, key)
    series = explorer.catalog_item(row, datetime.now(UTC).date())
    data = await fetch(conn, queries.SERIES_DATA, _series_params(key, date_from, date_to))
    points = [explorer.point_item(r, row["reporting_frequency"]) for r in data]
    return {
        "series": series,
        "points": points,
        "summary": explorer.summarise(points),
        "limitations": explorer.limitations(series, points),
    }


@router.get("/heatmap", summary="All diseases/pathogens of one source x geography x indicator")
async def heatmap_route(
    conn: ViewerConn,
    source: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,64}$")],
    geography_id: Annotated[str, Query(pattern=r"^[0-9a-fA-F-]{36}$")],
    indicator: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,64}$")],
    stream: Annotated[str | None, Query(pattern=r"^(sentinel|nonsentinel|undefined)$")] = None,
    unit: _Text = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    """Like-for-like only: one source, geography, indicator, stream and unit. A cell is null when
    no row is stored for that period; a stored missing value keeps data_status 'missing'."""
    catalog = await fetch(
        conn, queries.SERIES_CATALOG,
        _catalog_params(source=source, indicator=indicator, geography_id=geography_id),
    )
    matching = [
        r for r in catalog if r["surveillance_stream"] == stream and r["unit"] == unit
    ]
    if not matching:
        raise AppError(404, "not_found", "No such series group, or it is not visible to you.")
    rows = await fetch(
        conn,
        queries.HEATMAP,
        {
            "source": source, "geography_id": geography_id, "indicator": indicator,
            "stream": stream, "unit": unit, "date_from": date_from, "date_to": date_to,
        },
    )
    first = matching[0]
    return {
        "source": {"slug": first["source_slug"], "name": first["source_name"],
                   "access": first["source_access"]},
        "geography": first["region_name"] or first["country_name"],
        "indicator": indicator,
        "indicator_label": explorer.label(indicator),
        "surveillance_stream": stream,
        "unit": unit,
        **explorer.heatmap(rows, first["reporting_frequency"]),
    }


@router.get("/completeness", summary="Reporting completeness per series (and per province)")
async def completeness_route(
    conn: ViewerConn,
    source: Annotated[str, Query(pattern=r"^[a-z0-9_]{1,64}$")],
    geography_id: Annotated[str, Query(pattern=r"^[0-9a-fA-F-]{36}$")],
) -> dict[str, Any]:
    catalog = await fetch(
        conn, queries.SERIES_CATALOG, _catalog_params(source=source, geography_id=geography_id)
    )
    if not catalog:
        raise AppError(404, "not_found", "No data for this source and geography you can see.")
    provinces = await fetch(
        conn, queries.PROVINCE_REPORTING, {"source": source, "geography_id": geography_id}
    )
    today = datetime.now(UTC).date()
    frequency = catalog[0]["reporting_frequency"]
    return {
        "series": [explorer.catalog_item(r, today) for r in catalog],
        "province_reporting": explorer.province_reporting(provinces, frequency),
    }


# --- 4. Geographic Explorer ---


@router.get("/geographies", summary="Geographies that have stored observations")
async def get_geographies(conn: ViewerConn) -> list[dict[str, Any]]:
    rows = await fetch(conn, queries.GEOGRAPHIES, {})
    return [
        {
            "id": r["geography_id"],
            "name": r["region_name"] or r["country_name"],
            "level": _LEVELS.get(r["geographic_resolution"], r["geographic_resolution"]),
            "country": r["country_name"],
            "parent_name": r["country_name"] if r["region_name"] else None,
            "observation_count": r["observation_count"],
            "latest_period_end": r["latest_period_end"],
        }
        for r in rows
    ]


# --- 5. Surveillance Observations & Table ---

_SORTS = {
    "period_start": "period_start",
    "disease_name": "disease",
    "geography_name": "geography",
    "indicator": "indicator",
    "value": "value",
    "source": "source",
    "source_publication_date": "published_at",
}
DataStatus = Literal["reported", "provisional", "revised", "estimated", "missing"]


def _as_identifier(value: str | None) -> str | None:
    cleaned = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return cleaned if _IDENTIFIER.match(cleaned) else None


def _clean(value: str | None) -> str | None:
    return value.strip()[:200] if value and value.strip() else None


def _observation_params(
    *,
    disease: str | None,
    geography: str | None,
    indicator: str | None,
    source: str | None,
    quality: str | None,
    period_from: date | None,
    period_to: date | None,
    q: str | None,
    sort: str | None,
    order: str | None,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    return {
        "country": None,
        "disease": _as_identifier(disease),
        "indicator": _as_identifier(indicator),
        "stream": None,
        "geography": _clean(geography),
        "source": _clean(source),
        "data_status": quality,
        "q": _clean(q),
        "date_from": period_from,
        "date_to": period_to,
        "sort": _SORTS.get(sort or "", "period_start"),
        "order": "asc" if order == "asc" else "desc",
        "limit": limit,
        "offset": offset,
    }


def observation_item(r: Any) -> dict[str, Any]:
    return {
        "id": r["observation_id"],
        "disease_id": r["disease"],
        "disease_name": display_identifier(r["disease"]),
        "geography_id": r["geography_id"],
        "geography_name": r["region_name"] or r["country_name"],
        "geographic_level": _LEVELS.get(r["geographic_resolution"], r["geographic_resolution"]),
        "indicator": display_identifier(r["indicator"]),
        "value": _num(r["value"]),
        "unit": r["unit"],
        "denominator": _num(r["denominator"]),
        "period_start": r["period_start"],
        "period_end": r["period_end"],
        "source_id": r["source_slug"],
        "source_name": r["source_name"],
        "source_url": r["source_url"],
        "source_publication_date": r["published_at"],
        "retrieved_at": r["retrieved_at"],
        "quality_status": r["data_status"],
    }


@router.get("/observations", summary="Stored observations (paginated)")
async def get_observations(
    conn: ViewerConn,
    page: int = Query(default=1, ge=1, le=100_000),
    page_size: int = Query(default=25, ge=1, le=200),
    disease: Annotated[str | None, Query(max_length=120)] = None,
    geography: Annotated[str | None, Query(max_length=120)] = None,
    indicator: Annotated[str | None, Query(max_length=120)] = None,
    source: Annotated[str | None, Query(max_length=120)] = None,
    quality: DataStatus | None = None,
    period_from: date | None = None,
    period_to: date | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: str | None = None,
    order: str | None = None,
) -> dict[str, Any]:
    params = _observation_params(
        disease=disease, geography=geography, indicator=indicator, source=source,
        quality=quality, period_from=period_from, period_to=period_to, q=q, sort=sort,
        order=order, limit=page_size, offset=(page - 1) * page_size,
    )
    rows = await fetch(conn, queries.OBSERVATIONS, params)
    return {
        "items": [observation_item(r) for r in rows],
        "total": int(rows[0]["total_count"]) if rows else 0,
        "page": page,
        "page_size": page_size,
    }


EXPORT_LIMIT = 50_000
_EXPORT_COLUMNS = [
    "id", "disease_name", "geography_name", "geographic_level", "indicator", "value", "unit",
    "denominator", "period_start", "period_end", "source_name", "source_url",
    "source_publication_date", "retrieved_at", "quality_status",
]
# Appended (raw) columns: series identity and attribution the publisher's terms ask for.
_EXPORT_RAW_COLUMNS = [
    "pathogen", "surveillance_stream", "numerator", "source_publisher", "license_name",
]
_CSV_FORMULA = re.compile(r"^[\t\r ]*[=+\-@]")


def _csv_cell(value: Any) -> Any:
    """Blank for null (never 0); text that a spreadsheet would run as a formula is quoted."""
    if value is None:
        return ""
    value = _iso(value)
    if isinstance(value, str) and _CSV_FORMULA.match(value):
        return "'" + value
    return value


@router.get("/observations/export", summary="CSV download of stored observations")
async def export_observations(
    conn: PublicConn,
    disease: Annotated[str | None, Query(max_length=120)] = None,
    geography: Annotated[str | None, Query(max_length=120)] = None,
    indicator: Annotated[str | None, Query(max_length=120)] = None,
    source: Annotated[str | None, Query(max_length=120)] = None,
    quality: DataStatus | None = None,
    period_from: date | None = None,
    period_to: date | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: str | None = None,
    order: str | None = None,
) -> Response:
    """The complete filtered dataset (same filters and sort as /observations), up to 50,000 rows.
    Blank values stay blank (never 0). Always role `anon`: restricted sources are never exported,
    whoever asks (X-Restricted-Excluded: true). X-Truncated says whether rows were cut off."""
    params = _observation_params(
        disease=disease, geography=geography, indicator=indicator, source=source,
        quality=quality, period_from=period_from, period_to=period_to, q=q, sort=sort,
        order=order, limit=EXPORT_LIMIT, offset=0,
    )
    rows = await fetch(conn, queries.OBSERVATIONS, params)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(_EXPORT_COLUMNS + _EXPORT_RAW_COLUMNS)
    for r in rows:
        item = observation_item(r)
        writer.writerow(
            [_csv_cell(item[c]) for c in _EXPORT_COLUMNS]
            + [_csv_cell(_num(r[c]) if c == "numerator" else r[c]) for c in _EXPORT_RAW_COLUMNS]
        )
    total = int(rows[0]["total_count"]) if rows else 0
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=viruswatch_observations.csv",
            "X-Total-Count": str(total),
            "X-Exported-Count": str(len(rows)),
            "X-Truncated": "true" if total > len(rows) else "false",
            "X-Restricted-Excluded": "true",
        },
    )


# --- 6. Statistical Anomalies ---

_FLAGGED = frozenset({"elevated", "possible_anomaly"})


def anomaly_item(r: Any) -> dict[str, Any]:
    observed, baseline = _num(r["observed_value"]), _num(r["baseline_value"])
    direction = magnitude = None
    if observed is not None and baseline is not None:
        direction = "increase" if observed > baseline else "decrease" if observed < baseline else "none"
        if baseline:
            magnitude = f"{(observed - baseline) / abs(baseline) * 100:+.0f}%"
    return {
        "id": r["analysis_id"],
        "disease_name": display_identifier(r["disease"]),
        "geography_name": r["region_name"] or r["country_name"],
        "geographic_level": _LEVELS.get(r["geographic_resolution"], r["geographic_resolution"]),
        "indicator": display_identifier(r["indicator"]),
        "surveillance_stream": r["surveillance_stream"],
        "period_start": r["period_start"],
        "period_end": r["period_end"],
        "observed_value": observed,
        "baseline_value": baseline,
        "unit": None,
        "direction": direction,
        "magnitude": magnitude,
        "detection_method": f"{r['analysis_type']} ({r['methodology_version']})",
        "threshold": _num(r["threshold"]),
        "score": _num(r["score"]),
        # A statistical screening result, never an outbreak confirmation.
        "status": r["status"],
        "interpretation": r["explanation"],
        "limitations": r["limitations"],
        "source_quality": None,
        "source_freshness": r["latest_observation_end"],
        "created_at": r["computed_at"],
        "history": None,
    }


@router.get("/anomalies", summary="Statistical flags from stored analysis results")
async def get_anomalies(conn: ViewerConn) -> list[dict[str, Any]]:
    """Latest result per series whose status is `elevated` or `possible_anomaly`. Results under
    review or rejected are hidden by row-level security. These are not confirmed outbreaks.
    Each carries the last 26 periods of its own series, when exactly one stored series matches."""
    rows = await fetch(
        conn,
        queries.LATEST_ANALYSES,
        {"country": None, "disease": None, "indicator": None, "stream": None},
    )
    # One card per SERIES: several detection methods flagging the same series are one finding,
    # listed under detection_methods (nothing is dropped, nothing is double-counted).
    by_series: dict[tuple[Any, ...], list[Any]] = {}
    for r in rows:
        if r["status"] in _FLAGGED:
            key = (r["geography_id"], r["disease"], r["pathogen"], r["indicator"],
                   r["surveillance_stream"])
            by_series.setdefault(key, []).append(r)
    flagged = []
    for group in by_series.values():
        group.sort(key=_flag_priority)
        item = anomaly_item(group[0])
        item["detection_methods"] = [_method_item(r) for r in group]
        item["detection_method"] = "; ".join(m["method"] for m in item["detection_methods"])
        item["history"], item["unit"], item["source_name"] = await _anomaly_history(conn, group[0])
        flagged.append(item)
    return sorted(flagged, key=lambda a: (a["period_end"] or date.min), reverse=True)


_SEVERITY = {"possible_anomaly": 0, "elevated": 1}


def _flag_priority(r: Any) -> tuple[Any, ...]:
    """Most severe status first, then the most recent period, then a stable method order."""
    return (_SEVERITY.get(r["status"], 9), -(r["period_end"].toordinal()), r["analysis_type"])


def _method_item(r: Any) -> dict[str, Any]:
    return {
        "method": f"{r['analysis_type']} ({r['methodology_version']})",
        "analysis_type": r["analysis_type"],
        "status": r["status"],
        "period_start": r["period_start"],
        "period_end": r["period_end"],
        "observed_value": _num(r["observed_value"]),
        "baseline_value": _num(r["baseline_value"]),
        "score": _num(r["score"]),
        "threshold": _num(r["threshold"]),
        "explanation": r["explanation"],
        "computed_at": r["computed_at"],
    }


async def _anomaly_history(conn: AsyncConnection, analysis: Any) -> tuple[Any, Any, Any]:
    catalog = await fetch(
        conn,
        queries.SERIES_CATALOG,
        _catalog_params(
            disease=analysis["disease"], indicator=analysis["indicator"],
            geography_id=analysis["geography_id"],
        ),
    )
    same = [
        c for c in catalog
        if c["pathogen"] == analysis["pathogen"]
        and c["surveillance_stream"] == analysis["surveillance_stream"]
    ]
    if len(same) != 1:  # ambiguous (or none): never guess which source the result came from
        return None, None, None
    row = same[0]
    end_ = analysis["period_end"]
    data = await fetch(
        conn,
        queries.SERIES_DATA,
        _series_params(explorer.series_key(row), end_ - timedelta(weeks=26), end_),
    )
    points = [explorer.point_item(d, row["reporting_frequency"]) for d in data]
    history = [
        {"period": p["period"], "period_start": p["period_start"], "period_end": p["period_end"],
         "value": p["value"], "unit": row["unit"]}
        for p in points
    ]
    return history, row["unit"], row["source_name"]


# --- 7. Reports & Bulletins ---


def report_item(r: Any) -> dict[str, Any]:
    country = _ISO2_NAMES.get(r["country_code"] or "", r["country_code"])
    return {
        "id": r["id"],
        "title": r["title"],
        "summary": r["summary"],
        "organization": r["publisher"],
        "publication_date": r["published_at"],
        "geographic_scope": country,
        "reporting_period": r["reporting_period"],
        "document_type": display_identifier(r["document_type"]),
        "authority_level": r["authority_level"],
        "disease": display_identifier(r["disease"]),
        "source_url": r["source_url"],
        "download_url": r["source_url"],
    }


@router.get("/reports", summary="Approved source documents")
async def get_reports(conn: ViewerConn) -> list[dict[str, Any]]:
    """Documents a reviewer approved (the RAG document store). Nothing else is listed."""
    return [report_item(r) for r in await fetch(conn, queries.DOCUMENTS, {"limit": 200})]


# --- 8. Notifications ---
# Preferences are read and saved through /api/v1/me/notifications and
# /api/v1/me/notifications/preferences (consent, verified email and schedule rules live there).


@router.get("/notifications", summary="The signed-in user's notifications")
async def get_notifications(
    user: Annotated[AuthenticatedUser, Depends(require_user)],
    conn: Annotated[AsyncConnection, Depends(user_conn)],
) -> list[dict[str, Any]]:
    rows = await fetch(conn, queries.MY_NOTIFICATIONS, {"user_id": str(user.id), "limit": 100})
    return [
        {
            "id": r["id"],
            "type": r["notification_type"],
            "disease": display_identifier(r["disease"]),
            "geography": r["geography"],
            "evidence_summary": r["subject"],
            "citations": [],
            "created_at": r["created_at"],
            "sent_at": r["sent_at"],
            "delivery_status": r["status"],
        }
        for r in rows
    ]


# --- 9. Data Sources & Ingestion Pipelines ---


@router.get("/sources", summary="Data Sources status page")
async def get_sources(
    conn: Annotated[AsyncConnection, Depends(service_conn)],
    viewer: ViewerConn,
) -> list[dict[str, Any]]:
    """Every registered source with its real fetch schedule, last fetch and latest reporting
    period. Coverage lists come from stored observations. Error text is never exposed here.

    For a restricted source, the diseases and geographies it covers are derived from data only
    administrators may see, so they are listed for administrators only; everyone sees that the
    source exists, its status, row count and latest period."""
    statuses = await _source_statuses(conn, datetime.now(UTC))
    coverage = {r["source_id"]: r for r in await fetch(conn, queries.SOURCE_COVERAGE, {})}
    admin = (await fetch(viewer, queries.VIEWER_IS_ADMIN, {}))[0]["is_admin"]
    return [
        source_card(
            st,
            coverage.get(st.source_id)
            if admin or st.access_level != "restricted"
            else None,
        )
        for st in statuses
    ]


_CONNECTED = frozenset({"automatic", "manual_upload"})


def _is_active(st: Any) -> bool:
    """Connected to a publisher (or to placed files) AND switched on: expected to update."""
    return st.acquisition in _CONNECTED and bool(st.enabled)
_NEEDS_ATTENTION = frozenset({"delayed", "stale", "no_data"})


async def _source_statuses(conn: AsyncConnection, now: datetime) -> list[Any]:
    return surveillance_service.source_statuses(await fetch(conn, queries.SOURCE_STATUS, {}), now)


def _label(identifier: str) -> str:
    return identifier.replace("_", " ").strip().capitalize()


def source_card(st: Any, coverage: Any) -> dict[str, Any]:
    return {
        "id": st.slug,
        "slug": st.slug,
        "name": st.name,
        "organization": st.publisher,
        "url": st.source_url,
        "supported_geographies": list(coverage["geographies"]) if coverage else [],
        "supported_indicators": [_label(d) for d in coverage["diseases"]] if coverage else [],
        "last_successful_ingestion": st.last_successful_run_at,
        "last_attempted_ingestion": st.last_attempt_at,
        "last_run_status": st.last_run_status,
        "freshness_status": st.freshness,
        "ingestion_error": None,
        "record_count": st.observation_count,
        "enabled": st.enabled,
        "reporting_frequency": st.reporting_frequency,
        "update_cadence": st.update_cadence,
        "acquisition": st.acquisition,
        "auto_fetch": st.auto_fetch,
        "fetch_interval_minutes": st.fetch_interval_minutes,
        "next_scheduled_fetch": st.next_fetch_at,
        "next_fetch_overdue": st.next_fetch_overdue,
        "consecutive_failures": st.consecutive_failures,
        "latest_reporting_period_end": st.latest_reporting_period_end,
        "latest_source_published_at": st.latest_source_published_at,
        "terms_verified": st.terms_verified,
        "licence_review_status": st.licence_review_status,
        "access_level": st.access_level,
        "license_name": st.license_name,
        "license_url": st.license_url,
    }


# --- 10. AI Assistant ---
# Served only by POST /api/v1/ai/ask (app/api/v1/ai.py): answers are grounded in stored
# observations and approved documents. The former /api/ai/ask and /api/ai/ask/stream routes here
# returned canned answers with invented figures and fixed citations when Gemini was unavailable;
# they were removed (2026-11-13) rather than kept as a fallback.
