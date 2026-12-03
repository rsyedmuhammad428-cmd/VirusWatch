"""Import NIH IDSRS weekly bulletins from PDFs already on disk (no download).

    python scripts/import_local_nih.py --dir <folder with PDFs>            # dry run (default)
    python scripts/import_local_nih.py --dir <folder with PDFs> --apply    # write to the database

Goes through the normal ingestion runner (run row in ingestion_runs, checksum, upsert on the
natural key, nothing persisted on failure; a dry run rolls back). Weeks already stored for this
source are compared value by value and then left untouched, so rows that already cite NIH's exact
PDF URL keep that provenance. The PDFs are only read, never modified. Needs pdftotext/pdfinfo.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.ingestion.connectors.nih_bulletin import NihBulletinConnector  # noqa: E402
from app.ingestion.models import IngestRequest, ParseResult, Snapshot  # noqa: E402
from app.ingestion.runner import RunnerConfig, run_ingestion  # noqa: E402
from app.ingestion.sql_repository import SqlIngestionRepository  # noqa: E402

STORED = """
select o.reporting_period_start as start, o.disease as disease, o.value_numeric as value
  from public.observations o
  join public.data_sources s on s.id = o.data_source_id
 where s.slug = 'pk_nih_weekly_bulletin'
"""


class SkipStoredWeeks(NihBulletinConnector):
    """Local-PDF connector that leaves already-stored reporting weeks untouched."""

    def __init__(self, *, stored: dict[tuple[object, str], object], **kw: object) -> None:
        super().__init__(**kw)
        self.stored = stored
        self.report: dict[str, object] = {}

    def parse(self, snapshot: Snapshot, request: IngestRequest) -> ParseResult:
        result = super().parse(snapshot, request)
        stored_weeks = {start for start, _ in self.stored}
        compared = Counter()
        kept = []
        for obs in result.observations:
            if obs.reporting_period_start not in stored_weeks:
                kept.append(obs)
                continue
            old = self.stored.get((obs.reporting_period_start, obs.disease), "absent")
            compared["same" if old == obs.value_numeric else "differs_or_absent"] += 1
            result.rows_out_of_scope += 1
        self.report = {
            "weeks_already_stored_skipped": sorted(
                {f"{d.isocalendar()[0]}-W{d.isocalendar()[1]:02d}" for d in stored_weeks
                 if any(o.reporting_period_start == d for o in result.observations)}
            ),
            "overlap_comparison": dict(compared),
            "identical_duplicates_dropped": result.rows_duplicate_identical,
        }
        result.observations = kept
        return result


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", required=True, type=Path, help="Folder containing the PDFs")
    parser.add_argument("--apply", action="store_true", help="Write (default: dry run)")
    args = parser.parse_args()

    settings = get_settings()
    db = Database(settings.supabase_db_url.get_secret_value(), pool_size=2)
    try:
        async with db.session(read_only=True) as conn:
            rows = (await conn.execute(text(STORED))).mappings().all()
        stored = {(r["start"], r["disease"]): r["value"] for r in rows}
        connector = SkipStoredWeeks(stored=stored, data_dir=args.dir)
        summary = await run_ingestion(
            connector,
            SqlIngestionRepository(db),
            None,  # local files: no HTTP
            IngestRequest(
                countries=frozenset({"PAK"}),
                since_year=None,
                dry_run=not args.apply,
                force=True,
                triggered_by="backfill",
            ),
            RunnerConfig(max_reject_fraction=settings.ingestion_max_reject_fraction),
        )
    finally:
        await db.dispose()
    print(json.dumps({**asdict(summary), **connector.report}, default=str, indent=2))
    return 0 if summary.status.value in ("succeeded", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
