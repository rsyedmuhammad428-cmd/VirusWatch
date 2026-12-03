"""HTTP schemas for POST /api/v1/ai/ask, and the mapping from WorkflowAnswer.

Kept out of the route module (which imports FastAPI) so the contract -- including that every
new field is additive and optional -- is unit-tested without a running server. The original
fields (`answer`, `citations[marker, kind, label, source_url, retrieved_at]`, `limitations`, ...)
are unchanged, so existing clients keep working.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.ai.background import BACKGROUND_LABEL
from app.ai.models import (
    MAX_HISTORY_TURNS,
    ConversationTurn,
    QuestionRequest,
    WorkflowAnswer,
)


class HistoryTurnIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    country_code: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    disease: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,64}$")
    # Earlier turns of this conversation (oldest first), so follow-ups can be understood.
    # The server is stateless: the client owns the history.
    history: list[HistoryTurnIn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)

    def to_question_request(self) -> QuestionRequest:
        return QuestionRequest(
            text=self.question,
            country_code=self.country_code.upper() if self.country_code else None,
            disease=self.disease,
            history=tuple(ConversationTurn(role=t.role, text=t.content) for t in self.history),
        )


class CitationOut(BaseModel):
    marker: str
    kind: str  # "structured" | "document" | "signal" | "reference"
    label: str
    source_url: str | None
    retrieved_at: str | None
    publisher: str | None = None
    licence: str | None = None
    terms_verified: bool | None = None
    reporting_period: str | None = None
    data_status: str | None = None
    quality_flags: list[str] = Field(default_factory=list)
    data_age_days: int | None = None
    is_stale: bool | None = None
    authority_level: str | None = None
    excerpt: str | None = None
    api_path: str | None = None
    cited_in_answer: bool | None = None


class FactOut(BaseModel):
    kind: Literal["observed", "statistical", "trend"]
    marker: str
    text: str
    caveats: list[str] = Field(default_factory=list)


class FollowUpOut(BaseModel):
    label: str
    question: str
    country_code: str | None = None
    disease: str | None = None


class ScopeOut(BaseModel):
    country_code: str | None = None
    disease: str | None = None
    country_source: str | None = None
    disease_source: str | None = None
    countries: list[str] = []  # set when several countries are compared


class TraceOut(BaseModel):
    workflow_version: str
    prompt_version: str
    answer_mode: str
    generated_at: str
    evidence_sha256: str
    question_sha256: str
    model_identifier: str | None = None
    temperature: float | None = None
    generation_attempts: int = 0
    evidence_counts: dict[str, int] = Field(default_factory=dict)


class AskResponse(BaseModel):
    answer: str
    citations: list[CitationOut]
    reporting_periods: list[str]
    last_update_timestamps: list[str]
    limitations: list[str]
    intent: str
    insufficient_evidence: bool
    workflow_version: str
    model_identifier: str | None
    # --- additive (all have defaults) ---
    turn_kind: str = "question"
    answer_mode: str = "verified_generation"
    answer_label: str = ""
    facts: list[FactOut] = Field(default_factory=list)
    follow_ups: list[FollowUpOut] = Field(default_factory=list)
    data_notes: list[str] = Field(default_factory=list)
    scope: ScopeOut | None = None
    trace: TraceOut | None = None


# What the reader is told about the nature of `answer`, so an AI interpretation is never
# presented as an observed fact.
ANSWER_LABELS = {
    "verified_generation": "AI interpretation, checked against the evidence below",
    "data_only": "Verified evidence only (no AI-written text)",
    "conversational": "",
    "insufficient_evidence": "No supporting evidence found",
    "general_background": BACKGROUND_LABEL,
    "official_guidance": "Official guidance, quoted word for word (no AI-written text)",
}


def to_ask_response(answer: WorkflowAnswer) -> AskResponse:
    return AskResponse(
        answer=answer.answer_text,
        citations=[
            CitationOut(
                marker=c.marker,
                kind=c.kind,
                label=c.label,
                source_url=c.source_url,
                retrieved_at=c.retrieved_at.isoformat() if c.retrieved_at else None,
                publisher=c.publisher,
                licence=c.licence,
                terms_verified=c.terms_verified,
                reporting_period=c.reporting_period,
                data_status=c.data_status,
                quality_flags=list(c.quality_flags),
                data_age_days=c.data_age_days,
                is_stale=c.is_stale,
                authority_level=c.authority_level,
                excerpt=c.excerpt,
                api_path=c.api_path,
                cited_in_answer=c.cited_in_answer,
            )
            for c in answer.citations
        ],
        reporting_periods=list(answer.reporting_periods),
        last_update_timestamps=list(answer.last_update_timestamps),
        limitations=list(answer.limitations),
        intent=answer.intent,
        insufficient_evidence=answer.insufficient_evidence,
        workflow_version=answer.workflow_version,
        model_identifier=answer.model_identifier,
        turn_kind=answer.turn_kind,
        answer_mode=answer.answer_mode,
        answer_label=ANSWER_LABELS[answer.answer_mode],
        facts=[
            FactOut(kind=f.kind, marker=f.marker, text=f.text, caveats=list(f.caveats))
            for f in answer.facts
        ],
        follow_ups=[
            FollowUpOut(
                label=f.label,
                question=f.question,
                country_code=f.country_code,
                disease=f.disease,
            )
            for f in answer.follow_ups
        ],
        data_notes=list(answer.data_notes),
        scope=(
            ScopeOut(
                country_code=answer.scope.country_code,
                disease=answer.scope.disease,
                country_source=answer.scope.country_source,
                disease_source=answer.scope.disease_source,
                countries=list(answer.scope.countries),
            )
            if answer.scope
            else None
        ),
        trace=(
            TraceOut(
                workflow_version=answer.trace.workflow_version,
                prompt_version=answer.trace.prompt_version,
                answer_mode=answer.trace.answer_mode,
                generated_at=answer.trace.generated_at,
                evidence_sha256=answer.trace.evidence_sha256,
                question_sha256=answer.trace.question_sha256,
                model_identifier=answer.trace.model_identifier,
                temperature=answer.trace.temperature,
                generation_attempts=answer.trace.generation_attempts,
                evidence_counts=dict(answer.trace.evidence_counts),
            )
            if answer.trace
            else None
        ),
    )
