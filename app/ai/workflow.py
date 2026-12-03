"""The AI workflow (Prompt.txt §12, steps A-H) as ordinary tested service functions.

"Build the workflow as ordinary tested service functions first. Introduce LangGraph only if a
genuine need for persistent multistep orchestration arises" (promprt2.txt). This module *is*
that first build; app.ai.langgraph_adapter wraps these same functions in a StateGraph for
callers that want LangGraph's execution model, without duplicating any decision logic.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal

from app.ai.background import BACKGROUND_NOTE, generate_background, reference_citations
from app.ai.citation import check_citations, extract_markers, normalise_markers
from app.ai.conversation import ResolvedTurn, conversational_reply, resolve_turn
from app.ai.facts import data_age_days, is_stale, render_facts
from app.ai.followups import suggest_followups
from app.ai.guidance import curated_guidance, is_curated, render_guidance_answer
from app.ai.indicators import select_evidence, summarise_trends
from app.ai.gemini import LLMError
from app.ai.models import (
    AnswerMode,
    Citation,
    CitationCheckResult,
    EvidenceBundle,
    QuestionIntent,
    QuestionRequest,
    StructuredSignal,
    WorkflowAnswer,
)
from app.ai.ports import (
    DocumentRetriever,
    EmbeddingProvider,
    GenerationRequest,
    LLMProvider,
    StructuredDataSource,
)
from app.ai.prompts import SYSTEM_PROMPT, render_user_prompt
from app.ai.scope import country_name
from app.ai.trace import build_trace

MAX_GENERATION_ATTEMPTS = 2  # bounded retries (promprt2.txt): one first try + one citation retry
DEFAULT_MATCH_COUNT = 6
# Includes the model's internal "thinking" tokens (about 800 at thinking_level=low, measured
# 2026-11-14); 1024 truncated answers mid-sentence.
DEFAULT_MAX_OUTPUT_TOKENS = 4096
DEFAULT_TIMEOUT_SECONDS = 40.0
GENERATION_TEMPERATURE = 0.0  # deterministic as the provider allows (reproducibility)

INSUFFICIENT_EVIDENCE_TEXT = (
    "I don't have enough retrieved evidence to answer this reliably. Please check the "
    "surveillance dashboard directly, or ask a more specific question (disease, country, time "
    "period) so I can look for matching observations and documents."
)

# Keywords that make a question look like it wants a number out of the database rather than
# (or in addition to) general explanation. Deliberately conservative: this only routes retrieval,
# it never decides what the answer says (spec rule: numbers always come from deterministic data).
_NUMERICAL_HINTS = re.compile(
    r"\b(how many|how much|trends?|trending|rate|positivity|count|cases?|number of|compare\w*|"
    r"comparison|increas\w*|decreas\w*|ris(?:e|es|ing|en)|fall(?:s|ing|en)?|latest|current\w*|"
    r"this week|last week|percent|%|fresh\w*|recent\w*|up[- ]to[- ]date|updated|delays?|"
    r"reliab\w*|data|chang\w*|weeks?|weekly|months?|monthly|over time|going (?:up|down)|"
    r"higher|lower|spik\w*|surg\w*|peak\w*|statistics|stats|"
    r"figures?|numbers?|tested|tests|specimens?|samples?|positives?|subtypes?|strains?|"
    r"lineages?|h1n1|h3n2|versus|vs\.?|anomal\w*|unusual|flag\w*|outbreaks?|missing|"
    r"sentinel|reported|week ending)\b",
    re.IGNORECASE,
)
_GUIDANCE_HINTS = re.compile(
    r"\b(what is|what are|explain|symptom|prevent|treatment|transmit|guidance|advice|should i|"
    r"risk factor|how does|why|doses?|vaccin\w*|immuni[sz]\w*|recommend\w*|protect\w*|"
    r"symptoms|official)\b",
    re.IGNORECASE,
)
# "What is the situation / activity level?" wants the data AND an explanation.
_OVERVIEW_HINTS = re.compile(
    r"\b(situation|activity|status|levels?|overview|update|how bad|tell me about)\b",
    re.IGNORECASE,
)
_CURRENT_THREAT_HINTS = re.compile(
    r"\b(most viral|most common virus|most dangerous|what'?s (spreading|going around|trending)|"
    r"currently spreading|right now|protect (myself|yourself)|how (do|can) i protect|"
    r"how (do|can) i (prevent|avoid) (getting|catching)|keep (myself|my family) safe)\b",
    re.IGNORECASE,
)


# --- A/B: interpret the question --------------------------------------------------------------


def classify_intent(question_text: str) -> QuestionIntent:
    wants_numbers = bool(_NUMERICAL_HINTS.search(question_text))
    wants_guidance = bool(_GUIDANCE_HINTS.search(question_text))
    if _OVERVIEW_HINTS.search(question_text):
        return "both"
    if wants_numbers and wants_guidance:
        return "both"
    if wants_numbers:
        return "numerical"
    return "guidance"  # the safe default: never silently skip retrieving explanatory evidence


# --- C/D: retrieve evidence --------------------------------------------------------------------


# Rows read per question before selection: enough for ~8 weeks of every FluNet series of two
# countries (about 16 rows per country-week). Selection then keeps at most MAX_EVIDENCE_ROWS.
FETCH_WINDOW_ROWS = 400


async def gather_structured_evidence(
    request: QuestionRequest, source: StructuredDataSource, *, limit: int = FETCH_WINDOW_ROWS
):
    """Newest rows for the scope, then the most relevant whole series (app.ai.indicators):
    the requested indicator/subtype, otherwise the total and the main surveillance stream, each
    with its last weeks in time order -- so a trend can be described, never guessed."""
    if request.countries:
        observations = []
        for code in request.countries:  # per country: one busy country cannot crowd out another
            observations += await source.fetch_observations(
                country_code=code, disease=request.disease, limit=limit
            )
    else:
        observations = await source.fetch_observations(
            country_code=request.country_code, disease=request.disease, limit=limit
        )
    return select_evidence(tuple(observations), request.text)


async def gather_document_evidence(
    request: QuestionRequest,
    embedder: EmbeddingProvider,
    retriever: DocumentRetriever,
    *,
    disease: str | None,
    match_count: int = DEFAULT_MATCH_COUNT,
    query_text: str | None = None,
    query_embedding: tuple[float, ...] | None = None,
):
    if query_embedding is None:
        query_embedding = await embedder.embed_query(query_text or request.text)
    documents = await retriever.retrieve(
        query_embedding,
        country_code=request.country_code,
        disease=disease,
        match_count=match_count,
    )
    return tuple(documents)


async def gather_top_signal(
    request: QuestionRequest, source: StructuredDataSource, *, limit: int = 5
) -> tuple[StructuredSignal, ...]:
    """Only runs when the caller did not already name a disease (never overrides an explicit
    scope) and the question reads like "what's currently most prevalent / how do I protect
    myself". Reuses app.surveillance.service.build_alerts()'s exact output via
    StructuredDataSource.fetch_top_signals -- the workflow never decides what's "trending" on
    its own, it only cites what the deterministic analysis engine already flagged.
    """
    if request.disease is not None:
        return ()
    if not _CURRENT_THREAT_HINTS.search(request.text):
        return ()
    signals = await source.fetch_top_signals(country_code=request.country_code, limit=limit)
    return tuple(signals)


async def build_evidence_bundle(
    request: QuestionRequest,
    intent: QuestionIntent,
    *,
    structured_source: StructuredDataSource,
    embedder: EmbeddingProvider,
    retriever: DocumentRetriever,
    query_text: str | None = None,
) -> EvidenceBundle:
    # Documents are also searched for any disease-scoped data question, so an answer about a
    # disease can carry that disease's approved prevention guidance ([D#]) next to the data.
    wants_documents = intent in ("guidance", "both") or request.disease is not None
    notes: list[str] = []

    # The embedding call is network-bound and independent of the database reads, so start it
    # first and overlap the two. (The database reads themselves stay sequential: they share one
    # connection.)
    embed_task: asyncio.Task[tuple[float, ...]] | None = None
    if wants_documents:
        embed_task = asyncio.create_task(embedder.embed_query(query_text or request.text))

    try:
        structured = (
            await gather_structured_evidence(request, structured_source)
            if intent in ("numerical", "both")
            else ()
        )
        signals = await gather_top_signal(request, structured_source) if wants_documents else ()
    except BaseException:
        if embed_task is not None:
            embed_task.cancel()
        raise

    # If the engine has already flagged a disease as currently elevated, re-scope document
    # retrieval to that disease's real prevention guidance instead of a generic, unscoped search
    # -- but never override a disease the caller explicitly named.
    effective_disease = request.disease
    if effective_disease is None and signals:
        effective_disease = signals[0].disease

    # Official guidance for the disease (verbatim, curated library). Deterministic: it needs no
    # embedding, no model and no surveillance rows, so a guidance question is never blocked by an
    # empty database or an unavailable Gemini.
    curated = (
        curated_guidance(effective_disease, request.text, allow_general=intent == "guidance")
        if intent in ("guidance", "both")
        else None
    )
    documents: tuple = curated.documents if curated else ()
    if embed_task is not None:
        try:
            embedding = await embed_task
            stored = await gather_document_evidence(
                request,
                embedder,
                retriever,
                disease=effective_disease,
                query_embedding=embedding,
            )
            seen = {d.chunk_id for d in documents}
            documents = documents + tuple(d for d in stored if d.chunk_id not in seen)
        except LLMError:
            # Embedding provider down or over quota: answer from the evidence we do have, and say
            # plainly which search did not run.
            notes.append(
                "The reviewed-document search was unavailable for this request; "
                + (
                    "official guidance from VirusWatch's verbatim guidance library was used."
                    if curated
                    else "guidance documents were not consulted."
                )
            )
    return EvidenceBundle(
        structured=structured,
        documents=documents,
        signals=signals,
        trends=summarise_trends(structured),
        references=curated.links if curated else (),
        guidance_topics=curated.topics if curated else (),
        notes=tuple(notes),
    )


# --- H helpers: turn the bundle into citations / periods / timestamps --------------------------


def _obs_api_path(country: str, disease: str, indicator: str) -> str:
    return (
        f"/api/v1/surveillance/observations?country={country}&disease={disease}"
        f"&indicator={indicator}"
    )


def build_citations(
    bundle: EvidenceBundle,
    *,
    today: date | None = None,
    cited: set[str] | None = None,
) -> tuple[Citation, ...]:
    """One citation per piece of evidence, with provenance a reader can check.

    `cited` is the set of markers the (verified) answer text actually used; None means "no model
    text to compare against" (conversational or data-only answers), where `cited_in_answer`
    stays None rather than implying anything.
    """

    def used(marker: str) -> bool | None:
        return None if cited is None else marker in cited

    citations: list[Citation] = []
    for i, obs in enumerate(bundle.structured, start=1):
        marker = f"[S{i}]"
        age = data_age_days(obs.period_end, today) if today else None
        citations.append(
            Citation(
                marker=marker,
                kind="structured",
                label=f"{obs.geography_name} {obs.disease}/{obs.indicator} "
                f"{obs.period_start}..{obs.period_end}",
                source_url=obs.source_url,
                retrieved_at=obs.retrieved_at,
                publisher=obs.source_publisher or obs.source_name,
                licence=obs.license_name,
                terms_verified=obs.terms_verified,
                reporting_period=f"{obs.period_start}..{obs.period_end}",
                data_status=obs.data_status,
                quality_flags=obs.quality_flags,
                data_age_days=age,
                is_stale=is_stale(obs.period_end, today) if today else None,
                api_path=_obs_api_path(obs.country_code, obs.disease, obs.indicator),
                cited_in_answer=used(marker),
            )
        )
    for i, doc in enumerate(bundle.documents, start=1):
        marker = f"[D{i}]"
        citations.append(
            Citation(
                marker=marker,
                kind="document",
                label=f"{doc.title} ({doc.publisher})",
                source_url=doc.source_url,
                retrieved_at=doc.retrieved_at,
                publisher=doc.publisher,
                authority_level=doc.authority_level,
                excerpt=doc.content[:400],
                cited_in_answer=used(marker),
            )
        )
    for i, sig in enumerate(bundle.signals, start=1):
        marker = f"[T{i}]"
        citations.append(
            Citation(
                marker=marker,
                kind="signal",
                label=f"{sig.geography_name} {sig.disease}/{sig.indicator} flagged {sig.signal} "
                f"{sig.period_start}..{sig.period_end}",
                source_url=None,
                retrieved_at=None,
                reporting_period=f"{sig.period_start}..{sig.period_end}",
                api_path=(
                    f"/api/v1/surveillance/alerts?country={sig.country_code}&disease={sig.disease}"
                ),
                cited_in_answer=used(marker),
            )
        )
    citations.extend(bundle.references)  # further official reading ([R#], links only)
    return tuple(citations)


def reporting_periods(bundle: EvidenceBundle) -> tuple[str, ...]:
    periods = {
        f"{o.period_start.isoformat()}..{o.period_end.isoformat()}" for o in bundle.structured
    }
    return tuple(sorted(periods))


def last_update_timestamps(bundle: EvidenceBundle) -> tuple[str, ...]:
    stamps: set[str] = set()
    for o in bundle.structured:
        if o.retrieved_at:
            stamps.add(o.retrieved_at.isoformat())
    for d in bundle.documents:
        if d.retrieved_at:
            stamps.add(d.retrieved_at.isoformat())
    return tuple(sorted(stamps))


_COMPARE_HINT = re.compile(
    r"\b(compare|comparison|versus|vs\.?|difference between|better than)\b", re.I
)


def build_limitations(
    bundle: EvidenceBundle,
    intent: QuestionIntent,
    *,
    today: date | None = None,
    request: QuestionRequest | None = None,
) -> tuple[str, ...]:
    notes: list[str] = []
    if intent in ("numerical", "both") and not bundle.structured:
        where = _scope_phrase(request)
        notes.append(
            f"No surveillance observations{where} are stored in VirusWatch, so no figures can "
            "be reported for this question. Data that has not been ingested is not the same as "
            "zero cases."
        )
    if intent in ("guidance", "both") and not bundle.documents:
        notes.append("No approved reference documents matched this question.")
    if any(o.data_status != "reported" for o in bundle.structured):
        notes.append("Some observations are provisional, revised or estimated, not final counts.")
    if any(o.quality_flags for o in bundle.structured):
        notes.append("Some observations carry data-quality flags; treat them as approximate.")
    if any(o.value is None for o in bundle.structured):
        notes.append("Some periods have no reported value; a missing value is never zero.")
    if today is not None:
        stale = [o for o in bundle.structured if is_stale(o.period_end, today)]
        if stale:
            newest = max(o.period_end for o in bundle.structured)
            notes.append(
                f"The newest data point covers a period ending {newest} "
                f"({data_age_days(newest, today)} days ago); surveillance is reported with a "
                "delay and recent weeks may be revised."
            )
    if bundle.structured and not notes_contains(notes, "delay"):
        notes.append("Surveillance data are reported with a delay and recent weeks may be revised.")
    if any(d.authority_level == "peer_reviewed" for d in bundle.documents):
        notes.append("Some cited material is a research finding, not an official recommendation.")
    if bundle.signals:
        notes.append(
            "The disease discussed was selected automatically from currently flagged "
            "surveillance signals [T#], not named by the question; ask about a specific "
            "disease for a more targeted answer."
        )
    if request is not None and _COMPARE_HINT.search(request.text):
        notes.append(
            "Only influenza positivity is comparable across countries, because surveillance "
            "systems differ in testing and reporting; VirusWatch never ranks or scores countries."
        )
    notes.extend(bundle.notes)
    return tuple(notes)


def notes_contains(notes: list[str], word: str) -> bool:
    return any(word in n for n in notes)


def _scope_phrase(request: QuestionRequest | None) -> str:
    if request is None:
        return ""
    parts = []
    if request.disease:
        parts.append(request.disease.replace("_", " "))
    if request.country_code:
        parts.append("for " + (country_name(request.country_code) or request.country_code))
    return (" on " + " ".join(parts)) if parts else ""


# --- F/G: generate and verify -------------------------------------------------------------------


DraftStatus = Literal["verified", "unavailable", "unverified"]


@dataclass(frozen=True)
class _DraftResult:
    text: str
    model_identifier: str | None
    citation_ok: bool
    status: DraftStatus = "unverified"
    attempts: int = 0
    check: CitationCheckResult | None = None


def _retry_feedback(check: CitationCheckResult) -> str:
    problems: list[str] = []
    if check.unknown_markers:
        problems.append(
            f"you cited markers that were not supplied: {', '.join(check.unknown_markers)}"
        )
    if check.unsupported_numbers:
        problems.append(
            "these numbers do not appear in the evidence: " + ", ".join(check.unsupported_numbers)
        )
    if check.uncited_sentences or check.unsupported_markers:
        problems.append("some sentences stated a number without a [S#]/[D#]/[T#] marker")
    detail = "; ".join(problems) or "it could not be verified"
    return (
        f"\n\nYour previous answer failed verification ({detail}). Answer again using ONLY the "
        "[S#]/[D#]/[T#] markers listed above, copy every number exactly as written in the "
        "evidence, and say the evidence is insufficient rather than estimating."
    )


async def _generate_with_bounded_retries(
    request: QuestionRequest,
    bundle: EvidenceBundle,
    llm: LLMProvider | None,
    *,
    turn: ResolvedTurn | None = None,
    today: date | None = None,
) -> _DraftResult:
    if llm is None or bundle.is_empty:
        return _DraftResult(text="", model_identifier=None, citation_ok=False, status="unavailable")

    user_prompt = render_user_prompt(
        request.text,
        bundle,
        history=request.history,
        scope=turn.scope if turn else None,
        today=today,
    )
    allowed_question_text = request.text + " " + " ".join(t.text for t in request.history)
    last_text = ""
    model_identifier: str | None = None
    check: CitationCheckResult | None = None
    attempts = 0
    for attempt in range(1, MAX_GENERATION_ATTEMPTS + 1):
        prompt = user_prompt
        if attempt > 1 and check is not None:
            prompt += _retry_feedback(check)
        attempts = attempt
        try:
            result = await llm.generate(
                GenerationRequest(
                    system_prompt=SYSTEM_PROMPT,
                    user_prompt=prompt,
                    max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
                    timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
                    temperature=GENERATION_TEMPERATURE,
                )
            )
        except LLMError:
            return _DraftResult(
                text="",
                model_identifier=None,
                citation_ok=False,
                status="unavailable",
                attempts=attempts,
            )
        last_text = normalise_markers(result.text)
        model_identifier = result.model_identifier
        check = check_citations(last_text, bundle, question_text=allowed_question_text)
        if check.all_supported:
            return _DraftResult(
                text=last_text,
                model_identifier=model_identifier,
                citation_ok=True,
                status="verified",
                attempts=attempts,
                check=check,
            )
    return _DraftResult(
        text=last_text,
        model_identifier=model_identifier,
        citation_ok=False,
        status="unverified",
        attempts=attempts,
        check=check,
    )


# --- assembling the final answer ---------------------------------------------------------------


def _data_only_text(bundle: EvidenceBundle, status: DraftStatus) -> str:
    if status == "unverified":
        why = (
            "An AI interpretation was drafted but could not be verified against the evidence, "
            "so it was discarded."
        )
    else:
        why = "An AI interpretation is not available right now."
    shown = []
    if bundle.structured:
        shown.append(f"{len(bundle.structured)} reported data point(s)")
    if bundle.signals:
        shown.append(f"{len(bundle.signals)} statistical screening flag(s)")
    if bundle.documents:
        shown.append(f"{len(bundle.documents)} guidance source(s)")
    return f"{why} Showing the verified evidence only: {', '.join(shown)}."


def conversational_answer(turn: ResolvedTurn, now: datetime) -> WorkflowAnswer:
    """Greetings, thanks, goodbyes and "what can you do?": no retrieval, no surveillance claim."""
    empty = EvidenceBundle()
    return WorkflowAnswer(
        answer_text=conversational_reply(turn.kind) or "",
        citations=(),
        reporting_periods=(),
        last_update_timestamps=(),
        limitations=(),
        intent="guidance",
        insufficient_evidence=False,
        turn_kind=turn.kind,
        answer_mode="conversational",
        follow_ups=suggest_followups(
            kind=turn.kind, scope=turn.scope, bundle=empty, answer_mode="conversational"
        ),
        scope=turn.scope,
        trace=build_trace(
            question_text=turn.request.text,
            bundle=empty,
            answer_mode="conversational",
            generated_at=now,
            model_identifier=None,
            temperature=None,
            generation_attempts=0,
        ),
    )


async def finalize_answer(
    turn: ResolvedTurn,
    intent: QuestionIntent,
    bundle: EvidenceBundle,
    llm: LLMProvider | None,
    now: datetime,
) -> WorkflowAnswer:
    """Steps F-H, shared by answer_question and the LangGraph adapter so there is one decision
    path. Never shows model text that failed verification; falls back to code-rendered evidence.
    """
    today = now.date()
    request = turn.request
    limitations = build_limitations(bundle, intent, today=today, request=request)
    mode: AnswerMode
    scope_notes = turn.notes

    def trace(mode_: AnswerMode, draft: _DraftResult | None) -> object:
        return build_trace(
            question_text=request.text,
            bundle=bundle,
            answer_mode=mode_,
            generated_at=now,
            model_identifier=draft.model_identifier if draft else None,
            temperature=GENERATION_TEMPERATURE if draft and draft.attempts else None,
            generation_attempts=draft.attempts if draft else 0,
        )

    if bundle.is_empty and llm is not None and turn.kind in ("question", "followup"):
        background = await generate_background(
            question=request.text, history=request.history, scope=turn.scope, llm=llm
        )
        if background is not None:
            mode = "general_background"
            return WorkflowAnswer(
                answer_text=background.text,
                citations=background.citations,
                reporting_periods=(),
                last_update_timestamps=(),
                limitations=(BACKGROUND_NOTE, *limitations),
                intent=intent,
                insufficient_evidence=True,
                model_identifier=background.model_identifier,
                turn_kind=turn.kind,
                answer_mode=mode,
                follow_ups=suggest_followups(
                    kind=turn.kind, scope=turn.scope, bundle=bundle, answer_mode=mode
                ),
                data_notes=scope_notes,
                scope=turn.scope,
                trace=trace(mode, None),  # type: ignore[arg-type]
            )

    if bundle.is_empty:
        mode = "insufficient_evidence"
        if llm is None:
            unavailable: tuple[str, ...] = (
                "The AI model is not configured on this server (no Gemini API key), so only "
                "stored evidence can be shown.",
            )
        elif turn.kind in ("question", "followup"):
            unavailable = (
                "The AI model could not produce an answer just now (it may be temporarily busy). "
                "Please try again in a moment; official sources are linked below.",
            )
        else:
            unavailable = ()
        references = (
            reference_citations(request.text, turn.scope)
            if turn.kind in ("question", "followup")
            else ()
        )
        return WorkflowAnswer(
            answer_text=INSUFFICIENT_EVIDENCE_TEXT,
            citations=references,
            reporting_periods=(),
            last_update_timestamps=(),
            limitations=(limitations or ("No evidence was available for this question.",))
            + unavailable,
            intent=intent,
            insufficient_evidence=True,
            turn_kind=turn.kind,
            answer_mode=mode,
            follow_ups=suggest_followups(
                kind=turn.kind, scope=turn.scope, bundle=bundle, answer_mode=mode
            ),
            data_notes=scope_notes,
            scope=turn.scope,
            trace=trace(mode, None),  # type: ignore[arg-type]
        )

    draft = await _generate_with_bounded_retries(
        request, bundle, llm, turn=turn, today=today
    )
    facts = render_facts(bundle, today)

    curated = tuple(
        (f"[D{i}]", d) for i, d in enumerate(bundle.documents, start=1) if is_curated(d)
    )
    if draft.citation_ok:
        mode = "verified_generation"
        text = draft.text
        citations = build_citations(bundle, today=today, cited=extract_markers(text))
        extra: tuple[str, ...] = ()
    elif curated:
        # No verified model text, but official guidance answers the question: quote it.
        mode = "official_guidance"
        disease = turn.scope.disease or curated[0][1].disease or "this disease"
        text = render_guidance_answer(curated, bundle.guidance_topics, disease)
        if bundle.structured:
            text += "\n\nSurveillance data for this question is listed below, exactly as reported."
        citations = build_citations(bundle, today=today, cited=extract_markers(text))
        extra = (
            (
                "The AI model was unavailable, so this answer quotes official guidance "
                "directly instead of an AI-written explanation."
            )
            if draft.status == "unavailable"
            else (
                "An AI-written answer could not be verified against the sources, so official "
                "guidance is quoted directly instead."
            ),
        )
    else:
        mode = "data_only"
        text = _data_only_text(bundle, draft.status)
        citations = build_citations(bundle, today=today)
        extra = (
            ("The AI interpretation could not be verified against the retrieved evidence.",)
            if draft.status == "unverified"
            else ()
        )

    return WorkflowAnswer(
        answer_text=text,
        citations=citations,
        reporting_periods=reporting_periods(bundle),
        last_update_timestamps=last_update_timestamps(bundle),
        limitations=limitations + extra,
        intent=intent,
        insufficient_evidence=False,
        model_identifier=draft.model_identifier if draft.citation_ok else None,
        turn_kind=turn.kind,
        answer_mode=mode,
        facts=facts,
        follow_ups=suggest_followups(
            kind=turn.kind, scope=turn.scope, bundle=bundle, answer_mode=mode
        ),
        data_notes=scope_notes,
        scope=turn.scope,
        trace=trace(mode, draft),  # type: ignore[arg-type]
    )


async def answer_question(
    request: QuestionRequest,
    *,
    structured_source: StructuredDataSource,
    embedder: EmbeddingProvider,
    retriever: DocumentRetriever,
    llm: LLMProvider | None,
    now: datetime | None = None,
) -> WorkflowAnswer:
    """Resolve conversation and scope, retrieve evidence, and build a verified answer."""
    now = now or datetime.now(UTC)
    turn = resolve_turn(request)
    if conversational_reply(turn.kind) is not None:
        return conversational_answer(turn, now)

    intent = classify_intent(turn.intent_text)
    bundle = await build_evidence_bundle(
        turn.request,
        intent,
        structured_source=structured_source,
        embedder=embedder,
        retriever=retriever,
        query_text=turn.retrieval_text,
    )
    return await finalize_answer(turn, intent, bundle, llm, now)
