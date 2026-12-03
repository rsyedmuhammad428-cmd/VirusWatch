"""Reproducibility metadata for an answer (journal-grade traceability, Phase 9 evaluation).

A trace lets a reviewer answer: which prompt, which model, which evidence produced this? It holds
hashes and counts only -- never the question text or the evidence text itself -- so it is safe to
return to the client and to log.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from app.ai.models import WORKFLOW_VERSION, AnswerMode, AnswerTrace, EvidenceBundle
from app.ai.prompts import SYSTEM_PROMPT


def _sha256(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def prompt_version() -> str:
    return _sha256(SYSTEM_PROMPT)[:12]


def evidence_digest(bundle: EvidenceBundle) -> str:
    """Stable hash of what the answer was allowed to draw on."""
    canonical = {
        "structured": [
            [
                o.observation_id or o.geography_id,
                o.disease,
                o.indicator,
                o.surveillance_stream,
                o.period_start.isoformat(),
                o.period_end.isoformat(),
                o.value,
                o.data_status,
                o.source_slug,
            ]
            for o in bundle.structured
        ],
        "signals": [
            [s.geography_id, s.disease, s.indicator, s.signal, s.period_start.isoformat()]
            for s in bundle.signals
        ],
        "documents": [[str(d.chunk_id), round(d.similarity, 6)] for d in bundle.documents],
    }
    return _sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")))


def build_trace(
    *,
    question_text: str,
    bundle: EvidenceBundle,
    answer_mode: AnswerMode,
    generated_at: datetime,
    model_identifier: str | None,
    temperature: float | None,
    generation_attempts: int,
) -> AnswerTrace:
    return AnswerTrace(
        workflow_version=WORKFLOW_VERSION,
        prompt_version=prompt_version(),
        answer_mode=answer_mode,
        generated_at=generated_at.isoformat(),
        evidence_sha256=evidence_digest(bundle),
        question_sha256=_sha256(question_text.strip()),
        model_identifier=model_identifier,
        temperature=temperature,
        generation_attempts=generation_attempts,
        evidence_counts={
            "structured": len(bundle.structured),
            "documents": len(bundle.documents),
            "signals": len(bundle.signals),
        },
    )
