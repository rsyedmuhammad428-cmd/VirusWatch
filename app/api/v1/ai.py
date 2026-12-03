"""POST /api/v1/ai/ask -- the AI workflow (Prompt.txt §12), run as role `anon` (public_conn): the
structured-data read goes through the same RLS the public /surveillance endpoints use, and only
`review_status = 'approved'` documents are ever retrievable (enforced inside
match_document_chunks(), SECURITY INVOKER).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncConnection

from app.ai import chart as chart_ai
from app.ai.schemas import AskRequest, AskResponse, to_ask_response
from app.ai.service import AskService
from app.api.deps import get_db, get_settings_dep, public_conn
from app.api.v1.common import fetch
from app.config import Settings
from app.core.errors import AppError
from app.db import Database
from app.rag.sql_repository import SqlRagRepository
from app.surveillance import explorer, queries

router = APIRouter(prefix="/ai", tags=["ai"])

Conn = Annotated[AsyncConnection, Depends(public_conn)]
Db = Annotated[Database, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


@router.post("/ask", response_model=AskResponse, summary="Evidence-grounded surveillance Q&A")
async def ask(body: AskRequest, conn: Conn, db: Db, settings: SettingsDep) -> AskResponse:
    try:
        request = body.to_question_request()
    except ValueError as exc:
        raise AppError(422, "invalid_question", str(exc)) from exc

    repository = SqlRagRepository(db)
    service = AskService(conn, repository, settings)
    answer = await service.ask(request)
    return to_ask_response(answer)


# --- AI Chart Intelligence ---------------------------------------------------------------


class ChartRequestIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


def _chart_catalog_params(disease: str | None, countries: tuple[str, ...], source: str | None) -> dict:
    return {
        "disease": disease,
        "source": source,
        "country": countries[0] if len(countries) == 1 else None,
        "indicator": None,
        "geography_id": None,
    }


def _chart_series_params(key: dict, date_from: date | None, date_to: date | None) -> dict:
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


@router.post("/chart", summary="Question -> real stored series -> chart, explanation, citations")
async def chart(body: ChartRequestIn, conn: Conn) -> dict:
    """Interprets the question deterministically, draws only stored observations of series that
    exist, and explains them from those same values. Runs as role `anon`: restricted sources
    (e.g. NIH bulletins pending permission) are never used, even for administrators."""
    today = datetime.now(UTC).date()
    req = chart_ai.parse_chart_request(body.question, today)
    restricted = [r["name"] for r in await fetch(conn, queries.RESTRICTED_SOURCES, {})]
    catalog = await fetch(
        conn,
        queries.SERIES_CATALOG,
        _chart_catalog_params(req.disease, req.countries, req.source),
    )
    plan = chart_ai.plan_series(req, catalog)
    base = {
        "question": body.question,
        "interpretation": chart_ai.interpretation(req, plan.series),
        "excluded_sources": restricted,
    }
    if plan.status != "ok":
        available = sorted({explorer.series_title(r) for r in catalog})[:12]
        return {
            **base,
            "status": "no_data",
            "message": (
                "No stored public data matches this question, so no chart was drawn."
                + (" Restricted sources (" + ", ".join(restricted) + ") are not used." if restricted else "")
            ),
            "available_series": available,
            "notes": plan.reasons,
        }

    drawn, explanation, citations, limitations = [], [], [], list(plan.reasons)
    for row in plan.series:
        item = explorer.catalog_item(row, today)
        data = await fetch(
            conn,
            queries.SERIES_DATA,
            _chart_series_params(explorer.series_key(row), req.date_from, req.date_to),
        )
        points = [explorer.point_item(d, row["reporting_frequency"]) for d in data]
        points, cut = chart_ai.within_dates(points, req.date_from, req.date_to)
        if cut:
            note = (
                f"{cut} reporting period(s) that straddle the requested dates "
                f"({req.period_text}) are excluded; only whole periods inside them are shown."
            )
            if note not in limitations:
                limitations.append(note)
        summary = explorer.summarise(points)
        drawn.append(
            {
                "id": "|".join(str(v) for v in item["key"].values()),
                "label": item["geography"]["name"] if len(plan.series) > 1 else item["title"],
                "title": item["title"],
                "points": [
                    {k: p[k] for k in ("period", "period_start", "period_end", "value", "data_status")}
                    for p in points
                ],
                "summary": summary,
            }
        )
        explanation.append(chart_ai.explain(item, summary))
        citations.append(chart_ai.citation(item, points))
        limitations.extend(n for n in explorer.limitations(item, points) if n not in limitations)

    first = plan.series[0]
    chart_type = req.chart_type
    bars = None
    if chart_type == "bar":
        # Bars compare series at their latest period that has a value; nothing is aggregated.
        bars = [
            {"label": s["label"], "period": s["summary"]["latest"]["period"],
             "value": s["summary"]["latest"]["value"]}
            for s in drawn if s["summary"]["latest"]
        ]
    if not any(s["points"] for s in drawn):
        return {**base, "status": "no_data", "message": "The matching series has no stored "
                "observations in the requested period.", "available_series": [], "notes": plan.reasons}
    return {
        **base,
        "status": "ok",
        "chart": {
            "type": chart_type,
            "title": (
                explorer.series_title(first) if len(drawn) == 1
                else f"{explorer.label(first['indicator'])} — {', '.join(s['label'] for s in drawn)}"
            ),
            "unit": first["unit"],
            "x_label": "Reporting period (ISO week)",
            "y_label": f"{explorer.label(first['indicator'])} ({first['unit']})",
            "series": drawn,
            "bars": bars,
        },
        "explanation": explanation,
        "citations": citations,
        "limitations": limitations,
        "generated_by": "deterministic: values and wording computed from stored observations",
    }
