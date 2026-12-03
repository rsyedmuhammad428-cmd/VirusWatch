"""Freeze the PUBLIC observations into a versioned, checksummed snapshot for experiments.

    python research/scripts/snapshot.py [--out research/data/snapshots]

Reads through the database role `anon`, so row-level security guarantees that restricted
sources (pk_nih_weekly_bulletin, permission pending) cannot enter the snapshot. Read-only: the
database is never written. Every experiment then runs on the frozen CSV, never on live data.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.db import Database  # noqa: E402

QUERY = """
select o.id::text                         as observation_id,
       s.slug                             as source,
       s.name                             as source_name,
       s.access_level                     as source_access,
       s.license_name                     as source_licence,
       s.licence_review_status            as source_licence_review,
       g.country_code                     as country_code,
       g.admin_level                      as geographic_level,
       o.disease                          as disease,
       o.pathogen                         as pathogen,
       o.indicator                        as indicator,
       o.surveillance_stream              as stream,
       o.unit                             as unit,
       o.reporting_period_start           as period_start,
       o.reporting_period_end             as period_end,
       o.value_numeric                    as value,
       o.numerator                        as numerator,
       o.denominator                      as denominator,
       o.data_status                      as data_status,
       array_to_string(o.quality_flags, ';') as quality_flags,
       o.retrieved_at                     as retrieved_at,
       o.source_url                       as source_url
  from public.observations o
  join public.data_sources s on s.id = o.data_source_id
  join public.geographies g on g.id = o.geography_id
 order by s.slug, g.country_code, o.disease, o.pathogen nulls first, o.indicator,
          o.surveillance_stream, o.reporting_period_start
"""
FIELDS = [
    "observation_id", "source", "source_name", "source_access", "source_licence",
    "source_licence_review", "country_code", "geographic_level", "disease", "pathogen",
    "indicator", "stream", "unit", "period_start", "period_end", "value", "numerator",
    "denominator", "data_status", "quality_flags", "retrieved_at", "source_url",
]


def _git() -> dict[str, object]:
    def run(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()

    return {"commit": run("rev-parse", "HEAD"), "uncommitted_changes": bool(run("status", "--porcelain"))}


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "research" / "data" / "snapshots")
    args = parser.parse_args()

    db = Database(get_settings().supabase_db_url.get_secret_value(), pool_size=1)
    try:
        async with db.session("anon", read_only=True) as conn:
            rows = (await conn.execute(text(QUERY))).mappings().all()
            db_now = (await conn.execute(text("select now()"))).scalar_one()
    finally:
        await db.dispose()

    if any(r["source_access"] != "public" for r in rows):
        raise SystemExit("Refusing to snapshot: a non-public row was returned to role anon.")

    stamp = db_now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    folder = args.out / f"public_{stamp}"
    folder.mkdir(parents=True, exist_ok=False)
    data_path = folder / "observations.csv"
    with data_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for r in rows:
            writer.writerow({k: ("" if r[k] is None else str(r[k])) for k in FIELDS})
    digest = hashlib.sha256(data_path.read_bytes()).hexdigest()

    summary: dict[str, dict[str, object]] = {}
    for r in rows:
        s = summary.setdefault(
            r["source"],
            {"name": r["source_name"], "licence": r["source_licence"],
             "licence_review_status": r["source_licence_review"], "rows": 0,
             "countries": set(), "first_period_start": None, "last_period_end": None,
             "retrieved_min": None, "retrieved_max": None},
        )
        s["rows"] += 1
        s["countries"].add(r["country_code"])
        for key, value, pick in (("first_period_start", r["period_start"], min),
                                 ("last_period_end", r["period_end"], max),
                                 ("retrieved_min", r["retrieved_at"], min),
                                 ("retrieved_max", r["retrieved_at"], max)):
            s[key] = value if s[key] is None else pick(s[key], value)
    manifest = {
        "snapshot_id": f"public_{stamp}",
        "created_at_db_time": db_now.isoformat(),
        "created_at_local": datetime.now(UTC).isoformat(),
        "file": "observations.csv",
        "sha256": digest,
        "rows": len(rows),
        "database_role": "anon (row-level security: public sources only)",
        "excluded": "pk_nih_weekly_bulletin (restricted; NIH permission pending) - excluded by RLS",
        "query": QUERY.strip(),
        "sources": {
            k: {**v, "countries": sorted(v["countries"]),
                **{f: (v[f].isoformat() if v[f] is not None else None)
                   for f in ("first_period_start", "last_period_end", "retrieved_min", "retrieved_max")}}
            for k, v in summary.items()
        },
        "redistribution": (
            "WHO FluNet rows: WHO dataset terms (use/display for public-health purposes with "
            "attribution; modification needs WHO written authorization) - do not publish this "
            "file without WHO confirmation. CDC FluView rows: U.S. Government work."
        ),
        "software": {"python": platform.python_version(), "git": _git()},
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in ("snapshot_id", "rows", "sha256")}, indent=2))
    print(json.dumps(manifest["sources"], indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
