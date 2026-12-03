"""General-background answers: chatbot-style help when VirusWatch has no matching evidence,
fenced so it can never show an invented figure, claim, or link."""

from __future__ import annotations

from app.ai.background import is_acceptable
from tests.ai.fakes import FakeLLMProvider
from tests.ai.test_assistant_workflow import ask
from tests.ai.test_facts_numbers_followups_trace import obs

GOOD = (
    "Dengue is a mosquito-borne viral illness. It spreads through the bite of infected mosquitoes, "
    "and prevention focuses on avoiding bites and removing standing water. Seek care from a "
    "qualified health professional if you feel unwell."
)


async def test_empty_database_still_gives_a_real_answer_with_reference_links():
    llm = FakeLLMProvider(answers=[GOOD])
    answer, *_ = await ask("What is dengue and how do I protect myself?", llm=llm)
    assert answer.answer_mode == "general_background"
    assert answer.answer_text == GOOD
    assert answer.insufficient_evidence is True  # no VirusWatch evidence was used
    urls = [c.source_url for c in answer.citations]
    assert any("dengue" in u for u in urls) and all(
        u.startswith("https://www.who.int") for u in urls
    )
    assert all(c.kind == "reference" for c in answer.citations)
    assert any("general background" in lim.lower() for lim in answer.limitations)
    assert answer.follow_ups
    assert answer.facts == ()  # nothing is presented as an observed fact


async def test_an_answer_with_an_invented_figure_is_never_shown():
    llm = FakeLLMProvider(
        answers=["Dengue kills 5 percent of patients, which is very high indeed."]
    )
    answer, *_ = await ask("What is dengue?", llm=llm)
    assert answer.answer_mode == "insufficient_evidence"
    assert "5" not in answer.answer_text
    assert len(llm.calls) == 2  # one retry, then discarded


async def test_retry_can_recover_when_the_first_draft_has_digits():
    llm = FakeLLMProvider(answers=["It takes 7 days to recover from malaria, usually.", GOOD])
    answer, *_ = await ask("What is malaria?", llm=llm)
    assert answer.answer_mode == "general_background" and answer.answer_text == GOOD


async def test_model_supplied_links_are_rejected():
    assert not is_acceptable(
        "See https://evil.example for details about measles transmission.", "x"
    )
    assert not is_acceptable("short", "x")
    assert is_acceptable(GOOD, "What is dengue?")
    assert is_acceptable("The COVID-19 vaccine helps protect people from severe illness.", "flu?")
    assert not is_acceptable("Around 40 percent of people recover without care at home.", "flu?")
    assert is_acceptable(
        "The 2019 variants differ in how they spread between people.", "since 2019"
    )


async def test_no_model_configured_says_so_and_still_offers_suggestions():
    answer, *_ = await ask("What is dengue?", llm=None)
    assert answer.answer_mode == "insufficient_evidence"
    assert any("not configured" in lim for lim in answer.limitations)
    assert answer.follow_ups


async def test_real_data_takes_priority_over_background():
    llm = FakeLLMProvider(answers=["Positivity was 12.5 percent [S1]."])
    answer, *_ = await ask("latest influenza positivity in Pakistan", observations=[obs()], llm=llm)
    assert answer.answer_mode == "verified_generation"


async def test_greetings_never_use_the_background_path():
    llm = FakeLLMProvider(answers=[GOOD])
    answer, *_ = await ask("hello", llm=llm)
    assert answer.answer_mode == "conversational" and llm.calls == []
