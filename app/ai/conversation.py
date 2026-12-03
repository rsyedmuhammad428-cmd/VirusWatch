"""Understanding what kind of message this is, and what a follow-up refers to.

All deterministic (regular expressions and the scope tables in app.ai.scope): no model call, so
conversation handling is cheap, testable and cannot be talked into inventing a scope. The model
only ever sees the *resolved* question.

* Greetings, thanks, goodbyes and "what can you do?" are answered here, with no retrieval and no
  surveillance claim, so an empty database never makes the assistant ignore a hello.
* A follow-up ("what about malaria?", "why?", "how fresh is that?") inherits the disease/country
  of the most recent earlier *user* turn that named one. Earlier assistant text is never used as
  a source of scope or facts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.ai.models import ConversationTurn, QuestionRequest, ResolvedScope, TurnKind
from app.ai.scope import ScopeHint, country_name, extract_scope

_END = r"[\s.!?,;:)\-]*$"

_GREETING = re.compile(
    r"^\s*(?:hi|hii+|hello|hey|heya|hiya|yo|good\s+(?:morning|afternoon|evening)|"
    r"how\s+are\s+you|how's\s+it\s+going|what's\s+up|salam|assalam(?:u|\s+o|o)?\s*(?:alaikum|alaykum)|"
    r"as-?salam(?:u)?\s*(?:alaikum|alaykum)|namaste|greetings)"
    r"(?:\s+(?:there|everyone|team|assistant|virus\s*watch))?" + _END,
    re.IGNORECASE,
)
_THANKS = re.compile(
    r"^\s*(?:thanks|thank\s+you|thank\s+u|thx|ty|shukriya|jazak\s*allah(?:\s+khair)?|cheers|"
    r"great,?\s+thanks|ok(?:ay)?,?\s+thanks|perfect,?\s+thanks)(?:\s+(?:a\s+lot|so\s+much|very\s+much))?"
    + _END,
    re.IGNORECASE,
)
_FAREWELL = re.compile(
    r"^\s*(?:bye|goodbye|good\s*bye|see\s+you|see\s+ya|take\s+care|allah\s+hafiz|khuda\s+hafiz|"
    r"that's\s+all|that\s+is\s+all|i'm\s+done)" + _END,
    re.IGNORECASE,
)
_CAPABILITIES = re.compile(
    r"^\s*(?:help|what\s+can\s+you\s+do|what\s+do\s+you\s+do|who\s+are\s+you|what\s+are\s+you|"
    r"how\s+(?:do\s+you\s+work|does\s+this\s+work|can\s+you\s+help)|what\s+can\s+i\s+ask(?:\s+you)?|"
    r"what\s+(?:data|sources)\s+do\s+you\s+(?:have|use)|how\s+do\s+i\s+use\s+(?:this|you))" + _END,
    re.IGNORECASE,
)

# Openers that only make sense relative to an earlier turn.
_FOLLOWUP_OPENER = re.compile(
    r"^\s*(?:and|also|but|so|then|ok(?:ay)?|what\s+about|how\s+about|what\s+else|tell\s+me\s+more|"
    r"more|why|how\s+come|explain(?:\s+(?:that|this|it|more))?|elaborate|go\s+on|"
    r"can\s+you\s+(?:explain|elaborate|clarify)|what\s+does\s+(?:that|this|it)\s+mean|"
    r"is\s+(?:it|that|this|there)|does\s+(?:it|that|this)|are\s+(?:they|those|these)|"
    r"how\s+(?:fresh|recent|old|reliable|certain|confident|sure)|where\s+(?:is|does|did)\s+"
    r"(?:it|that|this)|which\s+(?:source|one)|any\s+(?:source|citation|link)s?|"
    r"how\s+about\s+in|in\s+the|compared?\s+(?:to|with)|versus|vs\.?)\b",
    re.IGNORECASE,
)
_ANAPHORA = re.compile(
    r"\b(?:it|that|this|those|these|they|them|there|same|again)\b", re.IGNORECASE
)

_COMPARE = re.compile(
    r"\b(?:compare[sd]?|comparison|versus|vs\.?|difference|differ|against|relative\s+to|"
    r"same\s+as|than)\b",
    re.IGNORECASE,
)
_SHORT_FOLLOWUP_WORDS = 8

MAX_RETRIEVAL_TEXT = 600


def classify_turn(text: str, history: tuple[ConversationTurn, ...] = ()) -> TurnKind:
    stripped = text.strip()
    if _GREETING.match(stripped):
        return "greeting"
    if _THANKS.match(stripped):
        return "thanks"
    if _FAREWELL.match(stripped):
        return "farewell"
    if _CAPABILITIES.match(stripped):
        return "capabilities"
    if history and _looks_like_followup(stripped):
        return "followup"
    return "question"


def _looks_like_followup(text: str) -> bool:
    if _FOLLOWUP_OPENER.match(text):
        return True
    words = text.split()
    hint = extract_scope(text)
    names_a_topic = bool(hint.all_diseases or hint.all_countries)
    names_both = bool(hint.all_diseases and hint.all_countries)
    if names_both:
        return False  # already a complete, standalone question about a disease in a place
    if len(words) <= _SHORT_FOLLOWUP_WORDS and (_ANAPHORA.search(text) or names_a_topic):
        # Short and either points back ("is that rising?") or just names a new topic
        # ("malaria?", "in India?"): both only make sense in context.
        return True
    return False


@dataclass(frozen=True)
class ResolvedTurn:
    kind: TurnKind
    request: QuestionRequest  # same text/history, but with the resolved country/disease filled in
    scope: ResolvedScope
    retrieval_text: str  # what document retrieval should embed
    # What intent classification should read. For a follow-up this includes the question it
    # follows, so "what about malaria?" after a data question is still a data question, without
    # blending the two topics into the retrieval query.
    intent_text: str
    notes: tuple[str, ...] = ()  # transparency notes about how scope was resolved


def _history_scope(history: tuple[ConversationTurn, ...]) -> tuple[ScopeHint, ScopeHint]:
    """Most recent unique disease and most recent unique country named by earlier *user* turns."""
    disease_hint = ScopeHint()
    country_hint = ScopeHint()
    for turn in reversed(history):
        if turn.role != "user":
            continue
        hint = extract_scope(turn.text)
        if disease_hint.disease is None and hint.disease is not None:
            disease_hint = hint
        if country_hint.country_code is None and hint.country_code is not None:
            country_hint = hint
        if disease_hint.disease and country_hint.country_code:
            break
    return disease_hint, country_hint


def _previous_user_question(history: tuple[ConversationTurn, ...]) -> str | None:
    for turn in reversed(history):
        if turn.role == "user" and classify_turn(turn.text) == "question":
            return turn.text
    return None


def resolve_turn(request: QuestionRequest) -> ResolvedTurn:
    kind = classify_turn(request.text, request.history)
    hint = extract_scope(request.text)
    notes: list[str] = []

    country, country_src = request.country_code, "request" if request.country_code else None
    disease, disease_src = request.disease, "request" if request.disease else None

    if country is None and hint.country_code is not None:
        country, country_src = hint.country_code, "question"
    if disease is None and hint.disease is not None:
        disease, disease_src = hint.disease, "question"

    countries: tuple[str, ...] = ()
    if len(hint.all_countries) > 1 and request.country_code is None:
        countries = hint.all_countries
        names = " and ".join(country_name(c) or c for c in countries)
        notes.append(
            f"Comparing {names}: each country's own data is shown separately; surveillance "
            "systems differ, so the figures are not ranked."
        )
    if len(hint.all_diseases) > 1 and request.disease is None:
        notes.append("The question names several diseases; no single disease filter was applied.")

    if kind == "followup":
        hist_disease, hist_country = _history_scope(request.history)
        if disease is None and hist_disease.disease is not None:
            disease, disease_src = hist_disease.disease, "history"
            notes.append(f"Interpreted as a follow-up about {disease.replace('_', ' ')}.")
        if country is None and hist_country.country_code is not None and not countries:
            country, country_src = hist_country.country_code, "history"
            notes.append(f"Interpreted as a follow-up about {country_name(country) or country}.")
        elif (
            request.country_code is None
            and hint.country_code is not None
            and hist_country.country_code not in (None, hint.country_code)
            and _COMPARE.search(request.text)
        ):
            # "And how does that compare with the US?" after a question about Pakistan: a
            # comparison of both, not a switch to the US alone.
            countries = (hist_country.country_code, hint.country_code)
            country, country_src = None, "history"
            names = " and ".join(country_name(c) or c for c in countries)
            notes.append(
                f"Interpreted as a comparison of {names}: each country's own data is shown "
                "separately; surveillance systems differ, so the figures are not ranked."
            )

    retrieval_text = request.text
    if kind == "followup" and not hint.all_diseases:
        # Only borrow the earlier question when this one names no disease of its own; otherwise
        # the two topics would be blended into a single, muddled retrieval query.
        previous = _previous_user_question(request.history)
        if previous:
            retrieval_text = f"{previous} {request.text}"[:MAX_RETRIEVAL_TEXT]

    intent_text = request.text
    if kind == "followup":
        previous_for_intent = _previous_user_question(request.history)
        if previous_for_intent:
            intent_text = f"{previous_for_intent} {request.text}"[:MAX_RETRIEVAL_TEXT]

    effective = QuestionRequest(
        text=request.text,
        country_code=country,
        disease=disease,
        user_id=request.user_id,
        history=request.history,
        countries=countries,
    )
    return ResolvedTurn(
        kind=kind,
        request=effective,
        scope=ResolvedScope(
            country_code=country,
            disease=disease,
            country_source=country_src,
            disease_source=disease_src,
            countries=countries,
        ),
        retrieval_text=retrieval_text,
        intent_text=intent_text,
        notes=tuple(notes),
    )


# --- conversational replies (no retrieval, no surveillance claim) ------------------------------

GREETING_REPLY = (
    "Hi! I can help with infectious-disease surveillance. Ask about a disease, country, and time "
    "period, and I’ll share what the available evidence supports."
)
THANKS_REPLY = "You’re welcome. Ask another question whenever you like."
FAREWELL_REPLY = "Goodbye. The surveillance data and sources stay available on the other pages."
CAPABILITIES_REPLY = (
    "I answer questions about infectious-disease surveillance using three kinds of evidence, and "
    "I label which is which: reported surveillance data stored in VirusWatch, shown exactly as "
    "recorded; statistical screening flags computed by the analysis engine, which are not "
    "confirmed outbreaks; and reviewed public-health guidance documents, which I can quote and "
    "link. Any explanation I add is marked as an AI interpretation and is checked against the "
    "evidence before it is shown. I can’t diagnose illness, and I can only report what has "
    "been loaded: the Data Sources page lists what is currently available."
)

_REPLIES = {
    "greeting": GREETING_REPLY,
    "thanks": THANKS_REPLY,
    "farewell": FAREWELL_REPLY,
    "capabilities": CAPABILITIES_REPLY,
}


def conversational_reply(kind: TurnKind) -> str | None:
    return _REPLIES.get(kind)
