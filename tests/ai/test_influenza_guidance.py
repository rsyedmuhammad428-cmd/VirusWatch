"""Acceptance test: influenza prevention/care questions must be answered from official guidance
even when there is NO surveillance data, NO stored RAG document and Gemini is DOWN (HTTP 429).

Written first, against the code as it was, to show the failure; then the fix was made.
"""

from __future__ import annotations

import pytest

from app.ai.gemini import LLMError
from app.ai.models import QuestionRequest
from app.ai.ports import GenerationRequest, GenerationResult
from app.ai.workflow import answer_question
from tests.ai.fakes import (
    FakeDocumentRetriever,
    FakeEmbeddingProvider,
    FakeLLMProvider,
    FakeStructuredDataSource,
)

WHO_FACT_SHEET = "https://www.who.int/news-room/fact-sheets/detail/influenza-(seasonal)"


class QuotaExhaustedLLM:
    """What the live key returns today: every call fails with 429 RESOURCE_EXHAUSTED."""

    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        self.calls += 1
        raise LLMError("Gemini request failed: 429 RESOURCE_EXHAUSTED")


# question -> phrases (lower-case) that a correct, influenza-specific answer must contain
CASES = {
    "How can I protect myself from influenza?": ["vaccination", "wash", "cough"],
    "How to protect themselves for influenza?": ["vaccination", "wash"],
    "How does influenza spread?": ["cough", "sneez", "hands"],
    "How can I protect my children from flu?": ["children", "vaccination"],
    "What should I do if I get influenza?": ["stay home", "rest", "fluids", "medical care"],
}


async def _ask(question: str, llm):
    return await answer_question(
        QuestionRequest(text=question),
        structured_source=FakeStructuredDataSource(),  # no surveillance data at all
        embedder=FakeEmbeddingProvider(fail=True),  # embedding (Gemini) also down
        retriever=FakeDocumentRetriever(),  # document store empty
        llm=llm,
    )


@pytest.mark.parametrize("question", list(CASES))
@pytest.mark.parametrize("llm_kind", ["quota_exhausted", "not_configured"])
async def test_answers_from_official_guidance_without_data_or_gemini(question, llm_kind):
    llm = QuotaExhaustedLLM() if llm_kind == "quota_exhausted" else None
    answer = await _ask(question, llm)

    assert not answer.insufficient_evidence, answer.answer_text
    assert answer.answer_mode == "official_guidance"
    text = answer.answer_text.lower()
    for phrase in CASES[question]:
        assert phrase in text, f"{phrase!r} missing from: {answer.answer_text}"

    documents = [c for c in answer.citations if c.kind == "document"]
    assert documents, "no official guidance citation"
    assert all(c.source_url == WHO_FACT_SHEET for c in documents)
    assert all(c.marker in answer.answer_text for c in documents)  # every quote is cited inline
    # Further official reading (not quoted): CDC and Pakistan NIH pages, as links.
    links = {c.source_url for c in answer.citations if c.kind == "reference"}
    assert any("cdc.gov/flu" in u for u in links)
    assert any("nih.org.pk" in u for u in links)


async def test_guidance_text_is_verbatim_official_wording_not_generated():
    from app.ai.guidance import load_guidance

    import re

    library = {p.text for p in load_guidance("influenza").passages}
    for question in CASES:
        answer = await _ask(question, None)
        # every bullet of the answer is exactly one official passage plus its marker
        bullets = [line[2:] for line in answer.answer_text.splitlines() if line.startswith("- ")]
        assert bullets
        for bullet in bullets:
            quoted = re.sub(r"\s\[D\d+\]$", "", bullet)
            assert quoted in library, quoted
        # citation excerpts (capped at 400 characters) are prefixes of those passages
        excerpts = [c.excerpt for c in answer.citations if c.kind == "document"]
        assert all(any(p.startswith(e) for p in library) for e in excerpts)


async def test_gemini_answer_is_still_used_when_available_and_verified():
    llm = FakeLLMProvider(
        answers=["Vaccination is the best way to prevent influenza [D1]."]
    )
    answer = await _ask("How can I protect myself from influenza?", llm)
    assert answer.answer_mode == "verified_generation"
    assert llm.calls, "Gemini was not consulted"
    assert "[D1]" in llm.calls[0].user_prompt  # the official passages were given as evidence


async def test_disease_without_curated_guidance_does_not_borrow_influenza_advice():
    answer = await _ask("How can I protect myself from malaria?", None)
    assert answer.answer_mode != "official_guidance"
    assert all("influenza" not in (c.label or "").lower() for c in answer.citations)


async def test_passages_about_the_asked_topic_come_first():
    answer = await _ask("How does influenza spread?", None)
    first_bullet = next(l for l in answer.answer_text.splitlines() if l.startswith("- "))
    assert "spreads easily" in first_bullet
