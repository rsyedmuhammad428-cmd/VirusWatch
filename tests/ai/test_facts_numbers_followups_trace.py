"""Facts rendered by code, numeric verification of model text, follow-ups and the trace."""

from __future__ import annotations

import datetime
import json
from uuid import uuid4

import pytest

from app.ai.citation import allowed_numbers, check_citations
from app.ai.facts import (
    format_value,
    is_stale,
    observation_caveats,
    observation_text,
    render_facts,
)
from app.ai.followups import MAX_FOLLOW_UPS, suggest_followups
from app.ai.models import (
    DocumentEvidence,
    EvidenceBundle,
    ResolvedScope,
    StructuredObservation,
    StructuredSignal,
)
from app.ai.trace import build_trace, evidence_digest, prompt_version

TODAY = datetime.date(2026, 10, 14)
NOW = datetime.datetime(2026, 10, 14, 9, 0, tzinfo=datetime.UTC)


def obs(**o) -> StructuredObservation:
    base = dict(
        geography_id="g1",
        geography_name="Pakistan",
        geographic_resolution="country",
        country_code="PK",
        disease="influenza",
        indicator="influenza_positivity",
        surveillance_stream="sentinel",
        period_start=datetime.date(2026, 10, 5),
        period_end=datetime.date(2026, 10, 11),
        value=12.5,
        unit="percent",
        data_status="reported",
        quality_flags=(),
        source_slug="who_flunet",
        retrieved_at=None,
        source_name="WHO FluNet",
    )
    base.update(o)
    return StructuredObservation(**base)


def doc(**o) -> DocumentEvidence:
    base = dict(
        chunk_id=uuid4(),
        document_id=uuid4(),
        content="Two doses of MMR are 97% effective. Give the first dose at 12 months.",
        similarity=0.8123456789,
        title="Measles vaccine recommendations",
        publisher="CDC",
        source_url="https://www.cdc.gov/measles/",
        document_type="guidance",
        authority_level="official",
        country_code=None,
        disease="measles",
        published_at=None,
        retrieved_at=None,
        language="en",
        review_status="approved",
    )
    base.update(o)
    return DocumentEvidence(**base)


def signal(**o) -> StructuredSignal:
    base = dict(
        geography_id="g1",
        geography_name="Pakistan",
        country_code="PK",
        disease="dengue",
        indicator="suspected_cases",
        signal="elevated",
        period_start=datetime.date(2026, 10, 5),
        period_end=datetime.date(2026, 10, 11),
        source_slug="surveillance_alerts_engine",
    )
    base.update(o)
    return StructuredSignal(**base)


# --- observed / statistical facts are rendered by code, exactly ---------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (12.5, "12.5 %"),
        (12.0, "12 %"),
        (0.00003, "0.00003 %"),
        (0.0, "0 %"),
        (1234567.5, "1234567.5 %"),
    ],
)
def test_format_value_never_rounds_or_uses_scientific_notation(value, expected):
    assert format_value(value, "%") == expected


def test_missing_value_is_stated_as_missing_never_as_zero():
    text = format_value(None, "%")
    assert "missing" in text and "not zero" in text
    assert format_value(0.0, "%") == "0 %"  # a reported zero is different from missing


def test_observed_fact_contains_the_exact_stored_value_period_and_source():
    text = observation_text(obs())
    assert "12.5 percent" in text
    assert "2026-10-05 to 2026-10-11" in text
    assert "WHO FluNet" in text
    assert "country" in text  # geographic level is always stated


def test_facts_are_labelled_by_kind_and_carry_their_markers():
    bundle = EvidenceBundle(structured=(obs(),), signals=(signal(),))
    facts = render_facts(bundle, TODAY)
    assert [(f.kind, f.marker) for f in facts] == [("observed", "[S1]"), ("statistical", "[T1]")]
    assert "not a confirmed outbreak" in facts[1].text


def test_stale_data_gets_an_explicit_caveat_but_fresh_data_does_not():
    assert is_stale(datetime.date(2026, 8, 1), TODAY)
    old = observation_caveats(obs(period_end=datetime.date(2026, 8, 1)), TODAY)
    assert any("ago" in c for c in old)
    fresh = observation_caveats(obs(), TODAY)
    assert not any("ago" in c for c in fresh)


def test_provisional_missing_flagged_and_unverified_terms_are_all_disclosed():
    caveats = observation_caveats(
        obs(
            data_status="provisional",
            value=None,
            quality_flags=("late_report",),
            terms_verified=False,
        ),
        TODAY,
    )
    joined = " ".join(caveats)
    assert "provisional" in joined
    assert "did not report" in joined
    assert "late_report" in joined
    assert "terms" in joined
    assert "National-level" in joined


# --- numeric verification: the model cannot introduce a number ----------------------------------


def test_a_number_copied_from_evidence_passes():
    b = EvidenceBundle(structured=(obs(),))
    assert check_citations("Positivity was 12.5% for 5 to 11 October 2026 [S1].", b).all_supported


@pytest.mark.parametrize("wrong", ["13", "12.6", "125", "12.50001"])
def test_a_rounded_or_altered_number_is_rejected(wrong):
    b = EvidenceBundle(structured=(obs(),))
    result = check_citations(f"Positivity was {wrong}% [S1].", b)
    assert not result.all_supported
    assert wrong in result.unsupported_numbers


def test_a_computed_difference_or_percentage_change_is_rejected():
    b = EvidenceBundle(
        structured=(obs(value=12.5), obs(value=10.0, period_end=datetime.date(2026, 10, 4)))
    )
    result = check_citations("Positivity rose by 2.5 points, a 25% increase [S1][S2].", b)
    assert not result.all_supported
    assert "25" in result.unsupported_numbers  # 2.5 is not in the evidence either


def test_numbers_from_the_users_own_question_are_allowed_to_be_echoed():
    b = EvidenceBundle(structured=(obs(),))
    result = check_citations(
        "Over the last 4 weeks, positivity was 12.5% [S1].", b, question_text="last 4 weeks"
    )
    assert result.all_supported


def test_numbers_inside_retrieved_documents_are_allowed():
    b = EvidenceBundle(documents=(doc(),))
    assert check_citations("Two MMR doses are 97% effective [D1].", b).all_supported
    assert not check_citations("Two MMR doses are 99% effective [D1].", b).all_supported


def test_disease_names_containing_digits_are_not_treated_as_claims():
    b = EvidenceBundle(structured=(obs(),))
    assert check_citations("There is no COVID-19 or H1N1 figure here [S1].", b).all_supported


def test_thousands_separators_are_understood():
    b = EvidenceBundle(structured=(obs(value=1234567.0, unit="cases"),))
    assert check_citations("There were 1,234,567 cases [S1].", b).all_supported


def test_a_numeric_sentence_without_its_own_marker_is_flagged():
    b = EvidenceBundle(structured=(obs(),))
    result = check_citations("Activity is reported [S1]. Positivity was 12.5%.", b)
    assert not result.all_supported
    assert result.uncited_sentences


def test_allowed_numbers_include_date_parts_but_not_arbitrary_values():
    allowed = allowed_numbers(EvidenceBundle(structured=(obs(),)))
    assert {"2026", "10", "5", "11", "12.5"} <= allowed
    assert "13" not in allowed


# --- follow-up suggestions ----------------------------------------------------------------------


def test_starters_after_a_greeting():
    out = suggest_followups(
        kind="greeting",
        scope=ResolvedScope(None, None),
        bundle=EvidenceBundle(),
        answer_mode="conversational",
    )
    assert 1 <= len(out) <= MAX_FOLLOW_UPS
    assert any("What can you do" in f.question for f in out)


def test_followups_for_a_scoped_answer_carry_their_scope_and_are_bounded_and_unique():
    scope = ResolvedScope("PK", "dengue", "question", "question")
    out = suggest_followups(
        kind="question",
        scope=scope,
        bundle=EvidenceBundle(structured=(obs(disease="dengue"),)),
        answer_mode="verified_generation",
    )
    assert len(out) <= MAX_FOLLOW_UPS
    assert len({f.question for f in out}) == len(out)
    assert all(f.disease == "dengue" for f in out if "dengue" in f.question)
    assert any("protect" in f.question for f in out)


def test_cross_country_comparison_is_only_suggested_for_influenza():
    pk_flu = ResolvedScope("PK", "influenza", "question", "question")
    pk_dengue = ResolvedScope("PK", "dengue", "question", "question")
    bundle = EvidenceBundle(structured=(obs(),))
    flu = suggest_followups(kind="question", scope=pk_flu, bundle=bundle, answer_mode="data_only")
    dengue = suggest_followups(
        kind="question", scope=pk_dengue, bundle=bundle, answer_mode="data_only"
    )
    assert any("compare" in f.question.lower() for f in flu)
    assert not any("compare" in f.question.lower() for f in dengue)


# --- trace: reproducibility without leaking the question ----------------------------------------


def _trace(bundle, text="Q"):
    return build_trace(
        question_text=text,
        bundle=bundle,
        answer_mode="data_only",
        generated_at=NOW,
        model_identifier=None,
        temperature=None,
        generation_attempts=0,
    )


def test_trace_is_identical_for_identical_inputs():
    a = _trace(EvidenceBundle(structured=(obs(),)))
    b = _trace(EvidenceBundle(structured=(obs(),)))
    assert a == b


def test_evidence_digest_changes_when_a_single_value_changes():
    assert evidence_digest(EvidenceBundle(structured=(obs(value=12.5),))) != evidence_digest(
        EvidenceBundle(structured=(obs(value=12.6),))
    )


def test_trace_contains_hashes_and_counts_but_never_the_question_or_evidence_text():
    t = _trace(
        EvidenceBundle(structured=(obs(),), documents=(doc(),)), text="my private question 12345"
    )
    blob = json.dumps(t.__dict__, default=str)
    assert "private" not in blob
    assert "Measles" not in blob
    assert len(t.question_sha256) == 64 and len(t.evidence_sha256) == 64
    assert t.evidence_counts == {"structured": 1, "documents": 1, "signals": 0}


def test_prompt_version_is_stable_and_short():
    assert prompt_version() == prompt_version()
    assert len(prompt_version()) == 12
