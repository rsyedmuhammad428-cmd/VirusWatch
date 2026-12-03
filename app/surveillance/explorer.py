"""Series explorer: catalog, points, heatmap, completeness and chart summaries (no I/O).

Used by the /api/series* routes and by AI Chart Intelligence, so a chart and its explanation
are always built from the same rows by the same code.

Integrity rules enforced here:
  * One series = source x geography x disease x pathogen x indicator x stream x unit. Points
    of different series are never merged into one line.
  * A missing value stays None (never 0). Its data_status ('missing', 'reported', 'revised', ...)
    and quality flags travel with the point, including NIH 'not reported' provinces.
  * Summaries are computed only from returned points; nothing is estimated or interpolated.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

from app.ingestion.scheduling import classify_freshness

_LEVELS = {"country": "national", "admin1": "province", "admin2": "district", "admin3": "subdistrict"}
_ACRONYMS = frozenset(
    {"ili", "sari", "afp", "alri", "tb", "hiv", "aids", "vh", "avh", "ad", "awd", "cl", "nt",
     "crs", "rsv", "covid", "a", "b", "c", "d", "e", "h1n1", "h3n2", "h1n1pdm09", "cchf", "vl",
     "us", "pct"}
)
SERIES_KEY = ("source", "geography_id", "disease", "pathogen", "indicator", "stream", "unit")


def label(identifier: str | None) -> str | None:
    if not identifier:
        return identifier
    return " ".join(
        part.upper() if part in _ACRONYMS else part.capitalize() for part in identifier.split("_")
    )


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date | datetime) else value


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None


def _json_list(value: Any) -> list[str]:
    if value in (None, "", "null"):
        return []
    parsed = json.loads(value) if isinstance(value, str) else value
    return [str(x) for x in parsed] if isinstance(parsed, list) else []


def series_key(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "source": row["source_slug"],
        "geography_id": row["geography_id"],
        "disease": row["disease"],
        "pathogen": row["pathogen"],
        "indicator": row["indicator"],
        "stream": row["surveillance_stream"],
        "unit": row["unit"],
    }


def expected_periods(frequency: str | None, first: date | None, last: date | None) -> int | None:
    """Periods a weekly series should contain between its first and last period, or None when
    the cadence is not weekly (no expectation is invented for other cadences)."""
    if frequency != "weekly" or first is None or last is None:
        return None
    return max(1, ((last - first).days + 1) // 7)


def default_rank(row: Mapping[str, Any]) -> tuple[int, int, int, int]:
    """Order for picking a default series to show: the total (not a subtype), a rate rather than
    a count (counts depend on testing volume), the sentinel stream, then the most values."""
    stream_rank = {"sentinel": 0, "undefined": 1, "nonsentinel": 2}.get(row["surveillance_stream"], 3)
    return (
        0 if row["pathogen"] is None else 1,
        0 if row["unit"] == "percent" else 1,
        stream_rank,
        -int(row["n_values"]),
    )


def series_title(row: Mapping[str, Any]) -> str:
    parts = [label(row["indicator"])]
    if row.get("pathogen"):
        parts.append(f"[{label(row['pathogen'])}]")
    stream = row.get("surveillance_stream")
    if stream and stream != "undefined":
        parts.append(f"({stream})")
    place = row.get("region_name") or row.get("country_name")
    return f"{label(row['disease'])} · {' '.join(p for p in parts if p)} · {place}"


def catalog_item(row: Mapping[str, Any], today: date) -> dict[str, Any]:
    first, last = row["first_period_start"], row["last_period_end"]
    expected = expected_periods(row["reporting_frequency"], first, last)
    return {
        "key": series_key(row),
        "title": series_title(row),
        "disease": row["disease"],
        "disease_label": label(row["disease"]),
        "pathogen": row["pathogen"],
        "indicator": row["indicator"],
        "indicator_label": label(row["indicator"]),
        "indicator_type": row["indicator_type"],
        "surveillance_stream": row["surveillance_stream"],
        "unit": row["unit"],
        "source": {
            "slug": row["source_slug"],
            "name": row["source_name"],
            "publisher": row["source_publisher"],
            "url": row["source_page_url"],
            "access": row["source_access"],
            "reporting_frequency": row["reporting_frequency"],
        },
        "geography": {
            "id": row["geography_id"],
            "country_code": row["country_code"],
            "name": row["region_name"] or row["country_name"],
            "level": _LEVELS.get(row["geographic_resolution"], row["geographic_resolution"]),
        },
        "coverage": {
            "first_period_start": _iso(first),
            "last_period_end": _iso(last),
            "periods_stored": row["n_rows"],
            "periods_with_value": row["n_values"],
            "periods_missing": row["n_missing"],
            "periods_flagged": row["n_flagged"],
            "periods_expected": expected,
            "periods_absent": (expected - row["n_rows"]) if expected is not None else None,
        },
        "freshness": classify_freshness(row["reporting_frequency"], last, today),
        "last_retrieved_at": _iso(row["last_retrieved_at"]),
    }


def period_label(start: date, frequency: str | None) -> str:
    if frequency in (None, "weekly"):
        year, week, _ = start.isocalendar()
        return f"{year}-W{week:02d}"
    return start.isoformat()


def point_item(row: Mapping[str, Any], frequency: str | None) -> dict[str, Any]:
    return {
        "observation_id": row["observation_id"],
        "period": period_label(row["period_start"], frequency),
        "period_start": _iso(row["period_start"]),
        "period_end": _iso(row["period_end"]),
        "value": _num(row["value"]),
        "numerator": _num(row["numerator"]),
        "denominator": _num(row["denominator"]),
        "data_status": row["data_status"],
        "quality_flags": _json_list(row["quality_flags"]),
        "not_reported_provinces": _json_list(row["non_reporting_provinces"]),
        "retrieved_at": _iso(row["retrieved_at"]),
        "source_url": row["source_url"],
    }


def summarise(points: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Facts computed from the points alone. Missing values are counted, never filled."""
    valued = [p for p in points if p["value"] is not None]
    summary: dict[str, Any] = {
        "periods": len(points),
        "periods_with_value": len(valued),
        "periods_without_value": len(points) - len(valued),
        "first_period": points[0]["period"] if points else None,
        "last_period": points[-1]["period"] if points else None,
        "latest": None,
        "previous": None,
        "change": None,
        "change_pct": None,
        "minimum": None,
        "maximum": None,
        "periods_with_flags": sum(1 for p in points if p["quality_flags"]),
    }
    if not valued:
        return summary
    latest = valued[-1]
    summary["latest"] = {"period": latest["period"], "value": latest["value"]}
    if len(valued) > 1:
        prev = valued[-2]
        summary["previous"] = {"period": prev["period"], "value": prev["value"]}
        summary["change"] = latest["value"] - prev["value"]
        if prev["value"]:
            summary["change_pct"] = round((latest["value"] - prev["value"]) / abs(prev["value"]) * 100, 1)
    lo = min(valued, key=lambda p: p["value"])
    hi = max(valued, key=lambda p: p["value"])
    summary["minimum"] = {"period": lo["period"], "value": lo["value"]}
    summary["maximum"] = {"period": hi["period"], "value": hi["value"]}
    return summary


def limitations(series: Mapping[str, Any], points: Sequence[Mapping[str, Any]]) -> list[str]:
    """Plain statements about what the chart can and cannot show, from the data itself."""
    notes: list[str] = []
    missing = sum(1 for p in points if p["value"] is None)
    if missing:
        notes.append(
            f"{missing} of {len(points)} periods have no value (shown as gaps, not zero)."
        )
    absent = series["coverage"]["periods_absent"]
    if absent:
        notes.append(f"{absent} expected weekly periods are not stored at all for this series.")
    flags = sorted({f for p in points for f in p["quality_flags"]})
    if "total_excludes_non_reporting" in flags:
        provinces = sorted({x for p in points for x in p["not_reported_provinces"]})
        notes.append(
            "Totals exclude provinces that did not report"
            + (f" ({', '.join(provinces)})" if provinces else "")
            + "; they are not complete national figures."
        )
    if "derived_by_viruswatch" in flags:
        notes.append("Positivity is derived by VirusWatch from the source's positives and tests.")
    if series["indicator_type"] == "other" or "suspected" in (series["indicator"] or ""):
        notes.append("Values are suspected (not laboratory-confirmed) case counts.")
    if series["surveillance_stream"] in ("sentinel", "nonsentinel"):
        notes.append(
            f"{series['surveillance_stream'].capitalize()} surveillance only; other streams are "
            "separate series and are not combined."
        )
    if series["geography"]["level"] == "national":
        notes.append("National-level data; no province or district values are implied.")
    if series["source"]["access"] == "restricted":
        notes.append(
            "Restricted source: visible to administrators only while redistribution permission "
            "is pending."
        )
    return notes


def heatmap(
    rows: Iterable[Mapping[str, Any]], frequency: str | None
) -> dict[str, Any]:
    """Rows = disease x pathogen; columns = reporting periods; cells keep None and status."""
    periods: dict[str, dict[str, Any]] = {}
    grid: dict[tuple[str, str | None], dict[str, dict[str, Any]]] = {}
    for r in rows:
        label_ = period_label(r["period_start"], frequency)
        periods.setdefault(
            label_, {"period": label_, "period_start": _iso(r["period_start"]),
                     "period_end": _iso(r["period_end"])}
        )
        grid.setdefault((r["disease"], r["pathogen"]), {})[label_] = {
            "value": _num(r["value"]),
            "data_status": r["data_status"],
        }
    ordered = sorted(periods.values(), key=lambda p: p["period_start"])
    out_rows = []
    for (disease, pathogen), cells in grid.items():
        out_rows.append(
            {
                "disease": disease,
                "pathogen": pathogen,
                "label": label(disease) + (f" [{label(pathogen)}]" if pathogen else ""),
                # None = no row stored for that period (absent), distinct from a stored missing value.
                "cells": [cells.get(p["period"]) for p in ordered],
            }
        )
    out_rows.sort(key=lambda r: (-_peak(r["cells"]), r["label"]))
    return {"periods": ordered, "rows": out_rows}


def _peak(cells: Sequence[Mapping[str, Any] | None]) -> float:
    values = [c["value"] for c in cells if c and c["value"] is not None]
    return max(values) if values else float("-inf")


def province_reporting(rows: Iterable[Mapping[str, Any]], frequency: str | None) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        reporting = _json_list(r["reporting_provinces"])
        silent = _json_list(r["non_reporting_provinces"])
        out.append(
            {
                "period": period_label(r["period_start"], frequency),
                "period_start": _iso(r["period_start"]),
                "period_end": _iso(r["period_end"]),
                "reporting_provinces": reporting,
                "not_reported_provinces": silent,
                "reporting_share": (
                    round(len(reporting) / (len(reporting) + len(silent)), 3)
                    if reporting or silent
                    else None
                ),
            }
        )
    return out
