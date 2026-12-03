"""Facts rendered by code from evidence -- the "observed" and "statistical" layers of an answer.

The assistant separates three kinds of statement (research transparency requirement):

  observed      a reported value exactly as stored, with period, status and source
  statistical   a screening flag computed by the deterministic analysis engine
  interpretation text written by the language model, labelled as such and verified separately

Observed and statistical items are produced here, from the evidence bundle, with no model
involved. A model cannot misstate a number that it never writes.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.ai.models import EvidenceBundle, EvidenceFact, StructuredObservation, StructuredSignal
from app.surveillance.service import STALE_AFTER_DAYS

SCREENING_DISCLAIMER = (
    "A statistical screening flag is not a confirmed outbreak; it only means the latest value "
    "is unusual compared with the series' own history."
)


def data_age_days(period_end: date, today: date) -> int:
    return (today - period_end).days


def is_stale(period_end: date, today: date) -> bool:
    return data_age_days(period_end, today) > STALE_AFTER_DAYS


def format_value(value: float | None, unit: str | None) -> str:
    """Render a stored value without inventing precision (12.0 -> "12", 12.5 -> "12.5")."""
    if value is None:
        return "no value reported (missing, not zero)"
    # Decimal(str(x)) keeps the shortest exact representation: never rounds 0.00003 to 0 and
    # never switches to scientific notation.
    text = format(Decimal(str(value)).normalize(), "f")
    return f"{text} {unit}".strip() if unit else text


def _label(name: str) -> str:
    return name.replace("_", " ")


def observation_text(obs: StructuredObservation) -> str:
    # Imported here: app.ai.indicators imports this module's models only, but keep facts.py
    # importable on its own for the prompt module.
    from app.ai.indicators import series_label

    source = obs.source_name or obs.source_slug
    tested = ""
    if obs.value is not None and obs.numerator is not None and obs.denominator is not None:
        tested = (
            f" ({format_value(obs.numerator, None)} positive of "
            f"{format_value(obs.denominator, None)} tested)"
        )
    return (
        f"{obs.geography_name} ({obs.geographic_resolution}), {series_label(obs)}: "
        f"{format_value(obs.value, obs.unit)}{tested} for the week {obs.period_start} to "
        f"{obs.period_end}. Status: {obs.data_status}. Source: {source}."
    )


def observation_caveats(obs: StructuredObservation, today: date) -> tuple[str, ...]:
    caveats: list[str] = []
    age = data_age_days(obs.period_end, today)
    if age > STALE_AFTER_DAYS:
        caveats.append(
            f"This period ended {age} days ago (older than the {STALE_AFTER_DAYS}-day freshness "
            "limit); it may not reflect current activity."
        )
    if obs.data_status != "reported":
        caveats.append(f"Data status is '{obs.data_status}', not a final reported count.")
    if obs.quality_flags:
        caveats.append("Quality flags: " + ", ".join(obs.quality_flags) + ".")
    if obs.value is None:
        caveats.append("The source did not report a number for this period.")
    if obs.geographic_resolution == "country":
        caveats.append("National-level data; it does not describe any province or city.")
    if obs.terms_verified is False:
        caveats.append("The source's reuse terms have not been verified.")
    return tuple(caveats)


def signal_text(sig: StructuredSignal) -> str:
    return (
        f"{sig.geography_name}: {_label(sig.disease)} / {_label(sig.indicator)} is flagged "
        f"'{_label(sig.signal)}' for {sig.period_start} to {sig.period_end}. "
        f"{SCREENING_DISCLAIMER}"
    )


def render_facts(bundle: EvidenceBundle, today: date) -> tuple[EvidenceFact, ...]:
    facts: list[EvidenceFact] = []
    for i, obs in enumerate(bundle.structured, start=1):
        facts.append(
            EvidenceFact(
                kind="observed",
                marker=f"[S{i}]",
                text=observation_text(obs),
                caveats=observation_caveats(obs, today),
            )
        )
    for trend in bundle.trends:
        facts.append(
            EvidenceFact(
                kind="trend",
                marker=trend.latest_marker,
                text=trend.text,
                caveats=(
                    "Computed by VirusWatch from the reported values above; it compares one "
                    "series with itself only.",
                ),
            )
        )
    for i, sig in enumerate(bundle.signals, start=1):
        facts.append(
            EvidenceFact(
                kind="statistical",
                marker=f"[T{i}]",
                text=signal_text(sig),
            )
        )
    return tuple(facts)
