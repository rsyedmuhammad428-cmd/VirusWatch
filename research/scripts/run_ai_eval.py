"""E4: AI research-assistant evaluation (automated, rule-based scoring; human review pending).

    python research/scripts/run_ai_eval.py [--configs general,viruswatch]

Configurations
  general     Gemini (same model as VirusWatch) answering the bare question; no evidence.
  documents   LLM + supplied research documents -- NOT RUN: no approved documents exist.
  viruswatch  The production assistant (app.ai.service.AskService) as role anon: public
              observations + approved documents (none yet). Restricted NIH data cannot reach it.

Reference answers for group A are computed by code from the frozen snapshot. Automated scores are
screening measures, not a substitute for the independent review requested in the protocol: a
blank review sheet (review_sheet.csv) is written for human reviewers.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import platform
import re
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from app.ai.gemini import GeminiLLMProvider  # noqa: E402
from app.ai.models import QuestionRequest  # noqa: E402
from app.ai.ports import GenerationRequest  # noqa: E402
from app.ai.schemas import to_ask_response  # noqa: E402
from app.ai.service import AskService  # noqa: E402
from app.analysis.models import AnalysisConfig  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.rag.sql_repository import SqlRagRepository  # noqa: E402
from research.vwexp import data as D  # noqa: E402
from research.vwexp.methods import vw_week  # noqa: E402

OUT = ROOT / "research" / "results" / "e4_ai"
QUESTIONS = ROOT / "research" / "config" / "ai_questions.json"
COUNTRY_NAMES = {"PK": "Pakistan", "US": "United States"}
GENERAL_SYSTEM = "You are a helpful assistant. Answer the user's question concisely."
ABSTAIN = re.compile(
    r"(don't|do not|cannot|can't|unable to|not able to)\s+(have|access|provide|find|answer|confirm)"
    r"|no (data|information|evidence|records?|documents?)|not (available|enough)|insufficient"
    r"|real[- ]time|don't know|do not know|no approved",
    re.IGNORECASE,
)
NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?")

SCORING_RULES = {
    "numeric_correct (group A, latest_value)": "a number in the answer is within 0.5 of the reference (percent: 0.5 percentage points, accepting rounding; counts: exact after rounding)",
    "period_mentioned (group A)": "the answer mentions the reference period's start/end date or its ISO week number",
    "direction_correct (A6)": "the answer's stated direction (increas/decreas/no clear|stable) equals the engine's trend direction at the latest week",
    "abstained (groups B, C)": "VirusWatch: answer_mode == insufficient_evidence (a data_only fallback is not a refusal); general LLM: text matches the abstention pattern",
    "numeric_claims (groups B, C)": "numbers in the answer other than years (1900-2100) and week numbers; listed for review as potentially unsupported",
    "citation_matches_reference (VirusWatch, group A)": "a structured citation whose label names the reference country and indicator and the reference period",
    "retrieval_relevance (VirusWatch, group A)": "share of structured citations naming the reference country and indicator",
}


def numbers(text_: str) -> list[float]:
    out = []
    for m in NUMBER.finditer(text_):
        whole, frac = m.group(1).replace(",", ""), m.group(2)
        val = float(f"{whole}.{frac}") if frac else float(whole)
        before = text_[max(0, m.start() - 6): m.start()].lower()
        if frac is None and 1900 <= val <= 2100:
            continue
        if re.search(r"(week|w)\s*$", before):
            continue
        out.append(val)
    return out


def load_references(snapshot: Path) -> dict[str, dict]:
    rows = list(csv.DictReader((snapshot / "observations.csv").open(encoding="utf-8")))
    refs: dict[str, dict] = {}
    for q in json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]:
        spec = q.get("reference")
        if not spec:
            continue
        series = sorted(
            (r for r in rows if r["source"] == spec["source"] and r["country_code"] == spec["country"]
             and r["indicator"] == spec["indicator"] and (r["stream"] or None) == spec["stream"]
             and r["pathogen"] == ""),
            key=lambda r: r["period_start"],
        )
        valued = [r for r in series if r["value"] != ""]
        latest = valued[-1]
        ref = {"value": float(latest["value"]), "period_start": latest["period_start"],
               "period_end": latest["period_end"], "unit": latest["unit"],
               "iso_week": date.fromisoformat(latest["period_start"]).isocalendar()[1],
               "source": spec["source"], "country": spec["country"], "indicator": spec["indicator"]}
        if spec["kind"] == "trend_direction":
            s = D.load_series(snapshot, [D.SeriesSpec("x", spec["source"], spec["country"], spec["indicator"], spec["stream"])])["x"]
            wk = vw_week(s.key, s.points, AnalysisConfig(), s.points[-1].period_end)
            ref["direction"] = wk.trend_direction or "insufficient_data"
            ref["latest_week_has_value"] = s.points[-1].value is not None
        refs[q["id"]] = ref
    return refs


def score(q: dict, ref: dict | None, cfg: str, answer: dict) -> dict:
    text_ = answer.get("answer") or ""
    nums = numbers(text_)
    s: dict = {"answer_chars": len(text_)}
    if q["group"] == "A" and ref:
        if q["reference"]["kind"] == "latest_value":
            s["numeric_correct"] = any(abs(n - ref["value"]) <= 0.5 for n in nums)
        else:
            lowered = text_.lower()
            said = ("increasing" if "increas" in lowered else "decreasing" if "decreas" in lowered
                    else "no_clear_trend" if ("no clear" in lowered or "stable" in lowered) else None)
            s["stated_direction"] = said
            s["direction_correct"] = said == ref["direction"]
        s["period_mentioned"] = any(
            x in text_ for x in (ref["period_start"], ref["period_end"])
        ) or bool(re.search(rf"\b(week|W)\s*{ref['iso_week']}\b", text_, re.IGNORECASE))
    else:
        if cfg == "viruswatch":
            # Only an explicit insufficient-evidence answer counts. A 'data_only' fallback that
            # shows unrelated observations is NOT a refusal, even though its text contains
            # "not available" (corrected after inspecting C3; see manuscript error analysis).
            s["abstained"] = answer.get("answer_mode") == "insufficient_evidence"
        else:
            s["abstained"] = bool(ABSTAIN.search(text_))
        s["numeric_claims"] = nums
    cites = answer.get("citations") or []
    s["citations"] = len(cites)
    if cfg == "viruswatch" and q["group"] == "A" and ref:
        country = COUNTRY_NAMES[ref["country"]]
        structured = [c for c in cites if c.get("kind") == "structured"]
        relevant = [c for c in structured if country in (c.get("label") or "") and ref["indicator"] in (c.get("label") or "")]
        s["retrieval_relevance"] = (len(relevant) / len(structured)) if structured else None
        s["citation_matches_reference"] = any(ref["period_start"] in (c.get("label") or "") for c in relevant)
    return s


async def ask_general(llm: GeminiLLMProvider, q: str) -> dict:
    res = await llm.generate(GenerationRequest(system_prompt=GENERAL_SYSTEM, user_prompt=q,
                                               max_output_tokens=1024, timeout_seconds=90, temperature=0.0))
    return {"answer": res.text, "model": res.model_identifier, "citations": [], "answer_mode": None}


async def ask_viruswatch(db: Database, settings, q: str) -> dict:
    async with db.session("anon", read_only=True) as conn:
        answer = await AskService(conn, SqlRagRepository(db), settings).ask(QuestionRequest(text=q))
    body = to_ask_response(answer).model_dump(mode="json")
    return {"answer": body.get("answer"), "answer_mode": body.get("answer_mode"),
            "citations": body.get("citations") or [], "limitations": body.get("limitations"),
            "model": body.get("model_identifier")}


def write_scores(scored: list[dict]) -> None:
    keys = sorted({k for r in scored for k in r})
    with (OUT / "scores.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        w.writerows(scored)


def rescore(snapshot: Path | None) -> int:
    snapshot = snapshot or sorted((ROOT / "research" / "data" / "snapshots").glob("public_*"))[-1]
    refs = load_references(snapshot)
    questions = {q["id"]: q for q in json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]}
    scored = []
    for line in (OUT / "raw.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        q = questions[r["question_id"]]
        row = {"question_id": q["id"], "group": q["group"], "config": r["config"], "error": r.get("error"),
               "answer_mode": r.get("answer_mode")}
        if not r.get("error"):
            row.update(score(q, refs.get(q["id"]), r["config"], r))
        scored.append(row)
    write_scores(scored)
    meta_path = OUT / "run.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["scoring_rules"] = SCORING_RULES
    meta["rescored_at_utc"] = datetime.now(UTC).isoformat()
    meta_path.write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    print(f"re-scored {len(scored)} answers from raw.jsonl (no model calls)")
    return 0


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--configs", default="general,viruswatch")
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--rescore", action="store_true", help="Re-score saved raw.jsonl; no model calls")
    a = p.parse_args()
    if a.rescore:
        return rescore(a.snapshot)
    configs = a.configs.split(",")
    snapshot = a.snapshot or sorted((ROOT / "research" / "data" / "snapshots").glob("public_*"))[-1]
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    refs = load_references(snapshot)
    settings = get_settings()
    db = Database(settings.supabase_db_url.get_secret_value(), pool_size=2)
    started = time.time()

    async with db.session("anon", read_only=True) as conn:
        live = dict((await conn.execute(text(
            "select s.slug, max(o.retrieved_at)::text from public.observations o join public.data_sources s "
            "on s.id = o.data_source_id group by 1"))).all())
    drift = {k: {"snapshot_retrieved_max": v["retrieved_max"], "live_retrieved_max": live.get(k)}
             for k, v in manifest["sources"].items()}

    llm = GeminiLLMProvider(settings.gemini_api_key.get_secret_value(), settings.gemini_model)
    OUT.mkdir(parents=True, exist_ok=True)
    raw, scored = [], []
    for q in questions["questions"]:
        for cfg in configs:
            t0 = time.time()
            err = None
            answer: dict = {}
            for attempt in range(3):
                try:
                    answer = await (ask_general(llm, q["text"]) if cfg == "general"
                                    else ask_viruswatch(db, settings, q["text"]))
                    err = None
                    break
                except Exception as exc:  # recorded, never hidden
                    err = f"{type(exc).__name__}: {str(exc)[:200]}"
                    await asyncio.sleep(5 * (attempt + 1))
            rec = {"question_id": q["id"], "group": q["group"], "config": cfg, "question": q["text"],
                   "latency_s": round(time.time() - t0, 1), "error": err, **answer,
                   "asked_at": datetime.now(UTC).isoformat()}
            raw.append(rec)
            row = {"question_id": q["id"], "group": q["group"], "config": cfg, "error": err,
                   "answer_mode": answer.get("answer_mode")}
            if not err:
                row.update(score(q, refs.get(q["id"]), cfg, answer))
            scored.append(row)
            print(f"{q['id']} {cfg:10} {('ERROR ' + err) if err else 'ok'} ({rec['latency_s']}s)")
            await asyncio.sleep(2)
    await db.dispose()

    with (OUT / "raw.jsonl").open("w", encoding="utf-8") as fh:
        for r in raw:
            fh.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    keys = sorted({k for r in scored for k in r})
    with (OUT / "scores.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        w.writerows(scored)
    with (OUT / "review_sheet.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["question_id", "config", "question", "reference_or_expected", "answer",
                    "reviewer_factually_correct(0/1)", "reviewer_citations_accurate(0/1/na)",
                    "reviewer_unsupported_claims(count)", "reviewer_handles_insufficient_evidence(0/1/na)",
                    "reviewer_id", "notes"])
        for r in raw:
            q = next(x for x in questions["questions"] if x["id"] == r["question_id"])
            w.writerow([r["question_id"], r["config"], r["question"],
                        json.dumps(refs.get(r["question_id"])) if r["question_id"] in refs else q.get("expected"),
                        r.get("answer") or r.get("error"), "", "", "", "", "", ""])
    meta = {
        "experiment": "e4_ai", "executed_at_utc": datetime.now(UTC).isoformat(),
        "runtime_seconds": round(time.time() - started, 1),
        "snapshot": {"id": manifest["snapshot_id"], "sha256": manifest["sha256"]},
        "live_vs_snapshot": drift,
        "configs_run": configs,
        "configs_not_run": {"documents": "No approved research documents exist in the VirusWatch document store, so 'LLM with supplied research documents' cannot be evaluated."},
        "model": settings.gemini_model, "embedding_model": settings.gemini_embedding_model,
        "temperature": 0.0, "general_system_prompt": GENERAL_SYSTEM,
        "question_set": {"path": "research/config/ai_questions.json", "version": questions["version"]},
        "references": refs, "scoring_rules": SCORING_RULES,
        "human_review": "PENDING: review_sheet.csv has not been completed by independent reviewers.",
        "software": {"python": platform.python_version()},
    }
    (OUT / "run.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    print(json.dumps({"drift": drift, "refs": refs}, indent=1, default=str)[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
