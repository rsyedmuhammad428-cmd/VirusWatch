"""What a stored series means, which series a question asks for, and how they changed.

Pure code, no model. Three jobs:

1. Plain-language labels. Stored identifiers ("influenza_positive_count", pathogen
   "influenza_a_h3n2", stream "sentinel") are precise but opaque; the assistant must be able to say
   "specimens that tested positive for influenza A(H3N2) at sentinel sites" and make clear that a
   subtype is part of a larger total, that positives are not all cases in the population, and that
   positivity is a share of tested specimens.

2. Evidence selection. One week of WHO FluNet data for one country is about 16 rows (five
   subtypes/lineages, two streams, three indicators). Taking "the newest N rows" therefore gives a
   single week of mixed subtypes, so no trend can be described. Instead, rows are grouped into
   series (geography x source x disease x pathogen x indicator x stream x unit) and the most
   relevant series are kept with their last WEEKS_PER_SERIES periods, in time order.

3. Trend summaries. Week-over-week and window comparisons are computed here, exactly, so the model
   never has to subtract or estimate. Only comparisons of the same series are made, only between
   periods that both have a value, and a gap is reported as a gap, never bridged with zero.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.ai.models import StructuredObservation

WEEKS_PER_SERIES = 8
MAX_SERIES = 4
MAX_EVIDENCE_ROWS = 40

# --- 1. labels ------------------------------------------------------------------------------

PATHOGEN_LABELS: dict[str | None, str] = {
    None: "all influenza types combined",
    "influenza_a": "influenza A (all A viruses, subtyped or not)",
    "influenza_b": "influenza B (all B viruses)",
    "influenza_a_h1n1pdm09": "influenza A(H1N1)pdm09 subtype (part of influenza A)",
    "influenza_a_h3n2": "influenza A(H3N2) subtype (part of influenza A)",
    "influenza_b_yamagata": "influenza B/Yamagata lineage (part of influenza B)",
    "influenza_b_victoria": "influenza B/Victoria lineage (part of influenza B)",
}

INDICATOR_LABELS: dict[str, str] = {
    "influenza_positivity": "influenza positivity: the percentage of tested specimens that were "
    "positive for influenza",
    "influenza_positive_count": "number of laboratory specimens that tested positive",
    "specimens_processed": "number of specimens tested by the laboratory",
    "influenza_positivity_clinical": "influenza positivity in clinical laboratories: the "
    "percentage of tested specimens that were positive",
    "influenza_positivity_public_health": "influenza positivity in public health laboratories: "
    "the percentage of tested specimens that were positive",
    "ili_pct_weighted": "influenza-like illness: weighted percentage of outpatient visits for "
    "fever with cough or sore throat",
    "suspected_cases_reported": "suspected cases reported by health facilities (not "
    "laboratory-confirmed)",
}

STREAM_LABELS: dict[str | None, str] = {
    "sentinel": "sentinel surveillance (a fixed network of selected hospitals and clinics; it "
    "samples patients, it does not count every case)",
    "nonsentinel": "non-sentinel testing (specimens from other laboratories and facilities)",
    "undefined": "testing stream not specified by the source",
    None: "",
}

DEFINITIONS = (
    "Positive specimens are laboratory tests that found the virus; they are not the total number "
    "of people infected in the population.",
    "Specimens tested is how many samples the laboratory processed; more testing alone can raise "
    "the number of positives.",
    "Positivity is the share of tested specimens that were positive, so it is less affected by "
    "how many tests were done; with few tests it is unstable.",
    "A subtype or lineage count (for example A(H3N2)) is part of the total for its type; subtype "
    "counts do not add up to all cases because some specimens are not subtyped.",
    "Sentinel surveillance samples patients at selected sites; it shows the direction of "
    "activity, not the number of cases in the country.",
    "A missing value means the source did not report that week; it is never zero.",
)


def pathogen_label(pathogen: str | None, disease: str) -> str:
    if disease != "influenza":
        return pathogen.replace("_", " ") if pathogen else ""
    return PATHOGEN_LABELS.get(pathogen, (pathogen or "").replace("_", " "))


def indicator_label(indicator: str) -> str:
    return INDICATOR_LABELS.get(indicator, indicator.replace("_", " "))


def series_label(obs: StructuredObservation) -> str:
    """e.g. 'influenza: number of laboratory specimens that tested positive -- influenza
    A(H3N2) subtype (part of influenza A); sentinel surveillance (...)'."""
    parts = [f"{obs.disease.replace('_', ' ')}: {indicator_label(obs.indicator)}"]
    pathogen = pathogen_label(obs.pathogen, obs.disease)
    if pathogen and (obs.pathogen is not None or obs.indicator == "influenza_positive_count"):
        parts.append(f"for {pathogen}")
    stream = STREAM_LABELS.get(obs.surveillance_stream, obs.surveillance_stream or "")
    if stream:
        parts.append(f"from {stream}")
    return "; ".join(parts)


# --- 2. which series the question asks for ---------------------------------------------------


@dataclass(frozen=True)
class SeriesRequest:
    indicators: tuple[str, ...] = ()  # explicitly requested indicators, in priority order
    pathogens: tuple[str, ...] = ()  # explicitly requested subtypes/lineages
    wants_subtypes: bool = False  # "which strain/type/subtype"
    wants_nonsentinel: bool = False
    sources: tuple[str, ...] = ()  # a publisher named in the question ("CDC", "FluNet")


_POSITIVITY = re.compile(r"\b(positivity|positive rate|percent positive|% positive|share)\b", re.I)
_TESTED = re.compile(r"\b(tested|tests?|testing|specimens?|samples?|processed)\b", re.I)
_POSITIVES = re.compile(r"\b(positives?|positive cases|confirmed|detections?|cases?)\b", re.I)
_ILI = re.compile(r"\b(ili|influenza-like|flu-like|outpatient visits?)\b", re.I)
_SUSPECTED = re.compile(r"\b(suspected|reported cases|cases?)\b", re.I)
_HOW_MANY = re.compile(r"\b(how many|number of|count)\b", re.I)
_SUBTYPE_WORDS = re.compile(
    r"\b(subtypes?|strains?|lineages?|types?|variants?|which (flu|influenza|virus))\b", re.I
)
_NONSENTINEL = re.compile(r"\b(non-?sentinel|all labs|other labs)\b", re.I)
_PUBLIC_HEALTH_LAB = re.compile(r"\bpublic[- ]health (?:lab|labs|laborator\w*)\b", re.I)
_CLINICAL_LAB = re.compile(r"\bclinical (?:lab|labs|laborator\w*)\b", re.I)
# A publisher named in the question. "WHO" is matched in capitals only ("who is ..." is a pronoun).
_SOURCE_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("cdc_fluview", re.compile(r"\b(?:cdc|fluview)\b", re.I)),
    ("who_flunet", re.compile(r"\bWHO\b|\b[Ff]lu[Nn]et\b")),
    ("pk_nih_weekly_bulletin", re.compile(r"\b(?:nih|idsrs?)\b", re.I)),
)
_PATHOGEN_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("influenza_a_h1n1pdm09", re.compile(r"\bh1n1(pdm0?9)?\b|\bswine flu\b", re.I)),
    ("influenza_a_h3n2", re.compile(r"\bh3n2\b|\bh3\b", re.I)),
    ("influenza_b_yamagata", re.compile(r"\byamagata\b", re.I)),
    ("influenza_b_victoria", re.compile(r"\bvictoria\b", re.I)),
    ("influenza_a", re.compile(r"\b(influenza|flu) a\b|\btype a\b", re.I)),
    ("influenza_b", re.compile(r"\b(influenza|flu) b\b|\btype b\b", re.I)),
)


def parse_series_request(question: str) -> SeriesRequest:
    indicators: list[str] = []
    if _PUBLIC_HEALTH_LAB.search(question):
        indicators.append("influenza_positivity_public_health")
    if _CLINICAL_LAB.search(question):
        indicators.append("influenza_positivity_clinical")
    wants_positivity = bool(_POSITIVITY.search(question))
    if wants_positivity:
        indicators.append("influenza_positivity")
    if _POSITIVES.search(question) and (not wants_positivity or _HOW_MANY.search(question)):
        indicators.append("influenza_positive_count")
    if _TESTED.search(question):
        indicators.append("specimens_processed")
    if _ILI.search(question):
        indicators.append("ili_pct_weighted")
    if _SUSPECTED.search(question):
        indicators.append("suspected_cases_reported")
    pathogens = tuple(slug for slug, pattern in _PATHOGEN_WORDS if pattern.search(question))
    return SeriesRequest(
        indicators=tuple(dict.fromkeys(indicators)),
        pathogens=pathogens,
        wants_subtypes=bool(_SUBTYPE_WORDS.search(question)) or bool(pathogens),
        wants_nonsentinel=bool(_NONSENTINEL.search(question)),
        sources=tuple(slug for slug, pattern in _SOURCE_WORDS if pattern.search(question)),
    )


# --- 2b. selecting the evidence ---------------------------------------------------------------

SeriesKey = tuple[str, str, str, str | None, str, str | None, str | None]

# Default order when the question names no indicator: the rate first (comparable over time and
# across countries), then the counts that explain it.
_DEFAULT_INDICATOR_RANK = (
    "influenza_positivity",
    "influenza_positivity_public_health",
    "influenza_positivity_clinical",
    "influenza_positive_count",
    "specimens_processed",
    "ili_pct_weighted",
)


def series_key(obs: StructuredObservation) -> SeriesKey:
    return (
        obs.geography_id,
        obs.source_slug,
        obs.disease,
        obs.pathogen,
        obs.indicator,
        obs.surveillance_stream,
        obs.unit,
    )


def _rank(key: SeriesKey, rows: Sequence[StructuredObservation], req: SeriesRequest) -> tuple:
    _, source, _, pathogen, indicator, stream, _ = key
    source_rank = 0 if not req.sources or source in req.sources else 1
    if req.indicators:
        indicator_rank = (
            req.indicators.index(indicator) if indicator in req.indicators else 50
        )
    else:
        indicator_rank = (
            _DEFAULT_INDICATOR_RANK.index(indicator)
            if indicator in _DEFAULT_INDICATOR_RANK
            else 20
        )
    if req.pathogens:
        pathogen_rank = req.pathogens.index(pathogen) if pathogen in req.pathogens else 9
    else:
        pathogen_rank = 0 if pathogen is None else 5  # the total before any subtype
    stream_rank = {"sentinel": 0, None: 1, "undefined": 2, "nonsentinel": 3}.get(stream, 4)
    if req.wants_nonsentinel and stream == "nonsentinel":
        stream_rank = 0
    with_value = sum(1 for r in rows if r.value is not None)
    newest = max(r.period_end for r in rows)
    recency = (-newest.toordinal(), -with_value)
    if req.indicators:
        # An indicator the question names outranks the stream preference.
        return (source_rank, pathogen_rank, indicator_rank, stream_rank, *recency)
    # Stream before indicator: the default answer then shows one stream's positivity, positives
    # and tests together (they explain each other) rather than one indicator from two streams.
    return (source_rank, pathogen_rank, stream_rank, indicator_rank, *recency)


def group_series(
    rows: Iterable[StructuredObservation],
) -> dict[SeriesKey, list[StructuredObservation]]:
    groups: dict[SeriesKey, list[StructuredObservation]] = {}
    for row in rows:
        groups.setdefault(series_key(row), []).append(row)
    for series in groups.values():
        series.sort(key=lambda r: r.period_start)
    return groups


def select_evidence(
    rows: Sequence[StructuredObservation],
    question: str,
    *,
    weeks: int = WEEKS_PER_SERIES,
    max_series: int = MAX_SERIES,
    max_rows: int = MAX_EVIDENCE_ROWS,
) -> tuple[StructuredObservation, ...]:
    """The most relevant series, each with its newest `weeks` periods in time order.

    Every geography in the rows gets its own best series (so "Pakistan vs the US" keeps both),
    then the remaining slots go to the next most relevant series. When subtypes are asked about,
    the newest period of every subtype in the main stream is added so the split is visible.
    Missing periods inside the window are kept: they are part of the record."""
    if not rows:
        return ()
    req = parse_series_request(question)
    groups = group_series(rows)
    ranked = sorted(groups, key=lambda k: _rank(k, groups[k], req))

    chosen: list[SeriesKey] = []
    for geography in dict.fromkeys(k[0] for k in ranked):  # best series per geography first
        first = next(k for k in ranked if k[0] == geography)
        chosen.append(first)
    for key in ranked:
        if len(chosen) >= max_series:
            break
        if key not in chosen:
            chosen.append(key)
    chosen = chosen[: max(max_series, len({k[0] for k in chosen}))]

    selected: list[StructuredObservation] = []
    for key in chosen:
        selected.extend(groups[key][-weeks:])

    if req.wants_subtypes:
        main = chosen[0]
        for key, series in groups.items():
            same_stream = key[0] == main[0] and key[5] == main[5] and key[2] == main[2]
            if key in chosen or not same_stream or key[3] is None:
                continue
            if key[4] != "influenza_positive_count":
                continue
            selected.append(series[-1])  # newest period of each subtype/lineage

    # Bound the prompt; keep the newest periods of each series when trimming.
    if len(selected) > max_rows:
        selected = sorted(selected, key=lambda r: r.period_end, reverse=True)[:max_rows]
    return tuple(sorted(selected, key=lambda r: (series_key_order(r, chosen), r.period_start)))


def series_key_order(obs: StructuredObservation, chosen: Sequence[SeriesKey]) -> int:
    key = series_key(obs)
    return chosen.index(key) if key in chosen else len(chosen)


# --- 3. trend summaries -----------------------------------------------------------------------


@dataclass(frozen=True)
class TrendSummary:
    """A same-series comparison computed by code. Markers point at the [S#] rows compared."""

    label: str
    latest_marker: str
    latest_period_end: str
    latest_value: Decimal
    previous_marker: str | None
    previous_period_end: str | None
    previous_value: Decimal | None
    change: Decimal | None  # latest - previous, same unit
    change_unit: str  # "percentage points" for percent series, else the series unit
    direction: str  # "up" | "down" | "unchanged" | "no earlier value"
    window_low: Decimal
    window_high: Decimal
    window_periods: int
    missing_periods: int
    first_marker: str
    text: str

    unit: str | None = None

    def numbers(self) -> set[str]:
        """Every number this summary states (for the citation number check)."""
        values = [self.latest_value, self.window_low, self.window_high]
        if self.previous_value is not None:
            values.append(self.previous_value)
        out = {display_number(v, self.unit) for v in values} | {_fmt(v) for v in values}
        if self.change is not None:
            out.add(_fmt(abs(self.change)))
        out |= {str(self.window_periods), str(self.missing_periods)}
        return out


def _fmt(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text if "." not in text else text.rstrip("0").rstrip(".")


def display_number(value: float | Decimal, unit: str | None) -> str:
    """How a value is written for readers: percentages to one decimal place (positivity is
    stored to four), everything else exactly. The exact value stays in the observed facts."""
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    if unit == "percent":
        number = number.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return _fmt(number)


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _round_change(value: Decimal, unit: str | None) -> Decimal:
    # Positivity is stored to 4 decimals; a change is shown to 1 decimal place for percents and
    # exactly for counts. Both inputs are shown alongside, so nothing is hidden by rounding.
    if unit == "percent":
        return value.quantize(Decimal("0.1"))
    return value


def summarise_trends(
    evidence: Sequence[StructuredObservation], *, marker_offset: int = 0
) -> tuple[TrendSummary, ...]:
    """One summary per series that has at least one value in the evidence."""
    markers = {id(obs): f"[S{i}]" for i, obs in enumerate(evidence, start=1 + marker_offset)}
    out: list[TrendSummary] = []
    for series in group_series(evidence).values():
        if len(series) < 2:
            continue  # a single subtype snapshot is not a trend
        valued = [r for r in series if r.value is not None]
        if not valued:
            continue
        latest = valued[-1]
        previous = valued[-2] if len(valued) >= 2 else None
        unit = latest.unit
        change_unit = "percentage points" if unit == "percent" else (unit or "")
        change = None
        direction = "no earlier value"
        if previous is not None:
            change = _round_change(_dec(latest.value) - _dec(previous.value), unit)
            direction = "up" if change > 0 else "down" if change < 0 else "unchanged"
        values = [_dec(r.value) for r in valued]
        label = series_label(latest)
        where = latest.geography_name
        unit_text = f" {unit}" if unit and unit != "percent" else ("%" if unit == "percent" else "")
        text = (
            f"{where}, {label}: latest {display_number(latest.value, unit)}{unit_text} for the "
            f"period ending {latest.period_end}"
        )
        if previous is not None and change is not None:
            gap_note = (
                " (the periods in between have no reported value)"
                if series.index(latest) - series.index(previous) > 1
                else ""
            )
            text += (
                f", {direction} from {display_number(previous.value, unit)}{unit_text} for the "
                f"period ending {previous.period_end}{gap_note}"
            )
            if direction != "unchanged":
                text += f" (a change of {_fmt(abs(change))} {change_unit})".rstrip()
        missing = sum(1 for r in series if r.value is None)
        text += (
            f". Over the {len(series)} periods shown the value ranged from "
            f"{display_number(min(values), unit)} to {display_number(max(values), unit)}{unit_text}"
        )
        text += f", with {missing} period(s) not reported." if missing else "."
        out.append(
            TrendSummary(
                label=label,
                latest_marker=markers[id(latest)],
                latest_period_end=latest.period_end.isoformat(),
                latest_value=_dec(latest.value),
                previous_marker=markers[id(previous)] if previous else None,
                previous_period_end=previous.period_end.isoformat() if previous else None,
                previous_value=_dec(previous.value) if previous else None,
                change=change,
                change_unit=change_unit,
                direction=direction,
                window_low=min(values),
                window_high=max(values),
                window_periods=len(series),
                missing_periods=missing,
                first_marker=markers[id(series[0])],
                text=text,
                unit=unit,
            )
        )
    return tuple(out)
