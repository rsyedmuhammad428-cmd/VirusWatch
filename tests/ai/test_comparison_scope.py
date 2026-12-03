"""Multi-country comparisons and the extended disease vocabulary (app.ai.conversation/scope)."""

from __future__ import annotations

from app.ai.conversation import resolve_turn
from app.ai.models import ConversationTurn, QuestionRequest
from app.ai.scope import extract_scope
from app.ai.workflow import gather_structured_evidence


def _history(*user_turns: str) -> tuple[ConversationTurn, ...]:
    out: list[ConversationTurn] = []
    for text in user_turns:
        out += [ConversationTurn(role="user", text=text), ConversationTurn(role="assistant", text="...")]
    return tuple(out)


def test_compare_follow_up_keeps_the_earlier_country():
    turn = resolve_turn(
        QuestionRequest(
            text="And how does that compare with the United States?",
            history=_history("What is the latest influenza situation in Pakistan?"),
        )
    )
    assert turn.request.countries == ("PK", "US")
    assert turn.request.country_code is None
    assert turn.request.disease == "influenza"
    assert any("comparison of Pakistan and United States" in n for n in turn.notes)


def test_a_plain_country_switch_is_not_a_comparison():
    turn = resolve_turn(
        QuestionRequest(text="What about the US?", history=_history("Influenza in Pakistan?"))
    )
    assert turn.request.countries == ()
    assert turn.request.country_code == "US"


def test_a_question_naming_two_countries_compares_them():
    turn = resolve_turn(QuestionRequest(text="Compare influenza in Pakistan and the USA"))
    assert turn.request.countries == ("PK", "US")


def test_more_diseases_are_recognised_without_false_positives():
    assert extract_scope("How many polio cases in Pakistan?").disease == "polio"
    assert extract_scope("whooping cough this year").disease == "pertussis"
    assert extract_scope("Is TB rising?").disease == "tb"
    assert extract_scope("hearing aids for my father").disease is None  # lowercase 'aids'


class _PerCountrySource:
    def __init__(self) -> None:
        self.calls: list[str | None] = []

    async def fetch_observations(self, *, country_code, disease, limit):
        self.calls.append(country_code)
        return []

    async def fetch_top_signals(self, *, country_code, limit):
        return []


async def test_comparison_fetches_each_country_separately():
    source = _PerCountrySource()
    await gather_structured_evidence(
        QuestionRequest(text="compare", disease="influenza", countries=("PK", "US")), source
    )
    assert source.calls == ["PK", "US"]
