"""NIH bulletin connector, remote mode: listing-page discovery and PDF download (no network)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.ingestion.connectors import fetch_mode, get_connector
from app.ingestion.connectors.cdc_fluview import CdcFluViewConnector
from app.ingestion.connectors.nih_bulletin import (
    BULLETIN_PAGE,
    NihBulletinConnector,
    find_bulletin_links,
)
from app.ingestion.errors import FetchError, SnapshotValidationError
from app.ingestion.http import HttpResult, RetryPolicy
from app.ingestion.models import IngestRequest
from tests.ingestion.fakes import FakeFetcher

REQUEST = IngestRequest(countries=frozenset({"PAK"}), since_year=2025)
NO_RETRY = RetryPolicy(max_attempts=1)

# Shape copied from the real page (2026-11-13): single-quoted attributes, spaces in file names,
# irregular names, a cache-busting query string.
LISTING = """
<ul class="list-pdf">
  <li><a href='/wp-content/uploads/2026/11/Weekly Report-42-2026.pdf?v=44'
         title='Download IDSRS Week 42 Bulletin (2026)' target="_blank"> Week 42</a></li>
  <li><a href='/wp-content/uploads/2026/10/IDSRS Weekly Report-41-2026-NA.pdf?v=44'
         title='Download IDSRS Week 41 Bulletin (2026)' target="_blank"> Week 41</a></li>
  <li><a title="Download IDSRS Week 40 Bulletin (2026)"
         href="/wp-content/uploads/2026/10/IDSRS Weekly Report-40-2026-NG (2).pdf">Week 40</a></li>
  <li><a href='/wp-content/uploads/2025/12/Weekly_Report-50-2025.pdf'
         title='Download IDSRS Week 50 Bulletin (2025)'>Week 50</a></li>
  <li><a href='/wp-content/uploads/2024/01/Weekly_Report-01-2024.pdf'
         title='Download IDSRS Week 01 Bulletin (2024)'>Week 01</a></li>
  <li><a href='https://evil.example/fake.pdf'
         title='Download IDSRS Week 43 Bulletin (2026)'>Not NIH</a></li>
  <li><a href='/phb/saal' title='Saal'>Other link</a></li>
  <li><a href='/wp-content/uploads/2026/11/dup-42.pdf'
         title='Download IDSRS Week 42 Bulletin (2026)'>Duplicate week</a></li>
</ul>
"""


def run(coro):
    return asyncio.run(coro)


def page(body: str) -> HttpResult:
    return HttpResult(200, {"content-type": "text/html"}, body.encode(), BULLETIN_PAGE)


def pdf(tag: bytes, **headers: str) -> HttpResult:
    return HttpResult(
        200, {"content-type": "application/pdf", **headers}, b"%PDF-1.7 " + tag, "https://x"
    )


class TestFindBulletinLinks:
    def test_reads_week_and_year_from_nih_titles_newest_first(self):
        links = find_bulletin_links(LISTING, BULLETIN_PAGE)
        assert [(x.year, x.week) for x in links] == [
            (2026, 42),
            (2026, 41),
            (2026, 40),
            (2025, 50),
            (2024, 1),
        ]

    def test_urls_are_absolute_encoded_and_without_cache_buster(self):
        first, _, third, *_ = find_bulletin_links(LISTING, BULLETIN_PAGE)
        assert first.url == (
            "https://www.nih.org.pk/wp-content/uploads/2026/11/Weekly%20Report-42-2026.pdf"
        )
        assert third.url.endswith("IDSRS%20Weekly%20Report-40-2026-NG%20(2).pdf")

    def test_never_follows_links_off_the_nih_site(self):
        assert all("evil" not in x.url for x in find_bulletin_links(LISTING, BULLETIN_PAGE))

    def test_first_link_wins_for_a_duplicated_week(self):
        assert "dup-42" not in find_bulletin_links(LISTING, BULLETIN_PAGE)[0].url

    def test_page_without_bulletins(self):
        assert find_bulletin_links("<html><a href='/x.pdf'>x</a></html>", BULLETIN_PAGE) == []


class TestRemoteFetch:
    def connector(self, **kw) -> NihBulletinConnector:
        return NihBulletinConnector(
            retry_policy=NO_RETRY, clock=lambda: datetime(2026, 11, 13, tzinfo=UTC), **kw
        )

    def test_downloads_only_the_newest_bulletins(self):
        fetcher = FakeFetcher(
            page(LISTING),
            pdf(b"w42", **{"last-modified": "Tue, 10 Nov 2026 08:00:00 GMT"}),
            pdf(b"w41", **{"last-modified": "Tue, 03 Nov 2026 08:00:00 GMT"}),
        )
        snap = run(self.connector(max_bulletins=2).fetch(REQUEST, fetcher))

        urls = [c["url"] for c in fetcher.calls]
        assert urls[0] == BULLETIN_PAGE
        assert len(urls) == 3
        assert "Report-42-2026" in urls[1] and "Report-41-2026" in urls[2]
        assert snap.source_published_at == datetime(2026, 11, 10, 8, tzinfo=UTC)
        assert snap.retrieved_at == datetime(2026, 11, 13, tzinfo=UTC)
        # each part is named by its real URL so observations cite the exact PDF
        assert b"https://www.nih.org.pk/wp-content/uploads/2026/11/" in snap.content

    def test_same_bulletins_give_the_same_checksum(self):
        def snap():
            fetcher = FakeFetcher(page(LISTING), pdf(b"w42"))
            return run(self.connector(max_bulletins=1).fetch(REQUEST, fetcher))

        assert snap().checksum == snap().checksum

    def test_new_bulletin_changes_the_checksum(self):
        first = run(
            self.connector(max_bulletins=1).fetch(REQUEST, FakeFetcher(page(LISTING), pdf(b"a")))
        )
        second = run(
            self.connector(max_bulletins=1).fetch(REQUEST, FakeFetcher(page(LISTING), pdf(b"b")))
        )
        assert first.checksum != second.checksum

    def test_layout_change_fails_loudly(self):
        fetcher = FakeFetcher(page("<html><body>Redesigned</body></html>"))
        with pytest.raises(SnapshotValidationError, match="layout may have changed"):
            run(self.connector().fetch(REQUEST, fetcher))

    def test_html_error_page_instead_of_pdf_is_rejected(self):
        not_pdf = HttpResult(200, {"content-type": "text/html"}, b"<html>oops", "https://x")
        fetcher = FakeFetcher(page(LISTING), not_pdf)
        with pytest.raises(SnapshotValidationError, match="not a PDF"):
            run(self.connector(max_bulletins=1).fetch(REQUEST, fetcher))

    def test_unreachable_listing_is_a_fetch_error(self):
        fetcher = FakeFetcher(HttpResult(503, {}, b"", BULLETIN_PAGE))
        with pytest.raises(FetchError):
            run(self.connector().fetch(REQUEST, fetcher))

    def test_backfill_takes_every_bulletin_since_the_requested_year(self):
        backfill = IngestRequest(
            countries=frozenset({"PAK"}), since_year=2025, triggered_by="backfill"
        )
        fetcher = FakeFetcher(page(LISTING), pdf(b"x"))
        run(self.connector(max_bulletins=1).fetch(backfill, fetcher))
        assert len(fetcher.calls) == 1 + 4  # listing + 2026 w42/41/40 + 2025 w50, not 2024

    def test_remote_and_local_modes_have_different_signatures(self, tmp_path):
        remote = self.connector().signature(REQUEST)
        local = NihBulletinConnector(data_dir=tmp_path).signature(REQUEST)
        assert remote != local


class TestRegistry:
    def test_fetch_modes(self):
        assert fetch_mode("who_flunet") == "remote"
        assert fetch_mode("pk_nih_weekly_bulletin") == "remote"
        assert fetch_mode("cdc_fluview") == "local_files"
        assert fetch_mode("cdc_nwss") is None

    def test_shared_http_settings_do_not_break_connectors_that_ignore_them(self):
        # The CLI and scheduler pass these to every connector; this used to raise TypeError.
        kwargs = {"retry_policy": NO_RETRY, "max_bytes": 10, "timeout_seconds": 5.0}
        assert isinstance(get_connector("cdc_fluview", **kwargs), CdcFluViewConnector)
        assert isinstance(get_connector("pk_nih_weekly_bulletin", **kwargs), NihBulletinConnector)


class TestParseErrors:
    def test_reports_extraction_failure_instead_of_missing_table(self, monkeypatch):
        from app.ingestion.connectors import nih_bulletin
        from app.ingestion.errors import SchemaMismatchError
        from app.ingestion.models import Snapshot

        def no_poppler(_data: bytes) -> str:
            raise SchemaMismatchError("PDF text extraction failed: pdfinfo is not installed")

        monkeypatch.setattr(nih_bulletin, "_pdftotext", no_poppler)
        content = nih_bulletin._pack("https://www.nih.org.pk/a.pdf", b"%PDF-1.7 a")
        snap = Snapshot(
            url=BULLETIN_PAGE,
            content=content,
            checksum="sha256:x",
            retrieved_at=datetime(2026, 11, 13, tzinfo=UTC),
            content_type="application/octet-stream",
            source_published_at=None,
        )
        with pytest.raises(SchemaMismatchError, match="pdfinfo is not installed"):
            NihBulletinConnector().parse(snap, REQUEST)


class TestDuplicateBulletins:
    TABLE = """Public Health Bulletin - Pakistan, Week 26, 2026
 Table 1: Province/Area wise distribution of most frequently reported suspected cases during Week 26, Pakistan.
  Diseases      AJK   Balochistan   GB   ICT   KP   Punjab   Sindh   Total
  Malaria        NR         1,000    0     0  500       NR   2,000   3,500
  Dengue         NR            10    0     0    5       NR      20      35
 Page | 5
"""

    def parse(self, monkeypatch, texts):
        from app.ingestion.connectors import nih_bulletin
        from app.ingestion.models import Snapshot

        it = iter(texts)
        monkeypatch.setattr(nih_bulletin, "_pdftotext", lambda _data: next(it))
        content = b"".join(
            nih_bulletin._pack(f"file{i}.pdf", b"%PDF-1.7 " + bytes([i])) for i in range(len(texts))
        )
        snap = Snapshot(BULLETIN_PAGE, content, "sha256:x", datetime(2026, 11, 13, tzinfo=UTC),
                        "application/octet-stream", None)
        return NihBulletinConnector().parse(snap, REQUEST)

    def test_identical_copies_of_a_bulletin_are_kept_once(self, monkeypatch):
        result = self.parse(monkeypatch, [self.TABLE, self.TABLE])
        assert len(result.observations) == 2
        assert result.rows_duplicate_identical == 2
        assert result.rejections == []

    def test_conflicting_copies_are_rejected_not_guessed(self, monkeypatch):
        changed = self.TABLE.replace("20      35", "21      36")
        result = self.parse(monkeypatch, [self.TABLE, changed])
        assert [o.disease for o in result.observations] == ["malaria"]
        assert [r.reason for r in result.rejections] == ["conflicting_duplicate"]
