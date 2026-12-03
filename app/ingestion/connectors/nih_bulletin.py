"""Pakistan NIH Weekly Public Health Bulletin connector.

Wraps the pure, already-tested Table 1 extractor (app.datasets.nih_table) so its output reaches
the database through the same runner used by every other connector (dedup by checksum, run
tracking, rejection reporting).

How bulletins are acquired. NIH has no API, and the PDF file names follow no stable pattern (for
example "Weekly Report-42-2026.pdf", "IDSRS Weekly Report-41-2026-NA.pdf"). What IS stable, as
verified on 2026-11-13, is the official listing page https://www.nih.org.pk/phb/weekly-bulletin:
every bulletin is an <a> whose title reads "Download IDSRS Week <NN> Bulletin (<YYYY>)". So:

  * remote mode (default, schedulable): download the listing page, pick the newest
    `max_bulletins` bulletins by (year, week) from those link titles, and download those PDFs.
    Week/year come from NIH's own link text; nothing is inferred from file names. If the page
    yields no such links the run fails loudly (layout change) rather than ingesting nothing.
  * local mode (`data_dir=...`): read PDFs a person placed on disk, e.g. for an old backfill.

Older bulletins already ingested are kept; re-downloading the newest few each run lets NIH's own
corrections to a recent bulletin flow in as revisions, through the same checksum/upsert path.

Geographic resolution, stated plainly: the bulletin reports Table 1 at province level (AJK,
Balochistan, GB, ICT, KP, Punjab, Sindh), but this project's observation schema
(app.ingestion.models.ObservationRecord) has no sub-national geography field yet -- only
`country_code`. Adding one is a cross-cutting schema change (geographies table, persistence SQL,
RLS policies, the analysis/surveillance API) out of scope for this phase. Rather than silently
dropping the province breakdown or miscounting it as a national total, this connector persists
Pakistan-level ObservationRecords built from BulletinTotal.sum_of_reporting (the sum of PROVINCES
THAT REPORTED, never invented for provinces marked NR), carries the
`total_excludes_non_reporting` flag through to `quality_flags` whenever a province did not report,
and preserves the full per-province breakdown losslessly in `metadata` for when province-level
geography is added. This is documented as a known limitation in docs/PHASE7_REPORT.md, not
presented as full geographic fidelity.
"""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from app.datasets.nih_table import BulletinTotal, parse_province_tables
from app.ingestion.connectors.base import SourceConnector
from app.ingestion.errors import FetchError, SchemaMismatchError, SnapshotValidationError
from app.ingestion.http import HttpFetcher, RetryPolicy, fetch_with_retries
from app.ingestion.models import (
    IngestRequest,
    ObservationRecord,
    ParseResult,
    RowRejection,
    Snapshot,
)
from app.rag.extract import PdfExtractionError, extract_pdf

PARSER_VERSION = "nih-bulletin-2"  # 2: rows after a wrapped label with values on their own line
BULLETIN_PAGE = "https://www.nih.org.pk/phb/weekly-bulletin"
COUNTRY_CODE = "PK"

# Diseases this project prioritises (Prompt.txt / DATA PROMPT.txt); other diseases in the table
# are still parsed and persisted (indicator_type "other"), just not singled out here.
PRIORITY_DISEASES = {"dengue", "malaria", "measles", "ili_syndrome"}


DEFAULT_MAX_BULLETINS = 4
_MAX_LISTING_BYTES = 5 * 1024 * 1024

_ANCHOR = re.compile(r"<a\b([^>]*)>", re.IGNORECASE)
_ATTRIBUTE = re.compile(r"""([a-zA-Z][\w:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_BULLETIN_TITLE = re.compile(r"IDSRS\s+Week\s+(\d{1,2})\s+Bulletin\s*\((\d{4})\)", re.IGNORECASE)


@dataclass(frozen=True)
class BulletinLink:
    year: int
    week: int
    url: str


def find_bulletin_links(page_html: str, base_url: str) -> list[BulletinLink]:
    """Bulletin PDF links on NIH's listing page, newest (year, week) first, one per week.

    Week and year are read from the link title NIH writes ("Download IDSRS Week 42 Bulletin
    (2026)"), never guessed from the irregular file names."""
    found: dict[tuple[int, int], BulletinLink] = {}
    for anchor in _ANCHOR.finditer(page_html):
        attrs = {
            name.lower(): html.unescape(dq or sq)
            for name, dq, sq in _ATTRIBUTE.findall(anchor.group(1))
        }
        href, title = attrs.get("href", ""), attrs.get("title", "")
        match = _BULLETIN_TITLE.search(title)
        if not match or ".pdf" not in href.lower():
            continue
        week, year = int(match.group(1)), int(match.group(2))
        if not 1 <= week <= 53:
            continue
        parts = urlsplit(urljoin(base_url, href))
        if parts.scheme != "https" or not parts.netloc.endswith("nih.org.pk"):
            continue  # only follow links to NIH's own site
        # Drop the cache-busting query (?v=44) and percent-encode spaces in the path.
        url = urlunsplit((parts.scheme, parts.netloc, quote(parts.path, safe="/%()"), "", ""))
        found.setdefault((year, week), BulletinLink(year, week, url))
    return [found[key] for key in sorted(found, reverse=True)]


def _pack(name: str, data: bytes) -> bytes:
    return len(data).to_bytes(8, "big") + name.encode() + b"\x00" + data


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _pdftotext(pdf_bytes: bytes) -> str:
    """Extract plain text via the same, already-tested poppler pdftotext -layout wrapper the RAG
    pipeline uses (app.rag.extract.extract_pdf), reconstructed into one continuous document (one
    page's text per line-run) since app.datasets.nih_table's regexes scan across the whole
    document rather than per-page."""
    try:
        doc = extract_pdf(pdf_bytes)
    except PdfExtractionError as exc:
        raise SchemaMismatchError(f"PDF text extraction failed: {exc}") from exc
    return "\n".join(page.text for page in doc.pages)


def _drop_duplicate_bulletins(result: ParseResult) -> None:
    """The same bulletin can be supplied twice (e.g. a single PDF and a merged compilation that
    contains it). Identical rows are kept once; rows that disagree are both rejected, because
    neither can be preferred without a person deciding."""
    by_key: dict[tuple[object, ...], list[ObservationRecord]] = {}
    for obs in result.observations:
        by_key.setdefault(obs.natural_key, []).append(obs)
    kept: list[ObservationRecord] = []
    for key, group in by_key.items():
        values = {(o.value_numeric, o.data_status, o.quality_flags) for o in group}
        if len(values) == 1:
            kept.append(group[0])
            result.rows_duplicate_identical += len(group) - 1
        else:
            result.rejections.append(
                RowRejection(
                    0,
                    "conflicting_duplicate",
                    f"{group[0].source_record_id}: copies disagree "
                    f"({sorted(str(o.value_numeric) for o in group)}); "
                    f"sources: {sorted({o.source_url for o in group})}",
                )
            )
    result.observations = kept


def _last_modified(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        stamp = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


def _week_dates(year: int, week: int) -> tuple[date, date]:
    # IDSR bulletins use ISO-style week numbering in their own title line (verified against the
    # real Week 26, 2026 bulletin: Monday-start). Unlike CDC's MMWR weeks, NIH's own title gives
    # us the year directly per table, so no cross-year rollover ambiguity to resolve here.
    start = date.fromisocalendar(year, week, 1)
    return start, start + timedelta(days=6)


def _to_observation(total: BulletinTotal, *, source_url: str, by_province) -> ObservationRecord:
    start, end = _week_dates(total.year, total.week)
    flags = list(total.flags)
    value = total.sum_of_reporting
    data_status = "reported" if value is not None else "missing"
    metadata: dict[str, object] = {
        "disease_label_as_printed": by_province[0].disease_label if by_province else None,
        "reporting_provinces": list(total.reporting_provinces),
        "non_reporting_provinces": list(total.non_reporting_provinces),
        "printed_total": str(total.printed_total) if total.printed_total is not None else None,
        "province_counts": {
            p.province: (str(p.value) if p.value is not None else None) for p in by_province
        },
    }
    return ObservationRecord(
        country_code=COUNTRY_CODE,
        disease=total.disease,
        indicator="suspected_cases_reported",
        # IDSR syndromic/case-based reporting: no lab confirmation, no denominator. Does not fit
        # clinical_surveillance (a rate) or laboratory_* (lab results), so "other" is honest here
        # rather than forcing it into a category it is not (see module docstring and
        # app.datasets.nih_table's own module docstring).
        indicator_type="other",
        surveillance_stream="undefined",
        reporting_period_start=start,
        reporting_period_end=end,
        value_numeric=value,
        numerator=value,
        denominator=None,
        unit="count",
        data_status=data_status,
        quality_flags=tuple(flags),
        source_record_id=f"nih_bulletin:{total.year}-W{total.week:02d}:{total.disease}",
        source_url=source_url,
        metadata=metadata,
    )


class NihBulletinConnector(SourceConnector):
    slug = "pk_nih_weekly_bulletin"
    parser_version = PARSER_VERSION

    def __init__(
        self,
        *,
        data_dir: Path | str | None = None,
        listing_url: str = BULLETIN_PAGE,
        max_bulletins: int = DEFAULT_MAX_BULLETINS,
        retry_policy: RetryPolicy | None = None,
        max_bytes: int = 50 * 1024 * 1024,
        timeout_seconds: float = 120.0,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        if max_bulletins < 1:
            raise ValueError("max_bulletins must be >= 1")
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._listing_url = listing_url
        self._max_bulletins = max_bulletins
        self._retry = retry_policy or RetryPolicy()
        self._max_bytes = max_bytes
        self._timeout = timeout_seconds
        self._clock = clock

    @property
    def source_url(self) -> str:
        return BULLETIN_PAGE

    def query_parameters(self, request: IngestRequest) -> dict[str, object]:
        if self._data_dir is not None:
            return {"source": "nih_bulletin_local_pdfs", "data_dir": str(self._data_dir)}
        return {
            "source": "nih_bulletin_listing",
            "listing": self._listing_url,
            "max_bulletins": self._max_bulletins,
            "backfill_since_year": request.since_year if request.triggered_by == "backfill" else None,
        }

    async def fetch(self, request: IngestRequest, fetcher: HttpFetcher) -> Snapshot:
        if self._data_dir is None:
            return await self._fetch_remote(request, fetcher)
        return self._fetch_local()

    def _select(self, links: list[BulletinLink], request: IngestRequest) -> list[BulletinLink]:
        if request.triggered_by == "backfill":
            # A backfill takes every listed bulletin (optionally from a year on), not just the
            # newest few. Still one request at a time, so the load on NIH stays small.
            return [x for x in links if request.since_year is None or x.year >= request.since_year]
        return links[: self._max_bulletins]

    async def _fetch_remote(self, request: IngestRequest, fetcher: HttpFetcher) -> Snapshot:
        listing = await fetch_with_retries(
            fetcher,
            self._listing_url,
            policy=self._retry,
            max_bytes=_MAX_LISTING_BYTES,
            timeout_seconds=self._timeout,
        )
        links = find_bulletin_links(listing.body.decode("utf-8", "replace"), listing.url)
        if not links:
            raise SnapshotValidationError(
                "No 'IDSRS Week NN Bulletin (YYYY)' links found on the NIH weekly-bulletin page; "
                "the page layout may have changed. Nothing was ingested."
            )
        selected = self._select(links, request)
        if not selected:
            raise SnapshotValidationError("No listed NIH bulletins fall in the requested years.")

        parts: list[bytes] = []
        published: list[datetime] = []
        for link in selected:
            result = await fetch_with_retries(
                fetcher,
                link.url,
                policy=self._retry,
                max_bytes=self._max_bytes,
                timeout_seconds=self._timeout,
            )
            if not result.body.startswith(b"%PDF"):
                raise SnapshotValidationError(
                    f"NIH Week {link.week} ({link.year}) bulletin download is not a PDF."
                )
            parts.append(_pack(link.url, result.body))
            if stamp := _last_modified(result.headers.get("last-modified")):
                published.append(stamp)

        content = b"".join(parts)
        return Snapshot(
            url=self._listing_url,
            content=content,
            checksum="sha256:" + hashlib.sha256(content).hexdigest(),
            retrieved_at=self._clock(),
            content_type="application/octet-stream",
            source_published_at=max(published) if published else None,
        )

    def _fetch_local(self) -> Snapshot:
        assert self._data_dir is not None
        if not self._data_dir.is_dir():
            raise FetchError(
                f"{self._data_dir} does not exist. Download bulletin PDF(s) from "
                f"{BULLETIN_PAGE} and place them there."
            )
        pdfs = sorted(self._data_dir.glob("*.pdf"))
        if not pdfs:
            raise FetchError(
                f"No PDF files found in {self._data_dir}. Download bulletin PDF(s) from "
                f"{BULLETIN_PAGE} and place them there."
            )
        # Bundle every PDF's bytes, length-prefixed, into one deterministic blob so the snapshot
        # checksum changes exactly when the set of bulletins on disk changes.
        content = b"".join(_pack(path.name, path.read_bytes()) for path in pdfs)
        return Snapshot(
            url=self.source_url,
            content=content,
            checksum="sha256:" + hashlib.sha256(content).hexdigest(),
            retrieved_at=self._clock(),
            content_type="application/octet-stream",
            source_published_at=None,
        )

    def parse(self, snapshot: Snapshot, request: IngestRequest) -> ParseResult:
        pdfs: list[tuple[str, bytes]] = []
        offset = 0
        content = snapshot.content
        while offset < len(content):
            length = int.from_bytes(content[offset : offset + 8], "big")
            offset += 8
            nul = content.index(b"\x00", offset)
            name = content[offset:nul].decode()
            offset = nul + 1
            data = content[offset : offset + length]
            offset += length
            pdfs.append((name, data))

        result = ParseResult(columns=())
        extraction_errors: list[str] = []
        for name, data in pdfs:
            try:
                text = _pdftotext(data)
            except SchemaMismatchError as exc:
                result.warnings.append(f"[{name}] text extraction failed: {exc}")
                extraction_errors.append(str(exc))
                continue
            parse = parse_province_tables(text)
            result.rows_read += len(parse.totals)
            for week, reason in parse.rejected:
                result.rejections.append(
                    RowRejection(
                        week, reason, f"[{name}] Table 1 for week {week} not found/parseable"
                    )
                )
            by_key: dict[tuple[int, int, str], list] = {}
            for count in parse.counts:
                by_key.setdefault((count.year, count.week, count.disease), []).append(count)
            for total in parse.totals:
                by_province = by_key.get((total.year, total.week, total.disease), [])
                result.observations.append(
                    _to_observation(
                        total,
                        # Remote snapshots name each part by its real PDF URL; local ones by
                        # file name, which is only meaningful relative to the listing page.
                        source_url=(
                            name if name.startswith("https://") else f"{BULLETIN_PAGE}#{name}"
                        ),
                        by_province=by_province,
                    )
                )
        _drop_duplicate_bulletins(result)
        if pdfs and len(extraction_errors) == len(pdfs):
            # Report the real cause (e.g. "pdfinfo is not installed"), not a misleading
            # "table not found" for PDFs that were never read.
            raise SchemaMismatchError(
                f"Could not extract text from any of the {len(pdfs)} bulletin PDF(s): "
                f"{extraction_errors[0]}"
            )
        if not result.observations and not result.rejections:
            raise SchemaMismatchError(
                "No Table 1 (province-wise suspected cases) found in any supplied PDF. This "
                "connector only parses that table; narrative bulletins (e.g. seasonal alert "
                "issues) belong in the RAG document pipeline (app.rag), not here."
            )
        return result
