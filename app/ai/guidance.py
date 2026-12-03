"""Official, disease-specific health guidance that works without the database or a model.

Why: questions such as "how can I protect myself from influenza?" are about guidance, not about
surveillance numbers. They must be answerable when no observation matches, when the RAG document
store is empty and when Gemini is unavailable (quota, outage, no key). This module provides:

* a library of VERBATIM passages from official pages (app/ai/guidance_data/<disease>.json, built
  and checked word for word by scripts/build_guidance.py), with URL, publication date, retrieval
  time and page checksum;
* deterministic topic detection (prevention, spread, children, what to do when sick, symptoms,
  vaccination, high-risk groups) and passage selection, so retrieval needs no embedding call;
* a code-rendered answer that only quotes passages, each with its [D#] marker, for when no
  verified model answer is available. Nothing is paraphrased, summarised or invented.

Further official pages (CDC, Pakistan NIH) are cited as links only: their text is not copied
(see the builder for why).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, UTC
from functools import lru_cache
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from app.ai.models import Citation, DocumentEvidence

DATA_DIR = Path(__file__).resolve().parent / "guidance_data"
MAX_PASSAGES = 6

# Topic -> question pattern. Order = priority when several match.
TOPIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("if_sick", re.compile(
        r"\b(?:if|when)\s+(?:i|you|we|they|he|she|my\s+\w+|someone)\s+(?:get|gets|have|has|"
        r"catch|catches|got)\b|\bgot\s+(?:the\s+)?(?:flu|influenza)\b|\b(?:i'?m|i\s+am|am\s+i)\s+"
        r"(?:sick|ill|unwell)\b|\bwhat\s+should\s+i\s+do\b|\btreat(?:ment|ed|ing)?\b|\bcare\s+for\b|"
        r"\brecover\w*\b|\bmedicines?\b|\bfeel(?:ing)?\s+(?:ill|sick|unwell)\b|\bhome\s+care\b",
        re.I)),
    ("children", re.compile(
        r"\b(?:child|children|kids?|bab(?:y|ies)|infants?|toddlers?|sons?|daughters?|newborns?|"
        r"school\w*)\b", re.I)),
    ("transmission", re.compile(
        r"\b(?:spread\w*|transmi\w+|contagious|catch(?:es|ing)?|pass(?:ed)?\s+on|infectious)\b",
        re.I)),
    ("vaccination", re.compile(r"\b(?:vaccin\w*|jabs?|flu\s+shots?|immuni[sz]\w*)\b", re.I)),
    ("prevention", re.compile(
        r"\b(?:protect\w*|prevent\w*|avoid\w*|safe|safety|precautions?|stay\s+healthy|"
        r"reduce\s+(?:the\s+)?risk|stop\s+(?:getting|catching))\b", re.I)),
    ("symptoms", re.compile(r"\b(?:symptoms?|signs?|feel\s+like)\b", re.I)),
    ("high_risk", re.compile(
        r"\b(?:pregnan\w*|elderly|older\s+(?:people|adults)|chronic|diabet\w*|asthma|"
        r"high[- ]risk|immun\w*\s*(?:compromised|suppress\w*))\b", re.I)),
)
# "What is influenza?" / "Tell me about flu": a short general overview.
_GENERAL = re.compile(r"\b(?:what\s+is|what\s+are|about|explain|overview)\b", re.I)
_GENERAL_TOPICS = ("transmission", "symptoms", "prevention")

TOPIC_PHRASES = {
    "if_sick": "what to do if you have",
    "children": "protecting children from",
    "transmission": "how it spreads:",
    "vaccination": "vaccination against",
    "prevention": "protecting yourself from",
    "symptoms": "the symptoms of",
    "high_risk": "people at higher risk from",
}


@dataclass(frozen=True)
class GuidancePassage:
    id: str
    section: str
    topics: tuple[str, ...]
    lead: str
    items: tuple[str, ...]
    source_id: str

    @property
    def text(self) -> str:
        """The passage as quoted: the lead sentence and, for lists, its items in order."""
        if not self.items:
            return self.lead
        return f"{self.lead} " + "; ".join(i.rstrip(".") for i in self.items) + "."


@dataclass(frozen=True)
class GuidanceSource:
    id: str
    title: str
    publisher: str
    url: str
    published: date | None
    retrieved_at: datetime | None
    sha256: str
    licence: str
    authority_level: str


@dataclass(frozen=True)
class GuidanceLink:
    title: str
    publisher: str
    url: str
    topics: tuple[str, ...]


@dataclass(frozen=True)
class GuidanceLibrary:
    disease: str
    sources: dict[str, GuidanceSource]
    passages: tuple[GuidancePassage, ...]
    links: tuple[GuidanceLink, ...]


@lru_cache(maxsize=32)
def load_guidance(disease: str | None) -> GuidanceLibrary | None:
    """The curated library for one disease, or None (no curated guidance for it)."""
    if not disease or not re.fullmatch(r"[a-z0-9_]{1,64}", disease):
        return None
    path = DATA_DIR / f"{disease}.json"
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    sources = {
        s["id"]: GuidanceSource(
            id=s["id"],
            title=s["title"],
            publisher=s["publisher"],
            url=s["url"],
            published=date.fromisoformat(s["published"]) if s.get("published") else None,
            retrieved_at=datetime.fromisoformat(s["retrieved_at"]) if s.get("retrieved_at") else None,
            sha256=s["sha256"],
            licence=s["licence"],
            authority_level=s["authority_level"],
        )
        for s in raw["sources"]
    }
    passages = tuple(
        GuidancePassage(
            id=p["id"],
            section=p["section"],
            topics=tuple(p["topics"]),
            lead=p["lead"],
            items=tuple(p["items"]),
            source_id=p["source_id"],
        )
        for p in raw["passages"]
    )
    links = tuple(
        GuidanceLink(title=k["title"], publisher=k["publisher"], url=k["url"],
                     topics=tuple(k["topics"]))
        for k in raw.get("links", [])
    )
    return GuidanceLibrary(disease=raw["disease"], sources=sources, passages=passages, links=links)


def guidance_topics(question: str, *, allow_general: bool = True) -> tuple[str, ...]:
    """Guidance topics a question asks about, most specific first; () if it asks about none.

    allow_general: treat "what is influenza?" as a request for an overview. Off for questions
    that also ask for data ("what is the latest influenza positivity?"), which are not guidance."""
    topics = tuple(name for name, pattern in TOPIC_PATTERNS if pattern.search(question))
    if not topics and allow_general and _GENERAL.search(question):
        return _GENERAL_TOPICS
    return topics


def select_passages(
    library: GuidanceLibrary, topics: tuple[str, ...], limit: int = MAX_PASSAGES
) -> tuple[GuidancePassage, ...]:
    """Passages tagged with the asked topics: most topics in common first, then by the first
    (most specific) asked topic they cover, then in the page's own order."""
    scored = []
    for order, passage in enumerate(library.passages):
        shared = [t for t in topics if t in passage.topics]
        if not shared:
            continue
        first = min(topics.index(t) for t in shared)
        # How central the asked topic is to the passage: its main tag (0) before a side tag.
        centrality = min(passage.topics.index(t) for t in shared)
        scored.append((first, centrality, -len(shared), order, passage))
    scored.sort(key=lambda s: s[:4])
    return tuple(s[4] for s in scored[:limit])


def _evidence(library: GuidanceLibrary, passage: GuidancePassage) -> DocumentEvidence:
    source = library.sources[passage.source_id]
    published = (
        datetime.combine(source.published, time(0), UTC) if source.published else None
    )
    return DocumentEvidence(
        chunk_id=uuid5(NAMESPACE_URL, f"{source.url}#{passage.id}"),
        document_id=uuid5(NAMESPACE_URL, source.url),
        content=passage.text,
        similarity=1.0,
        title=f"{source.title}: {passage.section}",
        publisher=source.publisher,
        source_url=source.url,
        document_type="fact_sheet",
        authority_level=source.authority_level,
        country_code=None,
        disease=library.disease,
        published_at=published,
        retrieved_at=source.retrieved_at,
        language="en",
        review_status="approved",
    )


@dataclass(frozen=True)
class CuratedGuidance:
    documents: tuple[DocumentEvidence, ...]
    links: tuple[Citation, ...]
    topics: tuple[str, ...]


def curated_guidance(
    disease: str | None, question: str, *, allow_general: bool = True
) -> CuratedGuidance | None:
    """Official passages and further-reading links for a guidance question, or None when the
    question asks no guidance topic or no curated library exists for the disease."""
    library = load_guidance(disease)
    if library is None:
        return None
    topics = guidance_topics(question, allow_general=allow_general)
    if not topics:
        return None
    passages = select_passages(library, topics)
    if not passages:
        return None
    links = tuple(
        Citation(
            marker=f"[R{i}]",
            kind="reference",
            label=link.title,
            source_url=link.url,
            retrieved_at=None,
            publisher=link.publisher,
            authority_level="official",
            excerpt=None,
            cited_in_answer=None,
        )
        for i, link in enumerate(
            [k for k in library.links if any(t in k.topics for t in topics)], start=1
        )
    )
    return CuratedGuidance(
        documents=tuple(_evidence(library, p) for p in passages), links=links, topics=topics
    )


_CURATED_CHUNK_IDS: set[UUID] = set()


def is_curated(doc: DocumentEvidence) -> bool:
    if not _CURATED_CHUNK_IDS:
        for path in DATA_DIR.glob("*.json"):
            library = load_guidance(path.stem)
            if library:
                _CURATED_CHUNK_IDS.update(_evidence(library, p).chunk_id for p in library.passages)
    return doc.chunk_id in _CURATED_CHUNK_IDS


def render_guidance_answer(
    documents: tuple[tuple[str, DocumentEvidence], ...], topics: tuple[str, ...], disease: str
) -> str:
    """Code-written answer that quotes official passages verbatim, each with its marker.

    `documents` are (marker, evidence) pairs for the curated passages in the bundle."""
    label = disease.replace("_", " ")
    lead_topic = TOPIC_PHRASES.get(topics[0], "") if topics else ""
    if lead_topic.endswith(":"):
        heading = f"Official guidance on {label}, {lead_topic}"
    else:
        heading = f"Official guidance on {lead_topic} {label}:".replace("  ", " ")
    publishers = sorted({d.publisher for _, d in documents})
    lines = [heading, ""]
    for marker, doc in documents:
        lines.append(f"- {doc.content} {marker}")
    lines += [
        "",
        f"These points are quoted word for word from {', '.join(publishers)} (no AI-written "
        "text). They are general guidance, not a diagnosis: for personal medical advice, or if "
        "symptoms are severe or getting worse, contact a health professional. Further official "
        "guidance is linked below.",
    ]
    return "\n".join(lines)
