"""General-background answers: a helpful, chatbot-style reply when VirusWatch holds no matching
data or documents for a question ("what is dengue?", "how do I protect myself from measles?").

This is deliberately the *least trusted* answer type, so it is fenced in:

* it is labelled "general background" -- never presented as VirusWatch data or as a finding;
* the model is told to include **no numbers at all** (no case counts, percentages, dates, doses,
  durations) and the reply is rejected in code if any digit appears that the user did not write,
  so it cannot present an invented statistic;
* it makes no claim about the current situation anywhere;
* its only citations are fixed, curated links to official public-health pages (see REFERENCES),
  presented as "where to read more", not as proof of each sentence;
* if the model is unavailable or fails the check, nothing is shown (the caller falls back to the
  honest "not enough evidence" reply plus links and suggestions).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.ai.gemini import LLMError
from app.ai.models import Citation, ConversationTurn, ResolvedScope
from app.ai.ports import GenerationRequest, LLMProvider
from app.ai.scope import country_name

BACKGROUND_LABEL = "General background (AI-written, not VirusWatch data; contains no figures)"
BACKGROUND_NOTE = (
    "No matching VirusWatch data or reviewed documents were found, so this is general background "
    "knowledge, not a surveillance finding. Check the linked official sources."
)

_WHO = "https://www.who.int/news-room/fact-sheets/detail/"
# (display name, url). Fixed list: the model never supplies a URL.
REFERENCES: dict[str, tuple[str, str]] = {
    "influenza": ("WHO fact sheet: Influenza (seasonal)", _WHO + "influenza-(seasonal)"),
    "dengue": ("WHO fact sheet: Dengue and severe dengue", _WHO + "dengue-and-severe-dengue"),
    "malaria": ("WHO fact sheet: Malaria", _WHO + "malaria"),
    "measles": ("WHO fact sheet: Measles", _WHO + "measles"),
    "covid_19": (
        "WHO: Coronavirus disease (COVID-19)",
        "https://www.who.int/health-topics/coronavirus",
    ),
    "cholera": ("WHO fact sheet: Cholera", _WHO + "cholera"),
    "polio": ("WHO fact sheet: Poliomyelitis", _WHO + "poliomyelitis"),
    "tuberculosis": ("WHO fact sheet: Tuberculosis", _WHO + "tuberculosis"),
    "rabies": ("WHO fact sheet: Rabies", _WHO + "rabies"),
    "typhoid": ("WHO fact sheet: Typhoid", _WHO + "typhoid"),
}
GENERAL_REFERENCES: tuple[tuple[str, str], ...] = (
    ("WHO fact sheets (all diseases)", "https://www.who.int/news-room/fact-sheets"),
    ("WHO Disease Outbreak News", "https://www.who.int/emergencies/disease-outbreak-news"),
)

# Diseases the scope tables do not know but that have a reference page above.
_EXTRA_DISEASE_WORDS = {
    "cholera": r"cholera",
    "polio": r"polio(?:myelitis)?",
    "tuberculosis": r"tuberculosis|\btb\b",
    "rabies": r"rabies",
    "typhoid": r"typhoid",
}

_DIGIT = re.compile(r"\d")
# Disease names that contain digits are labels, not figures.
_LABELS = re.compile(r"COVID-?19|H\dN\d|SARS-CoV-2", re.IGNORECASE)

BACKGROUND_SYSTEM_PROMPT = """\
You are the VirusWatch assistant answering a public-health question from general background \
knowledge, because the platform holds no matching surveillance data or reviewed documents.

Rules (all mandatory):
1. Answer the user's actual question directly in the first sentence, in a friendly, clear, \
conversational tone, then give the useful details (for example what it is, how it spreads, common \
symptoms, prevention, when to seek care). Use short paragraphs or a short list.
2. Write NO numbers or digits of any kind: no case counts, percentages, dates, years, ages, doses, \
durations or incubation periods. Use words such as "several days" or "most people" only when you \
are sure they are accurate; otherwise leave the detail out.
3. Say nothing about the current situation anywhere (no "cases are rising", no outbreak claims, no \
statements about a particular country's data). You have no access to current data in this reply.
4. Do not give medicine names, doses or treatment instructions beyond "seek care from a qualified \
health professional"; do not diagnose. For emergencies or severe symptoms, tell the person to seek \
urgent medical care.
5. Do not invent sources, links or statistics. Do not include URLs; links are added separately.
6. If the question is not about infectious diseases or public health, say briefly that you \
focus on infectious-disease surveillance and suggest what you can help with.
7. End with one short sentence noting that official sources (listed below the answer) and a health \
professional should be consulted for personal decisions.
8. Earlier conversation turns are context only, not evidence.
"""


@dataclass(frozen=True)
class BackgroundAnswer:
    text: str
    model_identifier: str
    citations: tuple[Citation, ...]
    attempts: int


def reference_keys(question_text: str, scope: ResolvedScope) -> tuple[str, ...]:
    keys: list[str] = []
    if scope.disease and scope.disease in REFERENCES:
        keys.append(scope.disease)
    for key, pattern in _EXTRA_DISEASE_WORDS.items():
        if key not in keys and re.search(pattern, question_text, re.IGNORECASE):
            keys.append(key)
    return tuple(keys)


def reference_citations(question_text: str, scope: ResolvedScope) -> tuple[Citation, ...]:
    entries = [REFERENCES[k] for k in reference_keys(question_text, scope)]
    entries += list(GENERAL_REFERENCES)
    return tuple(
        Citation(
            marker=f"[R{i}]",
            kind="reference",
            label=label,
            source_url=url,
            retrieved_at=None,
            publisher="World Health Organization",
            authority_level="official_international",
            excerpt=None,
            cited_in_answer=None,
        )
        for i, (label, url) in enumerate(entries, start=1)
    )


def _user_prompt(question: str, history: tuple[ConversationTurn, ...], scope: ResolvedScope) -> str:
    lines: list[str] = []
    earlier = [t.text for t in history if t.role == "user"][-3:]
    if earlier:
        lines.append("Earlier questions from the user (context only):")
        lines += [f"- {t}" for t in earlier]
    if scope.disease or scope.country_code:
        parts = []
        if scope.disease:
            parts.append(scope.disease.replace("_", " "))
        if scope.country_code:
            parts.append(country_name(scope.country_code) or scope.country_code)
        lines.append("The question appears to be about: " + ", ".join(parts) + ".")
    lines.append(f"Question: {question}")
    return "\n".join(lines)


def is_acceptable(text: str, question_text: str) -> bool:
    """No digits the user did not write themselves, no URLs, not empty."""
    stripped = text.strip()
    if len(stripped) < 20:
        return False
    if not stripped.endswith((".", "!", "?", "\"", "”")):
        return False
    if "http://" in stripped or "https://" in stripped or "www." in stripped:
        return False
    allowed = set(_DIGIT.findall(question_text))
    return all(d in allowed for d in _DIGIT.findall(_LABELS.sub(" ", stripped)))


async def generate_background(
    *,
    question: str,
    history: tuple[ConversationTurn, ...],
    scope: ResolvedScope,
    llm: LLMProvider | None,
    max_attempts: int = 2,
) -> BackgroundAnswer | None:
    if llm is None:
        return None
    prompt = _user_prompt(question, history, scope)
    for attempt in range(1, max_attempts + 1):
        try:
            result = await llm.generate(
                GenerationRequest(
                    system_prompt=BACKGROUND_SYSTEM_PROMPT,
                    user_prompt=prompt
                    + (
                        "\n\nYour previous reply was incomplete or contained digits or a link. "
                        "Rewrite it fully, end with a complete sentence, and include no digits "
                        "or links."
                        if attempt > 1
                        else ""
                    ),
                    max_output_tokens=3072,  # includes thinking tokens
                    timeout_seconds=30.0,
                    temperature=0.0,
                )
            )
        except LLMError:
            return None
        if is_acceptable(result.text, question):
            return BackgroundAnswer(
                text=result.text.strip(),
                model_identifier=result.model_identifier,
                citations=reference_citations(question, scope),
                attempts=attempt,
            )
    return None
