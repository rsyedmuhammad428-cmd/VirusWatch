"""Step G: validate that every claim marker in a draft answer is backed by the evidence bundle.

Pure string analysis -- no LLM call, no I/O. This is what stands between "the model said it"
and "we will show it to a user as a sourced claim" (Prompt.txt §12 step G, §11 rule 2).
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.ai.indicators import display_number
from app.ai.models import CitationCheckResult, EvidenceBundle

_MARKER = re.compile(r"\[(S|D|T)(\d+)\]")


# Models often group markers: "[S7, S8]", "[S7,S8]", "[S7; S8 ]". Same meaning as "[S7][S8]".
_GROUPED = re.compile(r"\[\s*((?:[SDT]\d+)(?:\s*[,;]\s*(?:[SDT]\d+))+)\s*\]")


def normalise_markers(answer_text: str) -> str:
    """Rewrites grouped markers as separate ones, so "[S7, S8]" is checked (and shown) as
    "[S7][S8]". Nothing else in the text changes."""
    return _GROUPED.sub(
        lambda m: "".join(f"[{part.strip()}]" for part in re.split(r"[,;]", m.group(1))),
        answer_text,
    )


def extract_markers(answer_text: str) -> set[str]:
    return {f"[{kind}{n}]" for kind, n in _MARKER.findall(answer_text)}


def available_markers(bundle: EvidenceBundle) -> set[str]:
    return (
        {f"[S{i}]" for i in range(1, len(bundle.structured) + 1)}
        | {f"[D{i}]" for i in range(1, len(bundle.documents) + 1)}
        | {f"[T{i}]" for i in range(1, len(bundle.signals) + 1)}
    )


def check_citations(
    answer_text: str, bundle: EvidenceBundle, *, question_text: str = ""
) -> CitationCheckResult:
    """Four independent checks, all deterministic (no model):

    * unknown markers: the model cited a marker that was never in the evidence it was given
      (a fabricated or out-of-range reference -- spec rule 9: "Do not create fake citations");
    * unsupported: no markers at all while stating a number (spec rule 2);
    * unsupported numbers: a number in the answer that appears nowhere in the evidence or in the
      user's own question -- the model rounded, mis-copied or invented it;
    * uncited sentences: a sentence that states a number but carries no marker.
    """
    cited = extract_markers(answer_text)
    available = available_markers(bundle)
    unknown = tuple(sorted(cited - available))

    unsupported: list[str] = []
    if not cited and _looks_factual(answer_text):
        unsupported.append("(no citation markers present)")

    bad_numbers = tuple(sorted(_numbers(answer_text) - allowed_numbers(bundle, question_text)))
    uncited = tuple(_uncited_numeric_sentences(answer_text)) if cited else ()

    return CitationCheckResult(
        all_supported=not (unknown or unsupported or bad_numbers or uncited),
        unsupported_markers=tuple(unsupported),
        unknown_markers=unknown,
        unsupported_numbers=bad_numbers,
        uncited_sentences=uncited,
    )


# --- numeric verification ----------------------------------------------------------------------

_THOUSANDS = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w])")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])")
# Names that embed digits (COVID-19, H1N1, PM2.5, SARS-CoV-2) are labels, not claims.
_LABEL_WITH_DIGITS = re.compile(r"\b[A-Za-z]+(?:-[A-Za-z]+)*-?\d+(?:\.\d+)?[A-Za-z0-9]*\b")
_LIST_NUMBERING = re.compile(r"(?m)^\s*\d+[.)]\s+")


def _canon(token: str) -> str | None:
    try:
        return format(Decimal(token.replace(",", "")).normalize(), "f")
    except InvalidOperation:
        return None


def _numbers(text: str) -> set[str]:
    """Canonical numeric tokens in `text`, ignoring citation markers, list numbering and labels
    such as COVID-19."""
    cleaned = _MARKER.sub(" ", text)
    cleaned = _LIST_NUMBERING.sub("", cleaned)
    cleaned = _LABEL_WITH_DIGITS.sub(" ", cleaned)
    cleaned = _THOUSANDS.sub(lambda m: m.group(0).replace(",", ""), cleaned)
    out = {c for tok in _NUMBER.findall(cleaned) if (c := _canon(tok)) is not None}
    return out


def _numeric_parts(text: str) -> set[str]:
    """Every number inside a piece of evidence text, including the year/month/day parts of dates."""
    parts = {c for tok in re.findall(r"\d+(?:\.\d+)?", text) if (c := _canon(tok)) is not None}
    return parts


def allowed_numbers(bundle: EvidenceBundle, question_text: str = "") -> set[str]:
    allowed: set[str] = set(_numeric_parts(question_text))
    for obs in bundle.structured:
        if obs.value is not None and (c := _canon(str(obs.value))) is not None:
            allowed.add(c)
            # The prompt shows percentages to one decimal place (app.ai.indicators).
            if (r := _canon(display_number(obs.value, obs.unit))) is not None:
                allowed.add(r)
        allowed |= _numeric_parts(f"{obs.period_start} {obs.period_end}")
        for extra in (obs.numerator, obs.denominator):
            if extra is not None and (c := _canon(str(extra))) is not None:
                allowed.add(c)
    for trend in bundle.trends:
        # Computed by code from the same rows (app.ai.indicators); quoting them is copying.
        allowed |= {c for n in trend.numbers() if (c := _canon(n)) is not None}
    for sig in bundle.signals:
        allowed |= _numeric_parts(f"{sig.period_start} {sig.period_end}")
    for doc in bundle.documents:
        allowed |= _numeric_parts(doc.content)
        if doc.published_at:
            allowed |= _numeric_parts(doc.published_at.date().isoformat())
    return allowed


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def _uncited_numeric_sentences(answer_text: str) -> list[str]:
    out: list[str] = []
    for sentence in _SENTENCE_SPLIT.split(_LIST_NUMBERING.sub("", answer_text)):
        sentence = sentence.strip()
        if not sentence or _MARKER.search(sentence):
            continue
        if _numbers(sentence):
            out.append(sentence[:160])
    return out


_NUMERIC_CLAIM = re.compile(r"\d")


def _looks_factual(answer_text: str) -> bool:
    lowered = answer_text.lower()
    if "insufficient evidence" in lowered or "do not have" in lowered or "no evidence" in lowered:
        return False
    return bool(_NUMERIC_CLAIM.search(answer_text))
