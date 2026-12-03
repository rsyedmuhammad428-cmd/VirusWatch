"""Series labels, evidence selection and code-computed trends (app/ai/indicators.py)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.ai.citation import allowed_numbers, check_citations
from app.ai.indicators import (
    parse_series_request,
    select_evidence,
    series_label,
    summarise_trends,
)
from app.ai.models import EvidenceBundle, StructuredObservation
from app.ai.prompts import render_user_prompt

MONDAY = date(2026, 9, 7)


def row(
    week: int,
    value: float | None,
    *,
    indicator: str = "influenza_positivity",
    pathogen: str | None = None,
    stream: str | None = "sentinel",
    unit: str = "percent",
    geo: str = "pk",
    country: str = "PK",
    name: str = "Pakistan",
) -> StructuredObservation:
    start = MONDAY + timedelta(weeks=week)
    return StructuredObservation(
        geography_id=geo,
        geography_name=name,
        geographic_resolution="country",
        country_code=country,
        disease="influenza",
        indicator=indicator,
        surveillance_stream=stream,
        period_start=start,
        period_end=start + timedelta(days=6),
        value=value,
        unit=unit,
        data_status="reported" if value is not None else "missing",
        quality_flags=(),
        source_slug="who_flunet",
        retrieved_at=datetime(2026, 11, 13, tzinfo=UTC),
        source_name="WHO FluNet",
        pathogen=pathogen,
    )


def flunet_weeks(n: int, *, geo: str = "pk", country: str = "PK", name: str = "Pakistan"):
    """n weeks of the FluNet shape: per week, both streams x positivity/total/specimens plus
    three subtype counts -- newest first, as the database returns them."""
    rows = []
    for w in range(n):
        for stream in ("sentinel", "nonsentinel"):
            kw = {"stream": stream, "geo": geo, "country": country, "name": name}
            rows.append(row(w, 10.0 + w, **kw))
            rows.append(row(w, 20.0 + w, indicator="influenza_positive_count", unit="specimens", **kw))
            rows.append(row(w, 200.0, indicator="specimens_processed", unit="specimens", **kw))
            for p, v in (("influenza_a_h3n2", 5.0), ("influenza_a_h1n1pdm09", 3.0), ("influenza_b", 2.0)):
                rows.append(
                    row(w, v + w, indicator="influenza_positive_count", unit="specimens", pathogen=p, **kw)
                )
    return sorted(rows, key=lambda r: r.period_start, reverse=True)


class TestLabels:
    def test_subtype_is_named_as_part_of_its_type(self):
        label = series_label(
            row(0, 4.0, indicator="influenza_positive_count", pathogen="influenza_a_h3n2", unit="specimens")
        )
        assert "influenza A(H3N2) subtype (part of influenza A)" in label
        assert "specimens that tested positive" in label
        assert "sentinel surveillance" in label

    def test_total_and_positivity_are_distinguishable(self):
        total = series_label(row(0, 9.0, indicator="influenza_positive_count", unit="specimens"))
        assert "all influenza types combined" in total
        assert "percentage of tested specimens" in series_label(row(0, 9.0))


class TestRequest:
    def test_measures_and_subtypes_are_recognised(self):
        assert parse_series_request("How many specimens were tested?").indicators == (
            "specimens_processed",
        )
        req = parse_series_request("Is H3N2 rising in Pakistan?")
        assert req.pathogens == ("influenza_a_h3n2",) and req.wants_subtypes
        assert parse_series_request("What is the positivity?").indicators == ("influenza_positivity",)
        assert "influenza_positive_count" in parse_series_request("How many positive cases?").indicators


class TestSelection:
    def test_default_keeps_weeks_of_the_main_stream_not_one_week_of_everything(self):
        evidence = select_evidence(flunet_weeks(12), "How has influenza changed in Pakistan?")
        streams = {r.surveillance_stream for r in evidence[:8]}
        assert streams == {"sentinel"}
        positivity = [
            r
            for r in evidence
            if r.indicator == "influenza_positivity" and r.surveillance_stream == "sentinel"
        ]
        assert len(positivity) == 8  # eight weeks of one series, so a trend is visible
        # positivity, positives and tests of the same stream come first: they explain each other
        assert [r.indicator for r in evidence[::8][:3]] == [
            "influenza_positivity", "influenza_positive_count", "specimens_processed",
        ]
        assert [r.period_start for r in positivity] == sorted(r.period_start for r in positivity)
        assert all(r.pathogen is None for r in evidence)  # totals, not subtypes, by default
        assert len(evidence) <= 40

    def test_subtype_question_adds_the_latest_split(self):
        evidence = select_evidence(flunet_weeks(10), "Which influenza subtypes are circulating?")
        latest_subtypes = {r.pathogen for r in evidence if r.pathogen}
        assert latest_subtypes == {"influenza_a_h3n2", "influenza_a_h1n1pdm09", "influenza_b"}

    def test_named_subtype_becomes_the_main_series(self):
        evidence = select_evidence(flunet_weeks(10), "Is H3N2 going up?")
        assert evidence[0].pathogen == "influenza_a_h3n2"

    def test_each_country_keeps_its_own_series_in_a_comparison(self):
        rows = flunet_weeks(8) + flunet_weeks(8, geo="us", country="US", name="United States")
        evidence = select_evidence(rows, "Compare influenza positivity in Pakistan and the US")
        assert {r.country_code for r in evidence} == {"PK", "US"}

    def test_missing_weeks_stay_in_the_window(self):
        rows = [row(w, None if w == 5 else 10.0 + w) for w in range(8)]
        evidence = select_evidence(rows, "trend")
        assert any(r.value is None for r in evidence)

    def test_empty_input(self):
        assert select_evidence((), "anything") == ()


class TestTrends:
    def test_week_over_week_change_is_exact_and_same_series(self):
        evidence = tuple(row(w, v) for w, v in enumerate([8.1, 9.0, 12.5]))
        (trend,) = summarise_trends(evidence)
        assert trend.direction == "up"
        assert trend.change == Decimal("3.5")
        assert trend.latest_marker == "[S3]" and trend.previous_marker == "[S2]"
        assert "up from 9%" in trend.text and "3.5 percentage points" in trend.text
        assert "ranged from 8.1 to 12.5%" in trend.text

    def test_a_gap_is_reported_not_bridged_with_zero(self):
        evidence = tuple(row(w, v) for w, v in enumerate([10.0, None, 7.0]))
        (trend,) = summarise_trends(evidence)
        assert trend.previous_value == Decimal("10.0")  # compared with the last REPORTED week
        assert "no reported value" in trend.text
        assert "1 period(s) not reported" in trend.text

    def test_single_snapshot_is_not_a_trend(self):
        assert summarise_trends((row(0, 5.0, pathogen="influenza_b"),)) == ()

    def test_counts_keep_their_unit(self):
        evidence = tuple(
            row(w, v, indicator="influenza_positive_count", unit="specimens")
            for w, v in enumerate([40.0, 31.0])
        )
        (trend,) = summarise_trends(evidence)
        assert trend.direction == "down" and "9 specimens" in trend.text


class TestVerificationAndPrompt:
    def test_quoting_a_computed_change_passes_but_inventing_one_fails(self):
        evidence = tuple(row(w, v) for w, v in enumerate([9.0, 12.5]))
        bundle = EvidenceBundle(structured=evidence, trends=summarise_trends(evidence))
        assert "3.5" in allowed_numbers(bundle)
        ok = check_citations("Positivity rose by 3.5 percentage points [S1][S2].", bundle)
        assert ok.all_supported
        bad = check_citations("Positivity rose by 38.9 percent [S1][S2].", bundle)
        assert not bad.all_supported and "38.9" in bad.unsupported_numbers

    def test_prompt_names_series_and_explains_measures(self):
        evidence = tuple(
            row(w, v, indicator="influenza_positive_count", unit="specimens", pathogen="influenza_a_h3n2")
            for w, v in enumerate([4.0, 6.0])
        )
        bundle = EvidenceBundle(structured=evidence, trends=summarise_trends(evidence))
        prompt = render_user_prompt("Is H3N2 rising?", bundle)
        assert "influenza A(H3N2) subtype (part of influenza A)" in prompt
        assert "Same-series comparisons computed by VirusWatch" in prompt
        assert "Positive specimens are laboratory tests" in prompt
        assert "influenza_a_h3n2" not in prompt.split("Retrieved documents")[0].split("Series:")[1]


class TestTruncationGuard:
    def test_finish_reason_is_read_from_enum_or_string(self):
        from types import SimpleNamespace

        from app.ai.gemini import _finish_reason

        class Reason:
            name = "MAX_TOKENS"

        assert _finish_reason(SimpleNamespace(candidates=[SimpleNamespace(finish_reason=Reason())])) == "MAX_TOKENS"
        assert _finish_reason(SimpleNamespace(candidates=[SimpleNamespace(finish_reason="FinishReason.STOP")])) == "STOP"
        assert _finish_reason(SimpleNamespace(candidates=[])) is None
        assert _finish_reason(object()) is None

    def test_percentages_are_written_to_one_decimal(self):
        from app.ai.indicators import display_number

        assert display_number(22.4409, "percent") == "22.4"
        assert display_number(10.05, "percent") == "10.1"
        assert display_number(57.0, "specimens") == "57"


class TestGroupedMarkers:
    def test_grouped_markers_are_split_and_then_verify(self):
        from app.ai.citation import normalise_markers

        assert normalise_markers("rose [S7, S8] and [S1;S2 ] then [D1]") == (
            "rose [S7][S8] and [S1][S2] then [D1]"
        )
        evidence = tuple(row(w, v) for w, v in enumerate([9.0, 12.5]))
        bundle = EvidenceBundle(structured=evidence, trends=summarise_trends(evidence))
        text = normalise_markers("Positivity rose to 12.5% from 9% [S1, S2].")
        assert check_citations(text, bundle).all_supported

    def test_only_the_newest_week_of_a_series_is_called_stale(self):
        evidence = tuple(row(w, 9.0 + w) for w in range(3))
        prompt = render_user_prompt("trend", EvidenceBundle(structured=evidence), today=date(2027, 6, 1))
        assert prompt.count("STALE") == 1


class TestNamedSourceAndLabType:
    """Manuscript E4 A2/A3: CDC lab-type questions retrieved FluNet rows (no indicator/source
    matching). The requested CDC series must now come first."""

    def us_rows(self):
        rows = []
        for w in range(8):
            for ind in ("influenza_positivity_public_health", "influenza_positivity_clinical"):
                r = row(w, 10.0 + w, indicator=ind, stream=None, geo="us", country="US", name="United States")
                rows.append(r.__class__(**{**r.__dict__, "source_slug": "cdc_fluview"}))
            rows.append(row(w, 30.0, geo="us", country="US", name="United States"))  # FluNet sentinel
        return rows

    def test_public_health_lab_question_gets_the_cdc_public_health_series(self):
        evidence = select_evidence(
            self.us_rows(), "What is the latest CDC public health laboratory influenza positivity?"
        )
        assert evidence[0].indicator == "influenza_positivity_public_health"
        assert evidence[0].source_slug == "cdc_fluview"

    def test_clinical_lab_question_gets_the_clinical_series(self):
        evidence = select_evidence(self.us_rows(), "And in clinical labs?")
        assert evidence[0].indicator == "influenza_positivity_clinical"

    def test_named_source_wins_and_who_pronoun_is_ignored(self):
        assert parse_series_request("What does FluNet show?").sources == ("who_flunet",)
        assert parse_series_request("who is most affected?").sources == ()
        assert parse_series_request("CDC data please").sources == ("cdc_fluview",)
