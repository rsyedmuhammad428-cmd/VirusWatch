"""Data shapes for the AI workflow (Prompt.txt §12, steps A-H).

Everything here is a plain, frozen dataclass: the workflow is "ordinary tested service
functions first" (promprt2.txt), not something that needs an LLM's object model to describe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

# ai-workflow-2 (2026-11-14): series-aware evidence selection (8 weeks per series instead of the
# newest 20 rows), subtype/stream labels, code-computed same-series trends, grouped-marker
# normalisation, multi-country comparison scope. Answers from -1 and -2 are not interchangeable
# (the E4 evaluation in research/ was run on ai-workflow-1).
# ai-workflow-3 (2026-11-14): verbatim official-guidance library (app/ai/guidance.py) retrieved
# without embeddings; "official_guidance" answers when no verified model text is available.
WORKFLOW_VERSION = "ai-workflow-3"

QuestionIntent = Literal["numerical", "guidance", "both"]

# What kind of conversational turn this is (app.ai.conversation). Only "question" and
# "followup" go through retrieval; the rest are answered without touching the database or LLM.
TurnKind = Literal["greeting", "thanks", "farewell", "capabilities", "followup", "question"]

# How the answer text was produced -- shown to the user so an AI interpretation is never
# mistaken for an observed fact.
#   verified_generation : LLM interpretation whose citations and numbers were checked in code
#   data_only           : only code-rendered facts/sources; no LLM text (LLM unavailable, or its
#                         draft failed verification and was discarded)
#   conversational      : greeting/help text, no surveillance claim
#   insufficient_evidence : nothing relevant was retrieved
AnswerMode = Literal[
    "verified_generation",
    "data_only",
    "conversational",
    "insufficient_evidence",
    "general_background",
    # No verified model answer, but official guidance applies: the answer quotes it verbatim.
    "official_guidance",
]


@dataclass(frozen=True)
class ConversationTurn:
    """One earlier message. Only user turns are ever shown to the model, and only as context for
    resolving a follow-up -- never as evidence (an earlier assistant answer is not a source).
    """

    role: Literal["user", "assistant"]
    text: str

    def __post_init__(self) -> None:
        if len(self.text) > 2000:
            raise ValueError("conversation turn exceeds the 2000-character limit")


MAX_HISTORY_TURNS = 8


@dataclass(frozen=True)
class QuestionRequest:
    """What the caller asked, plus the scope they claim. An explicit country/disease always wins;
    otherwise app.ai.scope may read one from the question text or from earlier user turns.
    """

    text: str
    country_code: str | None = None  # ISO 3166-1 alpha-2, explicitly supplied by the caller
    disease: str | None = None
    user_id: UUID | None = None  # for rag_feedback only; never sent to the model (spec rule 11)
    history: tuple[ConversationTurn, ...] = ()
    # Two or more countries being compared (country_code is then None). Each country's data is
    # fetched separately so every one keeps its own series; nothing is pooled or ranked.
    countries: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("question text must not be blank")
        if len(self.text) > 2000:
            raise ValueError("question text exceeds the 2000-character limit")
        if len(self.history) > MAX_HISTORY_TURNS:
            raise ValueError(f"conversation history exceeds {MAX_HISTORY_TURNS} turns")


@dataclass(frozen=True)
class StructuredObservation:
    """One row of structured evidence, already produced by the deterministic surveillance API --
    the workflow never recomputes a number, it only cites what app.surveillance.service returned.
    """

    geography_id: str
    geography_name: str
    geographic_resolution: str
    country_code: str
    disease: str
    indicator: str
    surveillance_stream: str | None
    period_start: date
    period_end: date
    value: float | None
    unit: str | None
    data_status: str
    quality_flags: tuple[str, ...]
    source_slug: str
    retrieved_at: datetime | None
    # Provenance (all optional so existing constructors and fakes keep working).
    observation_id: str | None = None
    source_name: str | None = None
    source_publisher: str | None = None
    source_url: str | None = None  # where the original figure can be checked
    license_name: str | None = None
    terms_verified: bool | None = None
    unit_note: str | None = None
    # Series identity and denominators. A subtype row (pathogen "influenza_a_h3n2") is part of
    # its type's total; without the pathogen it is indistinguishable from the total.
    pathogen: str | None = None
    numerator: float | None = None
    denominator: float | None = None


@dataclass(frozen=True)
class DocumentEvidence:
    """One retrieved chunk, with everything needed to cite it (Prompt.txt §10's required fields)."""

    chunk_id: UUID
    document_id: UUID
    content: str
    similarity: float
    title: str
    publisher: str
    source_url: str
    document_type: str
    authority_level: str
    country_code: str | None
    disease: str | None
    published_at: datetime | None
    retrieved_at: datetime | None
    language: str
    review_status: str


@dataclass(frozen=True)
class StructuredSignal:
    """One row of app.surveillance.service.build_alerts()'s output -- the same deterministic
    "currently elevated" screening the public /surveillance/alerts endpoint returns. Lets the
    workflow answer "what's currently most prevalent / what's going around" without guessing:
    it only ever names a disease that the analysis engine has already flagged from real data,
    never one picked by the model. See StructuredDataSource.fetch_top_signals.
    """

    geography_id: str
    geography_name: str
    country_code: str
    disease: str
    indicator: str
    signal: Literal["elevated", "possible_anomaly"]
    period_start: date
    period_end: date
    source_slug: str


@dataclass(frozen=True)
class EvidenceBundle:
    """Steps C+D's combined output: everything step F is allowed to draw on."""

    structured: tuple[StructuredObservation, ...] = ()
    documents: tuple[DocumentEvidence, ...] = ()
    signals: tuple[StructuredSignal, ...] = ()
    # Same-series comparisons computed by code (app.ai.indicators.TrendSummary): the model may
    # quote their numbers, never compute its own.
    trends: tuple[Any, ...] = ()
    # Further official reading for curated guidance (links only, cited as [R#]).
    references: tuple[Any, ...] = ()
    guidance_topics: tuple[str, ...] = ()  # guidance topics the question asked (app.ai.guidance)
    # Retrieval problems worth telling the reader about (e.g. "document search was unavailable"),
    # so a partial answer is never presented as if everything had been searched.
    notes: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.structured and not self.documents and not self.signals


@dataclass(frozen=True)
class Citation:
    """One claim-to-evidence link the model's answer must be checkable against."""

    marker: str  # e.g. "[S1]" (structured), "[D1]" (document), or "[T1]" (trending signal)
    kind: Literal["structured", "document", "signal", "reference"]
    label: str  # human-readable: "PK sentinel influenza_positivity, 2026-10-05..2026-10-11"
    source_url: str | None
    retrieved_at: datetime | None
    # Provenance and verification detail (all optional; additive to the original contract).
    publisher: str | None = None
    licence: str | None = None
    terms_verified: bool | None = None
    reporting_period: str | None = None
    data_status: str | None = None
    quality_flags: tuple[str, ...] = ()
    data_age_days: int | None = None
    is_stale: bool | None = None
    authority_level: str | None = None
    excerpt: str | None = None  # the retrieved passage itself, so a reader can check the claim
    api_path: str | None = None  # relative VirusWatch API path that returns the cited rows
    cited_in_answer: bool | None = None  # None = not applicable (e.g. data_only answers)


@dataclass(frozen=True)
class EvidenceFact:
    """A statement rendered by *code* from retrieved evidence -- never by the model -- so it cannot
    be fabricated. `kind` separates what was observed from what was statistically screened.
    """

    kind: Literal["observed", "statistical", "trend"]
    marker: str  # the [S#]/[T#] marker of the evidence it was rendered from
    text: str
    caveats: tuple[str, ...] = ()


@dataclass(frozen=True)
class FollowUp:
    """A suggested next question the user can click. The scope travels with it so the backend does
    not have to guess it again."""

    label: str
    question: str
    country_code: str | None = None
    disease: str | None = None


@dataclass(frozen=True)
class ResolvedScope:
    country_code: str | None
    disease: str | None
    # Where each part came from: "request" (explicit), "question" (named in the text),
    # "history" (inherited from an earlier user turn), or None (not set).
    country_source: str | None = None
    disease_source: str | None = None
    countries: tuple[str, ...] = ()  # set for a comparison of several countries


@dataclass(frozen=True)
class AnswerTrace:
    """What is needed to re-run or audit this answer (Phase 9 evaluation, journal reproducibility).
    Hashes, not raw text: the question is never stored here."""

    workflow_version: str
    prompt_version: str  # short sha256 of the system prompt
    answer_mode: str
    generated_at: str
    evidence_sha256: str
    question_sha256: str
    model_identifier: str | None = None
    temperature: float | None = None
    generation_attempts: int = 0
    evidence_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkflowAnswer:
    """Step H's output: answer text plus everything the spec requires alongside it."""

    answer_text: str
    citations: tuple[Citation, ...]
    reporting_periods: tuple[str, ...]
    last_update_timestamps: tuple[str, ...]
    limitations: tuple[str, ...]
    intent: QuestionIntent
    insufficient_evidence: bool
    workflow_version: str = WORKFLOW_VERSION
    model_identifier: str | None = None
    # --- additive fields (conversation, epistemic labelling, follow-ups, traceability) ---
    turn_kind: TurnKind = "question"
    answer_mode: AnswerMode = "verified_generation"
    facts: tuple[EvidenceFact, ...] = ()
    follow_ups: tuple[FollowUp, ...] = ()
    data_notes: tuple[str, ...] = ()
    scope: ResolvedScope | None = None
    trace: AnswerTrace | None = None


@dataclass(frozen=True)
class CitationCheckResult:
    """Step G's verdict: does every factual claim in the draft answer have supporting evidence?"""

    all_supported: bool
    unsupported_markers: tuple[str, ...] = field(default_factory=tuple)
    unknown_markers: tuple[str, ...] = field(default_factory=tuple)  # cited but not in the bundle
    # A number in the answer that appears nowhere in the evidence (or the question): the model
    # rounded, mis-copied or invented it.
    unsupported_numbers: tuple[str, ...] = field(default_factory=tuple)
    # Sentences that state a number but carry no [S#]/[D#]/[T#] marker.
    uncited_sentences: tuple[str, ...] = field(default_factory=tuple)
