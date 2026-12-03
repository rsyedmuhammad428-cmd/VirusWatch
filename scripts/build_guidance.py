"""Builds app/ai/guidance_data/<disease>.json: official guidance passages quoted VERBATIM.

    python scripts/build_guidance.py                      # download the WHO page now
    python scripts/build_guidance.py --html saved.html    # use a copy downloaded earlier

Why this exists: the assistant must answer "how do I protect myself from influenza?" even when the
surveillance database has nothing for the question, the RAG document store is empty and Gemini is
unavailable. It therefore needs official guidance text that does not depend on a model.

Integrity rules (enforced below, the build fails otherwise):
* every passage is copied word for word from the official page's text: each lead line and each
  list item must occur exactly in the extracted page text, so nothing is paraphrased or invented;
* the page's URL, publication date, retrieval time and SHA-256 are recorded with the passages;
* sources whose terms do not cover reuse are listed as LINKS only (no text): CDC pages (they block
  automated download, so their current text could not be checked) and Pakistan NIH (no licence or
  terms published; its advisory is a scanned PDF). Links were confirmed to exist on 2026-11-14.

WHO fact sheets are WHO publications (CC BY-NC-SA 3.0 IGO): quoting with attribution, for a
non-commercial public-health purpose, is permitted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.rag.extract import extract_html  # noqa: E402

OUT_DIR = ROOT / "app" / "ai" / "guidance_data"

WHO_URL = "https://www.who.int/news-room/fact-sheets/detail/influenza-(seasonal)"

# (id, section, topics, lead, items). Topics: prevention, transmission, symptoms, if_sick,
# children, high_risk, vaccination. Lead and every item must appear verbatim on the page.
INFLUENZA_PASSAGES: list[tuple[str, str, list[str], str, list[str]]] = [
    ("who-prev-vaccine", "Prevention", ["prevention", "vaccination", "children"],
     "Vaccination is the best way to prevent influenza.", []),
    ("who-prev-annual", "Prevention", ["prevention", "vaccination"],
     "Immunity from vaccination goes away over time so annual vaccination is recommended to "
     "protect against influenza.", []),
    ("who-prev-other", "Prevention", ["prevention", "children", "transmission"],
     "Other ways to prevent influenza:",
     ["wash and dry your hands regularly",
      "cover your mouth and nose when coughing or sneezing",
      "dispose of tissues correctly",
      "stay home when feeling unwell",
      "avoid close contact with sick people",
      "avoid touching your eyes, nose or mouth."]),
    ("who-prev-groups", "Prevention", ["prevention", "vaccination", "children", "high_risk"],
     "Annual vaccination is recommended for:",
     ["pregnant women",
      "children aged 6 months to 5 years",
      "people over age 65",
      "people with chronic medical conditions",
      "health workers."]),
    ("who-prev-highrisk", "Prevention", ["prevention", "vaccination", "high_risk", "children"],
     "Vaccination is especially important for people at high risk of influenza complications "
     "and their carers.", []),
    ("who-spread-overview", "Overview", ["transmission"],
     "Influenza spreads easily between people when they cough or sneeze.", []),
    ("who-spread", "Transmission", ["transmission", "prevention"],
     "Seasonal influenza spreads easily, with rapid transmission in crowded areas including "
     "schools and nursing homes. When an infected person coughs or sneezes, droplets containing "
     "viruses (infectious droplets) are dispersed into the air and can infect persons in close "
     "proximity. The virus can also be spread by hands contaminated with influenza viruses. To "
     "prevent transmission, people should cover their mouth and nose with a tissue when coughing "
     "and wash their hands regularly.", []),
    ("who-risk-groups", "Epidemiology", ["children", "high_risk"],
     "People at greater risk of severe disease or complications when infected are pregnant "
     "women, children under 5 years of age, older people, individuals with chronic medical "
     "conditions (such as chronic cardiac, pulmonary, renal, metabolic, neurodevelopmental, liver "
     "or hematologic diseases) and individuals with immunosuppressive conditions/treatments (such "
     "as HIV, receiving chemotherapy or steroids, or malignancy).", []),
    ("who-symptoms", "Signs and symptoms", ["symptoms", "if_sick"],
     "Symptoms include:",
     ["sudden onset of fever", "cough (usually dry)", "headache", "muscle and joint pain",
      "severe malaise (feeling unwell)", "sore throat", "runny nose."]),
    ("who-sick-mild", "Treatment", ["if_sick", "children"],
     "People with mild symptoms should:",
     ["stay home to avoid infecting other people", "rest", "drink plenty of fluids",
      "treat other symptoms such as fever", "seek medical care if symptoms get worse."]),
    ("who-sick-severe", "Treatment", ["if_sick", "high_risk"],
     "People with severe symptoms or other medical conditions should seek medical care.", []),
    ("who-sick-antivirals", "Treatment", ["if_sick", "high_risk", "children"],
     "People at high risk or with severe symptoms should be treated with antiviral medications "
     "as soon as possible. They include people who are:",
     ["pregnant", "children under 59 months of age", "aged 65 years and older",
      "living with other chronic illnesses", "receiving chemotherapy",
      "living with suppressed immune systems due to HIV or other conditions."]),
    ("who-sick-warning", "Signs and symptoms", ["if_sick", "symptoms", "high_risk"],
     "Influenza can worsen symptoms of other chronic diseases. In severe cases influenza can lead "
     "to pneumonia and sepsis. People with other medical issues or who have severe symptoms should "
     "seek medical care.", []),
]

# Official pages cited as further reading only (no text copied). Topics decide when each is shown.
INFLUENZA_LINKS: list[dict[str, object]] = [
    {"title": "CDC: Healthy Habits to Prevent Flu", "publisher": "US Centers for Disease Control "
     "and Prevention", "url": "https://www.cdc.gov/flu/prevention/actions-prevent-flu.html",
     "topics": ["prevention", "transmission", "vaccination"]},
    {"title": "CDC: How Flu Spreads", "publisher": "US Centers for Disease Control and "
     "Prevention", "url": "https://www.cdc.gov/flu/spread/index.html", "topics": ["transmission"]},
    {"title": "CDC: Flu and Children", "publisher": "US Centers for Disease Control and "
     "Prevention", "url": "https://www.cdc.gov/flu/highrisk/children.html",
     "topics": ["children", "high_risk"]},
    {"title": "CDC: Flu - What To Do If You Get Sick", "publisher": "US Centers for Disease "
     "Control and Prevention", "url": "https://www.cdc.gov/flu/takingcare/index.html",
     "topics": ["if_sick", "symptoms"]},
    {"title": "NIH Pakistan: Advisory for Influenza (December 2025)", "publisher": "National "
     "Institutes of Health, Pakistan", "url": "https://www.nih.org.pk/wp-content/uploads/2025/12/"
     "Advisory%20for%20Influenza%20-%20Dec%202025.pdf",
     "topics": ["prevention", "transmission", "vaccination", "children", "high_risk", "if_sick",
                "symptoms"]},
]


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "VirusWatch-Guidance/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed https URL
        return response.read()


def _normalise(text: str) -> str:
    return " ".join(text.split())


def build_influenza(html: bytes, retrieved_at: str) -> dict:
    page_text = _normalise("\n".join(p.text for p in extract_html(html.decode("utf-8", "replace")).pages))
    if "28 February 2025" not in page_text:
        raise SystemExit("WHO page date changed: review the passages before rebuilding.")
    passages = []
    for pid, section, topics, lead, items in INFLUENZA_PASSAGES:
        for piece in [lead, *items]:
            if _normalise(piece) not in page_text:
                raise SystemExit(f"passage {pid!r} is not verbatim on the page: {piece[:70]!r}")
        passages.append(
            {"id": pid, "section": section, "topics": topics, "lead": lead, "items": items}
        )
    return {
        "disease": "influenza",
        "review": "Verbatim excerpts checked by scripts/build_guidance.py; topic tags assigned by "
        "VirusWatch. Review by a public-health professional is recommended before relying on the "
        "tagging.",
        "sources": [
            {
                "id": "who_influenza_fact_sheet",
                "title": "Influenza (seasonal) - WHO fact sheet",
                "publisher": "World Health Organization",
                "url": WHO_URL,
                "published": "2025-02-28",
                "retrieved_at": retrieved_at,
                "sha256": hashlib.sha256(html).hexdigest(),
                "licence": "WHO publication, CC BY-NC-SA 3.0 IGO (quoted with attribution)",
                "authority_level": "official",
            }
        ],
        "passages": [{**p, "source_id": "who_influenza_fact_sheet"} for p in passages],
        "links": INFLUENZA_LINKS,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--html", type=Path, help="Use a saved copy of the WHO page")
    parser.add_argument("--retrieved-at", help="ISO timestamp of the saved copy's download")
    args = parser.parse_args()
    if args.html:
        html = args.html.read_bytes()
        retrieved_at = args.retrieved_at or datetime.fromtimestamp(
            args.html.stat().st_mtime, UTC
        ).isoformat(timespec="seconds")
    else:
        html = _download(WHO_URL)
        retrieved_at = datetime.now(UTC).isoformat(timespec="seconds")
    data = build_influenza(html, retrieved_at)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "influenza.json"
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)}: {len(data['passages'])} verbatim passages, "
          f"{len(data['links'])} links, page sha256 {data['sources'][0]['sha256'][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
