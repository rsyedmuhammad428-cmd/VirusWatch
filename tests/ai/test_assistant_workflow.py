"""End-to-end behaviour of the AI research assistant, against fakes (no network, no database).

Covers: conversational turns, follow-up context, factual accuracy of what is shown, verified
citations with provenance, discard of unverifiable model text, transparent handling of missing,
stale and delayed data, graceful degradation, and reproducibility.
"""

from __future__ import annotations

import datetime

from app.ai.models import ConversationTurn
from app.ai.workflow import answer_question
from tests.ai.fakes import (
    FakeDocumentRetriever,
    FakeEmbeddingProvider,
    FakeLLMProvider,
    FakeStructuredDataSource,
    make_question,
)
from tests.ai.test_facts_numbers_followups_trace import NOW, doc, obs


async def ask(question, *, observations=(), documents=(), llm=None, embedder=None, **kw):
    structured = FakeStructuredDataSource(observations=list(observations))
    retriever = FakeDocumentRetriever(documents=list(documents))
    embedder = embedder or FakeEmbeddingProvider()
    answer = await answer_question(
        question if not isinstance(question, str) else make_question(question),
        structured_source=structured,
        embedder=embedder,
        retriever=retriever,
        llm=llm,
        now=NOW,
        **kw,
    )
    return answer, structured, retriever, embedder


# --- conversational turns -----------------------------------------------------------------------


async def test_greeting_touches_no_data_source_and_no_model():
    llm = FakeLLMProvider()
    answer, structured, retriever, embedder = await ask("Hello!", llm=llm)
    assert answer.answer_mode == "conversational"
    assert answer.turn_kind == "greeting"
    assert not answer.insufficient_evidence
    assert answer.citations == () and answer.facts == ()
    assert structured.last_call is None and retriever.last_call is None
    assert embedder.queries == [] and llm.calls == []
    assert answer.follow_ups  # starter suggestions


async def test_greeting_works_even_with_an_empty_database():
    answer, *_ = await ask("hi", observations=[], documents=[])
    assert answer.answer_text.startswith("Hi")


async def test_help_question_explains_the_three_evidence_types_and_limits():
    answer, *_ = await ask("What can you do?")
    assert answer.turn_kind == "capabilities"
    assert "AI interpretation" in answer.answer_text
    assert "diagnose" in answer.answer_text


# --- understanding scope and follow-ups ---------------------------------------------------------


async def test_scope_named_in_the_question_filters_the_data_request():
    _, structured, *_ = await ask("What is the latest dengue data for Pakistan?")
    assert structured.last_call["disease"] == "dengue"
    assert structured.last_call["country_code"] == "PK"


async def test_followup_is_resolved_against_earlier_user_turns():
    history = (
        ConversationTurn("user", "What is the latest dengue data for Pakistan?"),
        ConversationTurn("assistant", "No dengue data are stored."),
    )
    answer, structured, *_ = await ask(
        make_question("what about malaria?", history=history), observations=[obs(disease="malaria")]
    )
    assert structured.last_call["disease"] == "malaria"
    assert structured.last_call["country_code"] == "PK"  # inherited
    assert answer.turn_kind == "followup"
    assert answer.scope.country_source == "history"
    assert any("follow-up" in n for n in answer.data_notes)  # disclosed to the reader


async def test_followup_retrieval_query_carries_the_earlier_question():
    history = (ConversationTurn("user", "What is the latest dengue data for Pakistan?"),)
    _, _, _, embedder = await ask(
        make_question("how reliable is that?", history=history), observations=[obs()]
    )
    # reliability is a data question -> numerical intent -> no embedding needed; use a guidance one
    _, _, _, embedder = await ask(make_question("why?", history=history), documents=[doc()])
    assert any("dengue" in q for q in embedder.queries)


async def test_prompt_contains_earlier_user_questions_but_never_earlier_assistant_text():
    history = (
        ConversationTurn("user", "Tell me about dengue in Pakistan"),
        ConversationTurn("assistant", "SECRET-ASSISTANT-CLAIM measles is rampant"),
    )
    llm = FakeLLMProvider(answers=["The value is 12.5 percent [S1]."])
    await ask(
        make_question("and the latest value?", history=history),
        observations=[obs(disease="dengue")],
        llm=llm,
    )
    prompt = llm.calls[0].user_prompt
    assert "Tell me about dengue in Pakistan" in prompt
    assert "SECRET-ASSISTANT-CLAIM" not in prompt
    assert "not evidence" in prompt


# --- factual accuracy and verification ----------------------------------------------------------


async def test_verified_answer_exposes_exact_data_and_marks_what_was_actually_cited():
    llm = FakeLLMProvider(answers=["Positivity was 12.5 percent for 5 to 11 October 2026 [S2]."])
    answer, *_ = await ask(
        "What is the latest influenza positivity in Pakistan?",
        observations=[
            obs(),
            obs(
                period_end=datetime.date(2026, 10, 4),
                period_start=datetime.date(2026, 9, 28),
                value=9.0,
            ),
        ],
        llm=llm,
    )
    assert answer.answer_mode == "verified_generation"
    assert answer.model_identifier == "fake-gemini-model"
    cited = {c.marker: c.cited_in_answer for c in answer.citations}
    assert cited == {"[S1]": False, "[S2]": True}
    observed = [f for f in answer.facts if f.kind == "observed"]
    # Evidence is in time order (oldest first) so a trend reads naturally.
    assert "9 percent" in observed[0].text and "12.5 percent" in observed[1].text
    trend = [f for f in answer.facts if f.kind == "trend"]
    assert len(trend) == 1 and "up from 9%" in trend[0].text and "3.5 percentage points" in trend[0].text
    assert llm.calls[0].temperature == 0.0  # deterministic as the provider allows


async def test_a_fabricated_number_is_discarded_and_the_exact_data_is_shown_instead():
    llm = FakeLLMProvider(answers=["Positivity was 13 percent [S1]."])  # 12.5 is the truth
    answer, *_ = await ask(
        "What is the latest influenza positivity in Pakistan?", observations=[obs()], llm=llm
    )
    assert len(llm.calls) == 2  # one bounded retry
    assert answer.answer_mode == "data_only"
    assert "13 percent" not in answer.answer_text
    assert answer.model_identifier is None
    assert "12.5 percent" in answer.facts[0].text
    assert "could not be verified" in " ".join(answer.limitations)


async def test_retry_tells_the_model_exactly_which_numbers_were_unsupported():
    llm = FakeLLMProvider(
        answers=["Positivity was 13 percent [S1].", "Positivity was 12.5 percent [S1]."]
    )
    answer, *_ = await ask(
        "What is the latest influenza positivity in Pakistan?", observations=[obs()], llm=llm
    )
    assert "do not appear in the evidence: 13" in llm.calls[1].user_prompt
    assert answer.answer_mode == "verified_generation"
    assert answer.trace.generation_attempts == 2


async def test_a_citation_to_evidence_that_was_never_supplied_is_discarded():
    llm = FakeLLMProvider(answers=["Positivity was 12.5 percent [S7]."])
    answer, *_ = await ask(
        "What is the latest influenza positivity in Pakistan?", observations=[obs()], llm=llm
    )
    assert answer.answer_mode == "data_only"
    assert "S7" not in answer.answer_text


async def test_citations_carry_provenance_a_reader_can_check():
    o = obs(
        source_url="https://www.who.int/tools/flunet",
        source_publisher="World Health Organization",
        license_name="WHO terms",
        terms_verified=False,
        observation_id="abc",
    )
    answer, *_ = await ask("latest influenza positivity in Pakistan", observations=[o])
    c = answer.citations[0]
    assert c.source_url == "https://www.who.int/tools/flunet"  # clickable original source
    assert c.publisher == "World Health Organization"
    assert c.licence == "WHO terms" and c.terms_verified is False
    assert c.reporting_period == "2026-10-05..2026-10-11"
    assert c.api_path.startswith("/api/v1/surveillance/observations?country=PK&disease=influenza")
    assert c.data_age_days == 3 and c.is_stale is False


async def test_guidance_sources_are_shown_with_their_excerpt_when_no_model_is_available():
    answer, *_ = await ask(
        "How many doses of measles vaccine are recommended?", documents=[doc()], llm=None
    )
    assert answer.answer_mode == "data_only"
    c = answer.citations[0]
    assert c.kind == "document" and c.source_url == "https://www.cdc.gov/measles/"
    assert "97%" in c.excerpt  # the reader can check the passage itself
    assert c.authority_level == "official"


# --- uncertainty, missing data and delays -------------------------------------------------------


async def test_no_data_for_the_asked_scope_is_stated_plainly_not_filled_in():
    answer, *_ = await ask("What is the latest dengue data for Pakistan?", observations=[])
    assert answer.insufficient_evidence
    assert answer.answer_mode == "insufficient_evidence"
    text = " ".join(answer.limitations)
    assert "dengue" in text and "Pakistan" in text
    assert "not the same as zero" in text
    assert answer.facts == ()


async def test_stale_data_is_flagged_everywhere_it_appears():
    old = obs(period_start=datetime.date(2026, 7, 1), period_end=datetime.date(2026, 7, 7))
    answer, *_ = await ask(
        "What is the latest influenza positivity in Pakistan?", observations=[old]
    )
    assert answer.citations[0].is_stale is True
    assert any("ago" in c for c in answer.facts[0].caveats)
    assert any("revised" in n and "days ago" in n for n in answer.limitations)


async def test_reporting_delay_is_always_disclosed_with_numeric_data():
    answer, *_ = await ask(
        "What is the latest influenza positivity in Pakistan?", observations=[obs()]
    )
    assert any("delay" in n for n in answer.limitations)


async def test_a_missing_value_is_reported_as_missing_not_zero():
    answer, *_ = await ask(
        "What is the latest influenza positivity in Pakistan?", observations=[obs(value=None)]
    )
    assert "missing, not zero" in answer.facts[0].text
    assert any("never zero" in n for n in answer.limitations)


async def test_comparison_questions_carry_the_comparability_caveat():
    answer, *_ = await ask(
        "Compare influenza positivity between Pakistan and the US", observations=[obs()]
    )
    assert any("never ranks" in n for n in answer.limitations)


# --- reliability and reproducibility ------------------------------------------------------------


async def test_embedding_failure_degrades_to_structured_evidence_instead_of_erroring():
    answer, *_ = await ask(
        "What is the latest influenza data in Pakistan and how can I protect myself?",
        observations=[obs()],
        embedder=FakeEmbeddingProvider(fail=True),
    )
    assert answer.facts  # the data we did have is still shown
    assert any("document search was unavailable" in n for n in answer.limitations)
    # ...and the protection half of the question is still answered from official guidance
    assert any(c.kind == "document" for c in answer.citations)


async def test_identical_inputs_give_identical_answers_and_traces():
    llm1 = FakeLLMProvider(answers=["Positivity was 12.5 percent [S1]."])
    llm2 = FakeLLMProvider(answers=["Positivity was 12.5 percent [S1]."])
    q = "What is the latest influenza positivity in Pakistan?"
    a, *_ = await ask(q, observations=[obs()], llm=llm1)
    b, *_ = await ask(q, observations=[obs()], llm=llm2)
    assert a == b
    assert a.trace.evidence_sha256 == b.trace.evidence_sha256


async def test_trace_records_how_the_answer_was_produced():
    llm = FakeLLMProvider(answers=["Positivity was 12.5 percent [S1]."])
    answer, *_ = await ask("latest influenza positivity in Pakistan", observations=[obs()], llm=llm)
    t = answer.trace
    assert t.answer_mode == "verified_generation" and t.temperature == 0.0
    assert t.model_identifier == "fake-gemini-model"
    assert t.evidence_counts["structured"] == 1
    assert t.generated_at == NOW.isoformat()


async def test_follow_up_suggestions_are_offered_with_their_scope():
    answer, *_ = await ask("latest influenza positivity in Pakistan", observations=[obs()])
    assert answer.follow_ups
    assert all(f.question.endswith("?") for f in answer.follow_ups)
    assert any(f.disease == "influenza" and f.country_code == "PK" for f in answer.follow_ups)
