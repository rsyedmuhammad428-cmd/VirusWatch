"""Suggested next questions, generated deterministically from what was actually found.

Each suggestion is a question this pipeline can answer from real evidence, and carries its
country/disease so the next request does not depend on re-parsing free text. Suggestions never
state a fact; they are only prompts for the user to ask.
"""

from __future__ import annotations

from app.ai.models import AnswerMode, EvidenceBundle, FollowUp, ResolvedScope, TurnKind
from app.ai.scope import country_name

MAX_FOLLOW_UPS = 4

# Diseases with at least one reviewed guidance document in app.rag.catalog.
_GUIDANCE_DISEASES = frozenset({"dengue", "malaria", "measles", "influenza", "covid_19"})

_STARTERS = (
    FollowUp(
        label="Latest influenza data, Pakistan",
        question="What is the latest influenza surveillance data for Pakistan?",
        country_code="PK",
        disease="influenza",
    ),
    FollowUp(
        label="What is spreading now?",
        question="What's spreading right now, and how can I protect myself?",
    ),
    FollowUp(label="What can you do?", question="What can you do?"),
)


def _pretty(disease: str) -> str:
    return disease.replace("_", " ")


def suggest_followups(
    *,
    kind: TurnKind,
    scope: ResolvedScope,
    bundle: EvidenceBundle,
    answer_mode: AnswerMode,
) -> tuple[FollowUp, ...]:
    if kind in ("greeting", "thanks", "farewell", "capabilities"):
        return _STARTERS

    disease, country = scope.disease, scope.country_code
    where = f" in {country_name(country)}" if country else ""
    out: list[FollowUp] = []

    if disease:
        d = _pretty(disease)
        has_numbers = bool(bundle.structured)
        if not has_numbers:
            out.append(
                FollowUp(
                    label=f"Latest {d} data",
                    question=f"What is the latest {d} surveillance data{where}?",
                    country_code=country,
                    disease=disease,
                )
            )
        else:
            out.append(
                FollowUp(
                    label=f"How has {d} changed?",
                    question=f"How has {d} changed over the recent reporting periods{where}?",
                    country_code=country,
                    disease=disease,
                )
            )
        if disease in _GUIDANCE_DISEASES:
            out.append(
                FollowUp(
                    label=f"Protect against {d}",
                    question=f"How can I protect myself from {d}?",
                    country_code=country,
                    disease=disease,
                )
            )
            out.append(
                FollowUp(
                    label=f"Official {d} guidance",
                    question=f"What does official guidance say about {d}?",
                    country_code=country,
                    disease=disease,
                )
            )
        if disease == "influenza" and country in ("PK", "US"):
            other = "US" if country == "PK" else "PK"
            out.append(
                FollowUp(
                    label="Compare Pakistan and US",
                    question=(
                        "How does influenza positivity compare between "
                        f"{country_name(country)} and {country_name(other)}?"
                    ),
                    disease="influenza",
                )
            )
    else:
        out.extend(_STARTERS[:2])

    if bundle.structured and answer_mode != "insufficient_evidence":
        out.append(
            FollowUp(
                label="How fresh is this data?",
                question="How fresh is this data, and what are its limitations?",
                country_code=country,
                disease=disease,
            )
        )

    seen: set[str] = set()
    unique: list[FollowUp] = []
    for item in out:
        if item.question not in seen:
            seen.add(item.question)
            unique.append(item)
    return tuple(unique[:MAX_FOLLOW_UPS])
