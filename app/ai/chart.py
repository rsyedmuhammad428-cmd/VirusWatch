"""AI Chart Intelligence: question -> interpreted scope -> real series -> chart + explanation.

Deterministic on purpose. The scope is read from the question with fixed vocabularies (reusing
app.ai.scope for disease/country), the series is chosen only from series that exist in the
database, every plotted value is a stored observation, and the explanation is computed from those
same values (app.surveillance.explorer.summarise). No model generates or alters a number.

Rules:
  * One chart line = one stored series; nothing is merged across sources, pathogens or streams.
  * Several countries are drawn together only for rate indicators (unit 'percent') from the same
    source, indicator, pathogen and stream. Counts across countries are refused (different
    populations and testing volumes make them non-comparable).
  * When the question cannot be mapped to stored data, the answer says so and lists what exists.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.ai.scope import country_name, extract_scope
from app.surveillance import explorer

# indicator slug -> phrases. Order matters: the first match wins.
INDICATOR_PHRASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("influenza_positivity_clinical", ("clinical lab", "clinical laborator")),
    ("influenza_positivity_public_health", ("public health lab", "public-health lab")),
    ("ili_pct_weighted", ("influenza-like", "influenza like", "ili ", "ili%", "outpatient")),
    ("influenza_positivity", ("positivity", "positive rate", "percent positive", "% positive",
                              "positivity rate", "test positivity")),
    ("specimens_processed", ("specimen", "tests processed", "tested", "testing volume",
                             "number of tests")),
    ("influenza_positive_count", ("positive count", "positives", "detections", "positive samples",
                                  "number of positive", "cases", "count")),
)
# Preference when the question names no indicator: rates before counts.
INDICATOR_PRIORITY = (
    "influenza_positivity", "ili_pct_weighted", "influenza_positivity_clinical",
    "influenza_positivity_public_health", "influenza_positive_count", "specimens_processed",
)
PATHOGEN_PHRASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("influenza_a_h1n1pdm09", ("h1n1",)),
    ("influenza_a_h3n2", ("h3n2",)),
    ("influenza_b_yamagata", ("yamagata",)),
    ("influenza_a", ("influenza a", "flu a", "type a")),
    ("influenza_b", ("influenza b", "flu b", "type b")),
)
SOURCE_PHRASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("who_flunet", ("flunet",)),
    ("cdc_fluview", ("fluview", "cdc")),
)
_INDICATOR_IMPLIES_INFLUENZA = {
    "influenza_positivity", "ili_pct_weighted", "influenza_positivity_clinical",
    "influenza_positivity_public_health", "influenza_positive_count", "specimens_processed",
}


@dataclass(frozen=True)
class ChartRequest:
    question: str
    disease: str | None
    countries: tuple[str, ...]
    indicator: str | None
    pathogen: str | None
    stream: str | None
    source: str | None
    date_from: date | None
    date_to: date | None
    period_text: str | None
    chart_type: str  # "line" | "bar"
    wants_comparison: bool


def _first(text: str, table: Sequence[tuple[str, tuple[str, ...]]]) -> str | None:
    padded = f" {text.lower()} "
    for slug, phrases in table:
        if any(p in padded for p in phrases):
            return slug
    return None


def parse_period(text: str, today: date) -> tuple[date | None, date | None, str | None]:
    t = text.lower()
    m = re.search(r"(?:last|past|previous)\s+(\d{1,3})\s+(week|month|year)s?", t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        days = {"week": 7, "month": 30, "year": 365}[unit] * n
        return today - timedelta(days=days), None, f"last {n} {unit}{'s' if n != 1 else ''}"
    if re.search(r"(?:last|past)\s+year", t):
        return today - timedelta(days=365), None, "last year"
    m = re.search(r"since\s+(20\d\d)", t)
    if m:
        return date(int(m.group(1)), 1, 1), None, f"since {m.group(1)}"
    m = re.search(r"\b(?:in|during|for)\s+(20\d\d)\b", t)
    if m:
        y = int(m.group(1))
        return date(y, 1, 1), date(y, 12, 31), str(y)
    return None, None, None


def parse_chart_request(question: str, today: date) -> ChartRequest:
    scope = extract_scope(question)
    indicator = _first(question, INDICATOR_PHRASES)
    disease = scope.disease
    if disease is None and not scope.all_diseases and indicator in _INDICATOR_IMPLIES_INFLUENZA:
        disease = "influenza"
    elif disease not in (None, "influenza") and indicator in _INDICATOR_IMPLIES_INFLUENZA:
        indicator = None  # "dengue cases" must not be read as an influenza indicator
    lowered = question.lower()
    stream = (
        "nonsentinel" if re.search(r"non[- ]?sentinel", lowered)
        else "sentinel" if "sentinel" in lowered else None
    )
    date_from, date_to, period_text = parse_period(question, today)
    wants_comparison = bool(re.search(r"\b(compare|comparison|versus|vs\.?)\b", lowered)) or (
        len(scope.all_countries) > 1
    )
    chart_type = "bar" if re.search(r"\bbar\b|\bbars\b", lowered) else "line"
    return ChartRequest(
        question=question,
        disease=disease,
        countries=scope.all_countries,
        indicator=indicator,
        pathogen=_first(question, PATHOGEN_PHRASES),
        stream=stream,
        source=_first(question, SOURCE_PHRASES),
        date_from=date_from,
        date_to=date_to,
        period_text=period_text,
        chart_type=chart_type,
        wants_comparison=wants_comparison,
    )


@dataclass
class Plan:
    status: str  # "ok" | "no_match"
    series: list[Mapping[str, Any]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def _matches(row: Mapping[str, Any], req: ChartRequest) -> bool:
    return (
        (req.source is None or row["source_slug"] == req.source)
        and (not req.countries or row["country_code"] in req.countries)
        and (req.indicator is None or row["indicator"] == req.indicator)
        and (req.stream is None or row["surveillance_stream"] == req.stream)
        and row["pathogen"] == req.pathogen  # None = the total, never a subtype by default
    )


def _rank(row: Mapping[str, Any]) -> tuple[int, int, int]:
    indicator_rank = (
        INDICATOR_PRIORITY.index(row["indicator"]) if row["indicator"] in INDICATOR_PRIORITY else 99
    )
    stream_rank = {"sentinel": 0, "undefined": 1, "nonsentinel": 2}.get(row["surveillance_stream"], 3)
    return indicator_rank, stream_rank, -int(row["n_values"])


def plan_series(req: ChartRequest, catalog: Sequence[Mapping[str, Any]]) -> Plan:
    candidates = [r for r in catalog if _matches(r, req)]
    if not candidates:
        return Plan("no_match", reasons=["No stored series matches every part of the question."])
    best = min(candidates, key=_rank)
    group_key = (
        best["source_slug"], best["indicator"], best["pathogen"],
        best["surveillance_stream"], best["unit"],
    )
    same_group = [
        r for r in candidates
        if (r["source_slug"], r["indicator"], r["pathogen"], r["surveillance_stream"], r["unit"])
        == group_key
    ]
    reasons: list[str] = []
    if req.wants_comparison and len({r["geography_id"] for r in same_group}) > 1:
        if best["unit"] == "percent":
            chosen = sorted(same_group, key=lambda r: r["country_code"] or "")
            return Plan("ok", chosen, reasons)
        reasons.append(
            "Counts are not compared across countries (different populations and testing "
            "volumes); showing one country. Ask for positivity to compare countries."
        )
    elif req.wants_comparison and len(req.countries) > 1:
        reasons.append(
            "Not every requested country has this exact series; only like-for-like series are "
            "drawn together."
        )
    return Plan("ok", [best], reasons)


def _fmt(value: float | None, unit: str | None) -> str:
    if value is None:
        return "no value"
    text = f"{value:,.1f}" if unit == "percent" else f"{value:,.0f}"
    return f"{text}%" if unit == "percent" else f"{text} {unit or ''}".strip()


def explain(series: Mapping[str, Any], summary: Mapping[str, Any]) -> str:
    """One paragraph per series, from the computed summary only."""
    unit = series["unit"]
    title = series["title"]
    if not summary["periods_with_value"]:
        return f"{title}: no values are stored in the selected period."
    latest = summary["latest"]
    parts = [f"{title}: the latest stored value is {_fmt(latest['value'], unit)} ({latest['period']})."]
    if summary["previous"]:
        prev = summary["previous"]
        direction = "up" if summary["change"] > 0 else "down" if summary["change"] < 0 else "unchanged"
        change = (
            f"{summary['change']:+,.1f} percentage points" if unit == "percent"
            else f"{summary['change']:+,.0f} {unit or ''}".strip()
        )
        parts.append(
            f"That is {direction} from {_fmt(prev['value'], unit)} in {prev['period']}"
            + (f" ({change})." if direction != "unchanged" else ".")
        )
    lo, hi = summary["minimum"], summary["maximum"]
    parts.append(
        f"Across {summary['first_period']} to {summary['last_period']} the range was "
        f"{_fmt(lo['value'], unit)} ({lo['period']}) to {_fmt(hi['value'], unit)} ({hi['period']})."
    )
    if summary["periods_without_value"]:
        parts.append(
            f"{summary['periods_without_value']} of {summary['periods']} periods have no value "
            "and are left as gaps."
        )
    return " ".join(parts)


def interpretation(req: ChartRequest, chosen: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    first = chosen[0] if chosen else None
    return {
        "disease": req.disease,
        "disease_label": explorer.label(req.disease),
        "countries": [country_name(c) for c in req.countries] or (
            sorted({r["country_name"] for r in chosen}) if chosen else []
        ),
        "indicator": first["indicator"] if first else req.indicator,
        "indicator_label": explorer.label(first["indicator"] if first else req.indicator),
        "indicator_from_question": req.indicator is not None,
        "pathogen": req.pathogen,
        "surveillance_stream": first["surveillance_stream"] if first else req.stream,
        "source": first["source_name"] if first else req.source,
        "period": req.period_text or "all stored periods",
        "date_from": req.date_from.isoformat() if req.date_from else None,
        "date_to": req.date_to.isoformat() if req.date_to else None,
        "chart_type": req.chart_type,
    }


def citation(series: Mapping[str, Any], points: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    retrieved = sorted(p["retrieved_at"] for p in points if p["retrieved_at"])
    urls = sorted({p["source_url"] for p in points if p["source_url"]})
    return {
        "source": series["source"]["name"],
        "publisher": series["source"]["publisher"],
        "source_page": series["source"]["url"],
        "data_urls": urls[:3],
        "series": series["title"],
        "observations_used": len(points),
        "reporting_periods": (
            f"{points[0]['period']} to {points[-1]['period']}" if points else None
        ),
        "retrieved": f"{retrieved[0][:10]} to {retrieved[-1][:10]}" if retrieved else None,
        "evidence_type": "database observations",
    }


def within_dates(
    points: Sequence[Mapping[str, Any]], date_from: date | None, date_to: date | None
) -> tuple[list[Mapping[str, Any]], int]:
    """Keep only reporting periods that lie entirely inside the requested dates.

    The SQL filter selects periods that OVERLAP the range (so nothing inside it is missed); a
    chart for "2025" must not include the ISO week 29 Dec 2025 - 4 Jan 2026, so periods that
    straddle either boundary are dropped here and counted, never silently."""
    kept = [
        p for p in points
        if (date_from is None or date.fromisoformat(p["period_start"]) >= date_from)
        and (date_to is None or date.fromisoformat(p["period_end"]) <= date_to)
    ]
    return kept, len(points) - len(kept)
