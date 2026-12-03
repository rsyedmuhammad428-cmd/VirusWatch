"""Intent understanding: scope detection, greetings and follow-up resolution.

All deterministic (no model), so these are exact assertions, not statistical ones.
"""

from __future__ import annotations

import pytest

from app.ai.conversation import (
    CAPABILITIES_REPLY,
    GREETING_REPLY,
    classify_turn,
    conversational_reply,
    resolve_turn,
)
from app.ai.models import ConversationTurn, QuestionRequest
from app.ai.scope import extract_scope


def _user(text: str) -> ConversationTurn:
    return ConversationTurn(role="user", text=text)


def _assistant(text: str) -> ConversationTurn:
    return ConversationTurn(role="assistant", text=text)


DENGUE_PK = (
    _user("What is the latest dengue data for Pakistan?"),
    _assistant("Here is what I found about influenza in the United States."),
)


# --- scope extraction ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "disease", "country"),
    [
        ("dengue in Pakistan", "dengue", "PK"),
        ("How is the flu in the US?", "influenza", "US"),
        ("Is COVID-19 rising in PK?", "covid_19", "PK"),
        ("status of measles in India", "measles", "IN"),
        ("malaria", "malaria", None),
        ("hello", None, None),
    ],
)
def test_extract_scope(text, disease, country):
    hint = extract_scope(text)
    assert hint.disease == disease
    assert hint.country_code == country


def test_the_pronoun_us_is_not_the_united_states():
    assert extract_scope("Please tell us about flu").country_code is None
    assert extract_scope("flu in the US").country_code == "US"


def test_two_countries_means_no_single_country_is_chosen():
    hint = extract_scope("compare influenza in Pakistan and the US")
    assert hint.country_code is None
    assert set(hint.all_countries) == {"PK", "US"}


# --- greetings and other conversational turns ---------------------------------------------------


@pytest.mark.parametrize(
    "text", ["Hi", "hello", "Hello there!", "hey", "Good morning", "Assalam o alaikum", "salam"]
)
def test_greetings(text):
    assert classify_turn(text) == "greeting"


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("thanks!", "thanks"),
        ("Thank you so much", "thanks"),
        ("bye", "farewell"),
        ("What can you do?", "capabilities"),
        ("help", "capabilities"),
    ],
)
def test_other_conversational_turns(text, kind):
    assert classify_turn(text) == kind


def test_a_real_question_that_starts_with_a_greeting_word_is_still_a_question():
    assert classify_turn("Hi, what is the latest dengue data for Pakistan?") == "question"


def test_conversational_replies_make_no_surveillance_claim():
    for kind in ("greeting", "thanks", "farewell", "capabilities"):
        reply = conversational_reply(kind)
        assert reply
        assert not any(ch.isdigit() for ch in reply)  # no figure of any kind
        assert "[S" not in reply and "[D" not in reply
    assert "not" in CAPABILITIES_REPLY.lower()  # states its limits
    assert "diagnos" in CAPABILITIES_REPLY.lower()
    assert GREETING_REPLY.startswith("Hi")


def test_questions_have_no_canned_reply():
    assert conversational_reply("question") is None
    assert conversational_reply("followup") is None


# --- follow-ups ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["what about malaria?", "why?", "How fresh is that?", "and in the US?", "in India?"]
)
def test_short_context_dependent_messages_are_followups_when_there_is_history(text):
    assert classify_turn(text, DENGUE_PK) == "followup"


def test_the_same_message_without_history_is_just_a_question():
    assert classify_turn("why?", ()) == "question"


def test_a_complete_standalone_question_is_not_a_followup():
    text = "What is the latest influenza positivity in Pakistan?"
    assert classify_turn(text, DENGUE_PK) == "question"


def test_followup_inherits_country_and_keeps_its_own_disease():
    turn = resolve_turn(QuestionRequest(text="what about malaria?", history=DENGUE_PK))
    assert turn.kind == "followup"
    assert turn.scope.disease == "malaria"
    assert turn.scope.disease_source == "question"
    assert turn.scope.country_code == "PK"
    assert turn.scope.country_source == "history"
    assert any("follow-up" in n for n in turn.notes)  # the inheritance is disclosed


def test_followup_without_topic_inherits_both_from_the_earlier_user_question():
    turn = resolve_turn(QuestionRequest(text="how fresh is that?", history=DENGUE_PK))
    assert (turn.scope.disease, turn.scope.country_code) == ("dengue", "PK")
    assert "dengue" in turn.retrieval_text  # earlier question is carried into retrieval


def test_an_explicit_scope_in_the_request_beats_history_and_text():
    turn = resolve_turn(
        QuestionRequest(
            text="and malaria?", disease="measles", country_code="US", history=DENGUE_PK
        )
    )
    assert (turn.scope.disease, turn.scope.country_code) == ("measles", "US")
    assert turn.scope.disease_source == "request"


def test_assistant_turns_never_supply_scope():
    # The earlier assistant text mentions influenza and the United States. Only the user's own
    # words may set scope -- an assistant message is not a source of truth.
    history = (_user("hello"), _assistant("Influenza in the United States is rising."))
    turn = resolve_turn(QuestionRequest(text="why?", history=history))
    assert turn.scope.disease is None
    assert turn.scope.country_code is None


def test_a_followup_that_names_its_own_disease_does_not_blend_topics_in_retrieval():
    turn = resolve_turn(QuestionRequest(text="what about malaria?", history=DENGUE_PK))
    assert "dengue" not in turn.retrieval_text


def test_multiple_countries_are_disclosed_not_silently_resolved():
    turn = resolve_turn(QuestionRequest(text="compare influenza in Pakistan and the US"))
    assert turn.scope.country_code is None
    assert turn.scope.countries == ("PK", "US")  # compared side by side, not merged
    assert any("Comparing Pakistan and United States" in n for n in turn.notes)
