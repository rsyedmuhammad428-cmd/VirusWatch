from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from app.datasets.nih_table import parse_province_tables

TEXT = Path("tests/fixtures/datasets/nih_week26_table1.txt").read_text(encoding="utf-8")


def value(parse, disease, province):
    return next(c for c in parse.counts if c.disease == disease and c.province == province)


def test_real_week26_table_parses_every_row_and_province():
    p = parse_province_tables(TEXT)
    assert not p.rejected
    assert len(p.totals) == 23 and len(p.counts) == 23 * 7
    assert {c.year for c in p.counts} == {2026} and {c.week for c in p.counts} == {26}


def test_priority_diseases_as_printed():
    p = parse_province_tables(TEXT)
    assert value(p, "dengue", "Sindh").value == Decimal(28)
    assert value(p, "malaria", "Sindh").value == Decimal(40159)
    assert value(p, "measles", "KP").value == Decimal(284)


def test_nr_is_missing_never_zero():
    p = parse_province_tables(TEXT)
    punjab = value(p, "dengue", "Punjab")
    assert punjab.value is None and punjab.flags == ("not_reported",)
    assert value(p, "dengue", "GB").value == Decimal(0)  # a reported zero stays a zero


def test_total_is_flagged_as_excluding_non_reporting_provinces():
    p = parse_province_tables(TEXT)
    total = next(t for t in p.totals if t.disease == "dengue")
    assert "total_excludes_non_reporting" in total.flags
    assert "Punjab" in total.non_reporting_provinces and "AJK" in total.non_reporting_provinces
    assert total.printed_total == Decimal(54) == total.sum_of_reporting


def test_printed_total_that_disagrees_with_its_parts_is_flagged():
    p = parse_province_tables(TEXT)
    ad = next(t for t in p.totals if t.disease == "ad_non_cholera")
    assert "printed_total_differs_from_sum" in ad.flags  # 85,516 printed vs 85,066 summed


def test_wrapped_label_and_ili_is_never_called_influenza():
    p = parse_province_tables(TEXT)
    assert any(c.disease == "chickenpox_varicella" for c in p.counts)
    assert any(c.disease == "ili_syndrome" for c in p.counts)
    assert not any("influenza" in c.disease for c in p.counts)


def test_missing_title_year_is_rejected_not_guessed():
    body = "\n".join(TEXT.splitlines()[2:])
    p = parse_province_tables(body)
    assert p.counts == [] and p.rejected == [(26, "year_unresolved")]


def test_hyphenated_caption_variant_is_accepted():
    p = parse_province_tables(TEXT.replace("Province/Area wise", "Province/Area-wise"))
    assert len(p.counts) == 23 * 7


def test_absent_disease_row_is_not_reported_as_zero():
    p = parse_province_tables(TEXT.replace("   Dengue ", "   Xdengue "))
    assert not any(c.disease == "dengue" for c in p.counts)  # no row => no value, not 0


# Layout copied from the real Week 28, 2026 bulletin (pdftotext -layout): the wrapped label puts
# the numbers on a line of their own and the rest of the label on the next line. Parser v1
# stopped there and silently dropped every disease below it.
WEEK28_WRAPPED = """Public Health Bulletin - Pakistan, Week 28, 2026
 Table 1: Province/Area wise distribution of most frequently reported suspected cases during Week 28, Pakistan.
  Diseases             AJK    Balochistan      GB         ICT        KP        Punjab      Sindh       Total
  Measles               NR               2          8          0        343         NR          71         424
  Chickenpox/
                        NR               1         11          5        205         NR           8        230
  Varicella
  Mumps                 NR             13           6          2        129         NR          61        211
  Dengue                NR              1           0          0         64         NR          31         96
  Chikungunya           NR               0          0          0          1         NR           1           2
 Page | 5
"""


def test_rows_after_a_wrapped_label_with_values_on_their_own_line_are_kept():
    parsed = parse_province_tables(WEEK28_WRAPPED)
    totals = {t.disease: t.printed_total for t in parsed.totals}
    assert totals == {
        "measles": 424,
        "chickenpox_varicella": 230,
        "mumps": 211,
        "dengue": 96,
        "chikungunya": 2,
    }
    assert parsed.rejected == []
    varicella = [c for c in parsed.counts if c.disease == "chickenpox_varicella"]
    assert {c.province: c.value for c in varicella}["GB"] == 11
    assert varicella[0].disease_label == "Chickenpox/ Varicella"


# Real Week 01, 2026 layout: a label wrapped WITHOUT a trailing "/" ("Diphtheria" / "(Probable)").
WEEK01_WRAPPED = """Public Health Bulletin - Pakistan, Week 01, 2026
 Table 1: Province/Area wise distribution of most frequently reported suspected cases during Week 01, Pakistan.
  Diseases                AJK    Balochistan      GB         ICT        KP       Punjab      Sindh      Total
  AFP                        0             1          0          0         17         NR           7         25
  Diphtheria
  (Probable)                 0             3          0          0         13         NR           6         22
  Gonorrhea                  0            19          0          0          0         NR           1         20
  COVID-19                   0             0          0          0         10         NR           0         10
  VL                         0             2          0          0          0         NR           0          2
 Page | 5
"""


def test_label_wrapped_without_a_slash_does_not_end_the_table():
    totals = {t.disease: t.printed_total for t in parse_province_tables(WEEK01_WRAPPED).totals}
    assert totals == {
        "afp": 25, "diphtheria_probable": 22, "gonorrhea": 20, "covid_19": 10, "vl": 2
    }


# Real Week 25, 2026 layout: label / values-only line / "(Probable)" tail starting with "(".
WEEK25_WRAPPED = """Public Health Bulletin - Pakistan, Week 25, 2026
  Table 1: Province/Area wise distribution of most frequently reported suspected cases during Week 25, Pakistan.
   Diseases             AJK    Balochistan      GB         ICT        KP        Punjab      Sindh       Total
   Rabies                NR               6          0          0          0         NR           2          8
   Diphtheria
                         NR               6          0          0          1         NR           0           7
   (Probable)
   NT                    NR               6          0          0          1         NR           0           7
   CCHF                  NR               0          0          0          3         NR           0           3
  Page | 5
"""


def test_tail_starting_with_parenthesis_keeps_the_same_disease_slug():
    totals = {t.disease: t.printed_total for t in parse_province_tables(WEEK25_WRAPPED).totals}
    assert totals == {"rabies": 8, "diphtheria_probable": 7, "nt": 7, "cchf": 3}
