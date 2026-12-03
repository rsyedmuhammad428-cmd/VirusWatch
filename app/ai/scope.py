"""Deterministic detection of the disease and country a question is about.

No model is involved: a question that says "dengue in Pakistan" should be scoped to dengue/PK
before any data is fetched, so the evidence retrieved is about what was asked and not simply the
newest rows in the database. The tables are explicit and short on purpose -- an unrecognised
disease or country is reported as "not recognised", never silently guessed.

Disease slugs match the values stored in `observations.disease` (see supabase migrations).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# slug -> phrases (matched as whole words, case-insensitive)
DISEASE_ALIASES: dict[str, tuple[str, ...]] = {
    "influenza": ("influenza", "flu", "ili", "h1n1", "h3n2", "seasonal flu"),
    "dengue": ("dengue", "dengue fever", "breakbone fever"),
    "malaria": ("malaria",),
    "measles": ("measles", "rubeola"),
    "covid_19": ("covid", "covid-19", "covid19", "coronavirus", "sars-cov-2", "sars cov 2"),
    # Recognised so a question about them is scoped to them (and answered "no stored data" when
    # nothing is stored or visible) instead of falling back to unrelated rows for the country.
    # Slugs match observations.disease where the disease is stored (NIH bulletin identifiers).
    "polio": ("polio", "poliomyelitis", "poliovirus"),
    "cholera": ("cholera",),
    "typhoid": ("typhoid", "enteric fever"),
    "tb": ("tuberculosis", "tb"),
    "rabies": ("rabies",),
    "mpox": ("mpox", "monkeypox"),
    "chikungunya": ("chikungunya",),
    "diphtheria": ("diphtheria",),
    "pertussis": ("pertussis", "whooping cough"),
    "meningitis": ("meningitis",),
    "mumps": ("mumps",),
    "rubella": ("rubella", "german measles"),
    "chickenpox": ("chickenpox", "chicken pox", "varicella"),
    "cchf": ("cchf", "crimean-congo", "congo fever", "crimean congo haemorrhagic fever"),
    "hiv_aids": ("hiv", "aids"),
    "leprosy": ("leprosy",),
    "anthrax": ("anthrax",),
    "brucellosis": ("brucellosis",),
}

# ISO alpha-2 -> (display name, phrases)
COUNTRY_ALIASES: dict[str, tuple[str, tuple[str, ...]]] = {
    "PK": ("Pakistan", ("pakistan", "pakistani", "pk")),
    "US": (
        "United States",
        ("united states", "usa", "u.s.", "u.s.a.", "america", "american", "us"),
    ),
    "IN": ("India", ("india", "indian")),
    "AF": ("Afghanistan", ("afghanistan", "afghan")),
    "BD": ("Bangladesh", ("bangladesh", "bangladeshi")),
    "IR": ("Iran", ("iran", "iranian")),
    "CN": ("China", ("china", "chinese")),
    "GB": ("United Kingdom", ("united kingdom", "uk", "britain", "british", "england")),
}

# "us" is also an English pronoun ("tell us about dengue"), "pk" and "ili" are short; these are
# only accepted as a country/disease when written in capitals or in an unambiguous phrase.
_CASE_SENSITIVE_ONLY = {"us", "pk", "uk", "ili", "aids", "tb"}


@dataclass(frozen=True)
class ScopeHint:
    disease: str | None = None
    country_code: str | None = None
    # More than one disease/country named (e.g. "compare Pakistan and the US"): the caller must not
    # pick one silently.
    all_diseases: tuple[str, ...] = ()
    all_countries: tuple[str, ...] = ()


def _phrase_regex(phrase: str) -> re.Pattern[str]:
    if phrase in _CASE_SENSITIVE_ONLY:
        flags, text = 0, phrase.upper()
    else:
        flags, text = re.IGNORECASE, phrase
    escaped = re.escape(text).replace(r"\ ", r"\s+")
    return re.compile(rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])", flags)


_DISEASE_PATTERNS = {
    slug: [_phrase_regex(p) for p in phrases] for slug, phrases in DISEASE_ALIASES.items()
}
_COUNTRY_PATTERNS = {
    code: [_phrase_regex(p) for p in phrases] for code, (_, phrases) in COUNTRY_ALIASES.items()
}


def country_name(country_code: str | None) -> str | None:
    if country_code is None:
        return None
    entry = COUNTRY_ALIASES.get(country_code)
    return entry[0] if entry else country_code


def extract_scope(text: str) -> ScopeHint:
    diseases = tuple(
        slug
        for slug, patterns in _DISEASE_PATTERNS.items()
        if any(p.search(text) for p in patterns)
    )
    countries = tuple(
        code
        for code, patterns in _COUNTRY_PATTERNS.items()
        if any(p.search(text) for p in patterns)
    )
    return ScopeHint(
        disease=diseases[0] if len(diseases) == 1 else None,
        country_code=countries[0] if len(countries) == 1 else None,
        all_diseases=diseases,
        all_countries=countries,
    )
