# VirusWatch backend

## Current project progress (verified 2026-11-11)

This section describes the application as it is currently wired and running. It supersedes older
statements below that say the API has never been started. The local FastAPI API is reachable at
`http://localhost:8002`; the frontend is served at `http://localhost:8081`.

### Executive summary

- **Frontend ↔ API network connection: working locally.** The Settings page was pointed at
  `http://localhost:8002` and its connection test now reports Connected.
- **Database/schema readiness: working at verification time.** `GET /ready` returned HTTP 200
  with `database: ok` and `schema: ok`. This proves the service can reach the configured database
  and required schema; it does **not** prove surveillance observations have been loaded.
- **Live database inventory checked 2026-11-11.** The database-backed endpoints returned 5
  registered sources (0 enabled), 0 successful source runs, 0 observations, 0 observation-backed
  geographies, and 0 latest surveillance series. The source rows are metadata, not imported data.
- **Data shown in most frontend pages: not live database data.** The browser calls the FastAPI
  server, but its `/api/...` compatibility endpoints return hard-coded in-memory example records
  from `app/api/frontend_api.py`. They do not query Supabase and restart to their original values
  when the API process restarts. Surveillance Explorer has since been wired to the versioned,
  database-backed observations API; the other pages below still use compatibility responses.
- **Data files are present, but are not automatically injected.** The `data/` folder and
  `data/provenance/manifest.json` contain supplied datasets and documents. The migrations seed
  reference metadata only; migration `20261029000007_seed_reference_data.sql` explicitly inserts
  no surveillance observations. Data must be explicitly ingested into the database before the
  database-backed surveillance endpoints can return it.
- The repository currently has 16 local data artifacts and 42 manifest dataset entries. The
  manifest marks 36 entries' licences as unverified, 3 as open, and 3 with no licence stated.
  Local files and test fixtures are not database rows; the synthetic FluNet fixture is test-only.
- **Automatic source updates (added 2026-11-13).** Sources with a downloadable official endpoint
  are checked on a schedule (WHO FluNet CSV and the NIH weekly-bulletin PDFs, every 12 hours) by
  the scheduler in `app/ingestion/scheduler.py`; admins can also trigger a refresh. This is
  periodic surveillance data (weekly), **not a live feed**: pages show each source's latest
  *reporting period* and its last/next fetch. See "Automatic source updates" below.

**Update 2026-11-13:** every `/api/*` compatibility route now reads the database (no in-memory
or demo data remains; without a database they return 503). The demo `/api/ai/ask` and
`/api/ai/ask/stream` routes, which returned invented figures, were removed; the assistant uses
`/api/v1/ai/ask`. Notification preferences are served only by `/api/v1/me/notifications*`.

### Page-by-page connection and data status

| Frontend page | Current request/data path | What appears and why it is limited | Live/automatic? |
|---|---|---|---|
| Overview / Dashboard (`/dashboard`) | `/api/summary`, `/api/freshness`, `/api/activity`, `/api/diseases`, `/api/diseases/{slug}/series` | Database-backed (2026-11-13): counts over stored observations, freshness judged on reporting periods, activity from `ingestion_runs`, the trend shows one real stored series. | Database: yes. Scheduled fetching: yes. |
| Surveillance Explorer (`/surveillance`) | `/api/v1/surveillance/observations` | Now reads the database-backed, RLS-protected API. Filters/search, pagination, sorting, CSV export, null values, and source/retrieval provenance use the returned database rows. On 2026-11-11 the endpoint returned HTTP 200 with zero rows, so the correct page result is an empty state; no observations have been verified as ingested. Disease and indicator filter inputs use canonical database IDs. | Database API: yes. Live feed: no; ingestion remains manual. |
| Disease Explorer (`/diseases`) | `/api/diseases` | Only diseases with stored observations (29 on 2026-11-13), with sources, countries and period range taken from the data. Category is not recorded, so it is null. | Database: yes. |
| Disease detail (`/diseases/{slug}`) | `/api/series`, `/api/series/points`, `/api/anomalies`, `/api/reports` | Series explorer: pick one stored series (source x geography x disease x pathogen x indicator x stream x unit), date range, gaps kept, unit/source/coverage/freshness/limitations shown. No sub-national comparison (none stored). | Database: yes. |
| Geographic Explorer (`/geography`) | `/api/geographies`, `/api/series` | Region picker + series explorer for that geography. Only national-level data is stored, so no province/district filters or maps are offered. (Fixed 2026-11-13: the page used to draw different sources and streams as one line.) | Database: yes. |
| Trends & Anomalies (`/anomalies`) | `/api/anomalies`, `/api/series`, `/api/heatmap`, `/api/completeness` | Flagged analysis results with 26-week history of the same series; like-for-like heatmap with latest-period bar comparison; reporting completeness per series and NIH per-province reporting (admins only). | Database: yes. |
| AI Research Assistant (`/assistant`) | `/api/v1/ai/ask`, `/api/v1/ai/chart` | Answer mode: database + approved-document evidence with citation checks. Chart mode (AI Chart Intelligence): deterministic interpretation, real stored series only, computed explanation, citations, limitations. Both run as `anon`: restricted (NIH) data is never used. | Database: yes. |
| Data Sources (`/data-sources`) | `/api/sources`, `POST /api/v1/sources/{slug}/refresh` | Database-backed since 2026-11-13: every registered source with its reporting frequency, latest reporting period, record count, last successful fetch, last check, next scheduled check and freshness (judged on the reporting period). Admins get a "Fetch latest now" button. | Database: yes. Scheduled fetching: yes (FluNet, NIH). |
| Reports (`/reports`) | `/api/reports` | Approved documents from the `documents` table. The table is empty on 2026-11-13, so the page shows an empty state. | Database: yes. Documents: none ingested yet. |
| Notifications (`/notifications`) | `/api/notifications` (sign-in required) | The signed-in user's `notification_history` rows (RLS-scoped). Preferences use `/api/v1/me/notifications*`. No notifications exist on 2026-11-13. | Database: yes. |
| Settings (`/settings`) | `/health` check; browser local storage for the API URL; profile/auth via Supabase | The connection badge proves only that the FastAPI process answers `/health`. It does not run `/ready` or verify that all page endpoints use database data. API URL is overridden by browser local storage before the build-time `VITE_API_BASE_URL`. | Health check: yes. Periodic backend data refresh: no. |
| Administration (`/admin`) | Supabase Auth and `user_roles` table; no admin API actions | The admin-role check is a real Supabase query. Document upload, ingestion trigger and processing queue are UI placeholders; actions are disabled or report that backend endpoints are pending. | Role check: live Supabase query. Admin operations: not implemented in UI. |

### Why this happens: two API layers currently coexist

1. The frontend mostly calls the unversioned compatibility API in `app/api/frontend_api.py`:
   `/api/summary`, `/api/observations`, `/api/anomalies`, and similar paths. These functions return
   Python module-level constants and do not read from the database. Surveillance Explorer is the
   current exception: it calls `/api/v1/surveillance/observations`. Some other data, including
   disease time series and the AI SSE response, is generated from fixed example values.
2. A database-backed API is also implemented under `/api/v1/`: for example,
   `/api/v1/surveillance/observations`, `/api/v1/surveillance/geographies`,
   `/api/v1/surveillance/trends`, `/api/v1/surveillance/alerts`, `/api/v1/sources`, and
   `/api/v1/ai/ask`. These use SQL repositories/RLS and can only show records actually stored in the
   database. Surveillance Explorer and the AI Research Assistant now use database-backed routes;
   most other pages are not wired to them yet.
3. The real ingestion/analysis pipeline is callable through `python -m app.cli ingest ...` and
   `python -m app.cli analyze`, but the repository does not automatically schedule those commands.
   Sources are seeded disabled. The supplied CDC/NIH local files and other files in `data/` do not
   become observations until the appropriate connector successfully imports them.

This is why the backend can be “Connected” and `/ready` can say the database/schema are healthy,
while most pages still show sparse, inaccurate-looking, or artificial charts. Surveillance Explorer
now reads the actual database, but currently shows no rows because no observations are loaded there.

### What must change for production-like data

1. Replace the hard-coded responses in `app/api/frontend_api.py` with adapters to the database-backed
   services, or update each frontend page to use the versioned `/api/v1/...` endpoints. Keep one
   canonical data contract so example values cannot be confused with operational data.
2. Ingest only datasets with verified source, geography, indicator, time period and permissions;
   confirm database row counts and provenance after ingestion. Do not treat the current Sindh example
   point or example anomalies as epidemiological facts.
3. Run analysis after ingestion and show the stored analysis result plus its freshness/methodology.
   Add an actual scheduler/worker if automatic updates are required; document its cadence and failure
   monitoring.
4. Point dashboard, disease details, geography, anomalies, data sources, reports and notifications
   at database-backed endpoints. Make AI streaming use the same retrieval workflow as `/api/v1/ai/ask`
   so its visible retrieval steps/citations describe real retrieval.
5. Add frontend/backend integration verification against a non-empty database and distinguish
   `/health` (process responds) from `/ready` (database and schema ready) in Settings.

The rest of this README describes the backend architecture and intended database-backed pipeline.
Some prior phase/status notes below were written before the current local runtime was available;
the verified integration details above take precedence where they conflict.

AI-assisted infectious-disease **surveillance information** platform (Pakistan first, comparable with the US).
It reports surveillance indicators and flags statistical anomalies. It does **not** diagnose people, measure
airborne viruses, or confirm outbreaks because a number went up.

> **Historical build note:** Phases 1–7 of 9 and the verification table in [Status](#status) describe an earlier
> sandbox snapshot. That snapshot could not start FastAPI. The current local API and database readiness were verified
> on 2026-11-11; see [Current project progress](#current-project-progress-verified-2026-11-11) for the current
> frontend wiring, demo-data limitation, and runtime checks. A running server still does not mean its pages use live
> database records.

## File structure

```
viruswatch/
├── README.md                  this file
├── requirements.txt           runtime packages
├── requirements-dev.txt       runtime + pytest + ruff
├── pyproject.toml             project metadata, same dependencies, pytest/ruff config
├── .env.example               every environment variable, placeholders only
├── .gitignore  .dockerignore
├── Dockerfile                 non-root image running the API via the app factory
├── .github/workflows/ci.yml   CI: ruff + pytest, and DB tests on Postgres+pgvector
│
├── app/                       the FastAPI backend
│   ├── main.py                create_app(): middleware order, CORS, routers
│   ├── config.py              Settings (env vars); rejects wildcard CORS, validates production
│   ├── core/
│   │   ├── auth.py            Supabase JWT verification (ES256/RS256 via JWKS, HS256 legacy)
│   │   ├── errors.py          AppError + uniform {"error": {...}} responses
│   │   ├── middleware.py      request id + access log; request-size limit
│   │   └── logging_config.py  structlog JSON logging with secret redaction
│   ├── cli.py                 `python -m app.cli ingest|sources` (exit codes 0 ok, 1 failed, 2 partial, 3 busy)
│   ├── db/session.py          async engine; anon / authenticated / service sessions (RLS-aware)
│   ├── analysis/              Phase 4: deterministic statistics (no DB, no AI)
│   │   ├── stats.py           median, MAD, robust scale, Theil-Sen, Mann-Kendall
│   │   ├── engine.py          freshness, rolling mean, trend, baselines, anomaly screening
│   │   ├── models.py          config + thresholds, Point, AnalysisResult, METHODOLOGY_VERSION
│   │   ├── loading.py service.py   rows -> series; run all series and store results
│   │   └── sql.py sql_repository.py serialization.py ports.py errors.py
│   ├── surveillance/          Phase 4: read side of the API
│   │   ├── queries.py         SQL for the endpoints (bound parameters only)
│   │   ├── service.py         response builders + safety rules (comparisons, staleness, alerts)
│   │   └── schemas.py         response models (numbers serialise as JSON numbers)
│   ├── ingestion/             Phase 3: WHO FluNet ingestion (ports & adapters, no framework needed to test)
│   │   ├── connectors/        base.py, flunet.py (fetch + checksum), flunet_parser.py (CSV -> observations)
│   │   ├── runner.py          run bookkeeping, status rules, change detection, reject-fraction gate
│   │   ├── ports.py           Repository and HttpFetcher protocols
│   │   ├── sql.py             every SQL statement (bound parameters only)
│   │   ├── sql_repository.py  SQLAlchemy implementation of the repository
│   │   ├── httpx_fetcher.py   httpx implementation of the fetcher (retries, size cap)
│   │   └── models.py errors.py countries.py http.py serialization.py
│   └── api/
│       ├── deps.py            auth + DB dependencies (require_user, require_admin, ...)
│       ├── health.py          GET /health, GET /ready
│       └── v1/                me.py, surveillance.py, sources.py, common.py
│
├── supabase/migrations/       database schema (apply with the Supabase CLI), in order:
│   ├── ..0001_extensions_and_helpers.sql   pgvector, updated_at trigger
│   ├── ..0002_core_surveillance.sql        sources, runs, geographies, observations, revisions, analyses
│   ├── ..0003_rag_and_ops.sql              documents, chunks (vector 768), feedback, evaluations, job runs
│   ├── ..0004_users_and_notifications.sql  roles, profiles, notification prefs/history, email events
│   ├── ..0005_rls_and_grants.sql           RLS on every table + least-privilege grants
│   ├── ..0006_functions_and_views.sql      match_document_chunks(), source_freshness view
│   ├── ..0007_seed_reference_data.sql      4 disabled sources + PK/US country rows (no observations)
│   ├── ..0008_flunet_ingestion_support.sql surveillance_stream in the natural key, indexes, FluNet metadata
│   └── ..0009_analysis_stream_and_indexes.sql  analysis results become stream-aware; read-path index
│
├── scripts/test_db.sh         apply migrations to a disposable Postgres and run the SQL checks
└── tests/
    ├── conftest.py  test_config.py  test_auth.py  test_health_and_errors.py
    ├── analysis/              statistics (hand-checked), engine rules, loading, service, CLI
    ├── surveillance/          response builders: geography notes, staleness, alerts, comparisons
    ├── ingestion/             parser, connector, runner, CLI, serialization
    ├── test_sql_contract.py   repositories pass exactly the parameters their SQL declares
    ├── test_router_sql_contract.py   same check for the API routers
    ├── fixtures/flunet/       SYNTHETIC fixture (not real WHO data), its README, WHO field dictionary
    └── db/ bootstrap.sql  checks.sql (RLS/constraint assertions)  no_pgvector.sed
        psql_harness.py  helpers.py  conftest.py   (run real SQL through psql, optionally as role anon)
        test_ingestion_sql.py  test_analysis_sql.py  test_surveillance_sql.py   (on a real Postgres)
docs/                          methodology_analysis.md  api_surveillance.md  source_notes_cdc_fluview.md  samples/
```

## Required software and packages

System: **Python 3.12+**, **PostgreSQL client (`psql`)** for the DB tests, the **Supabase CLI** to push migrations,
and optionally Docker. Python packages (`requirements.txt`):

| Package | Used for |
|---|---|
| fastapi, uvicorn[standard] | web framework and server |
| pydantic, pydantic-settings | request/response models, env-var settings |
| sqlalchemy[asyncio], asyncpg | async PostgreSQL access (Core, no ORM models) |
| PyJWT[crypto] | verifying Supabase access tokens (includes `cryptography`) |
| structlog | structured JSON logs |
| httpx | HTTP client for source connectors, Gemini, Resend |
| pandas | data processing for ingestion/analysis |
| google-genai | Gemini LLM + embeddings provider (Phase 5) |
| langchain-core | `Embeddings`/`VectorStoreRetriever`-compatible adapters over the RAG pipeline (Phase 5, promprt2.txt) |
| langgraph | optional `StateGraph` wrapper around the AI workflow (Phase 5, promprt2.txt) |

Dev only (`requirements-dev.txt`): pytest, ruff. `pdftotext` (poppler-utils) is required at runtime for PDF
document extraction (`app/rag/extract.py`); not a pip package.

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt        # or: pip install -e ".[dev]"
cp .env.example .env            # fill in placeholders; never commit .env
pytest -q
uvicorn app.main:create_app --factory --reload
# http://127.0.0.1:8000/health   /ready   /docs   /openapi.json
```

`/ready` returns 503 until `SUPABASE_DB_URL` is set **and** the migrations are applied. That is intentional.

## Database

Migrations live in `supabase/migrations/` (timestamped, Supabase CLI format). Alembic is deliberately not used:
Supabase migrations are the only schema source, so there is no second history to drift.

```bash
supabase init                      # once; creates supabase/config.toml, leaves migrations alone
supabase link --project-ref <ref>
supabase db push                   # hosted project
# or locally: supabase start && supabase db reset
```

Grant the first admin (SQL editor; admin status is never read from a token or request body):

```sql
insert into public.user_roles (user_id, role) values ('<auth.users id>', 'admin');
```

### Database tests (no Supabase needed)

```bash
# Any disposable Postgres 15+ with pgvector; the database must be empty.
scripts/test_db.sh "host=localhost port=5432 user=postgres password=postgres dbname=viruswatch_test"
# Postgres without pgvector: NO_PGVECTOR=1 scripts/test_db.sh "..."   (see tests/db/no_pgvector.sed)
```

The ingestion SQL tests need only the `psql` client and a superuser connection to a disposable server:

```bash
TEST_PG_ADMIN_CONN="host=localhost port=5432 user=postgres password=postgres" pytest tests/db -q
# add NO_PGVECTOR=1 for a server without pgvector; the tests skip when the variable is unset
```

CI runs both against `pgvector/pgvector:pg16` (`.github/workflows/ci.yml`).

## WHO FluNet ingestion (Phase 3)

```bash
python -m app.cli sources                                   # what is configured, enabled, last run
python -m app.cli ingest --source who_flunet --dry-run      # real download + real upsert, rolled back
python -m app.cli ingest --source who_flunet --countries PAK,USA --since-year 2023
python -m app.cli ingest --source who_flunet --backfill     # all years (large download)
```

Flags: `--force` (ignore unchanged-data check), `--scheduled` (marks the trigger), `--raw-dir DIR`
(keep the downloaded file), `--json` (machine-readable summary). Defaults come from the
`INGESTION_*` variables in `.env.example`; the default window is the previous and current ISO year.

**What is stored.** Per country, ISO week (Monday-Sunday) and surveillance stream (sentinel,
non-sentinel, not-defined, kept as separate series): `specimens_processed`, `influenza_positive_count`
(total, A, B and subtypes when reported) and `influenza_positivity`.

**Methodology rules (tested).**
- A blank source cell is *missing*, never zero. A source that later blanks a value makes it `missing`.
- Positivity = positives / (positives + negatives) x 100, 4 decimals, flagged `derived_by_viruswatch`,
  with numerator and denominator kept. Zero tests gives *missing*, not 0%. Small denominators (<10) and
  a denominator that differs from specimens processed are flagged.
- Rows are validated one by one; rejected rows are counted by reason. If more than
  `INGESTION_MAX_REJECT_FRACTION` (default 0.2) of in-scope rows are rejected, the run fails and
  nothing is stored.
- Re-loading identical data changes nothing. A changed value is updated in place, marked `revised`,
  and the previous value is kept in `observation_revisions`.
- Run status: succeeded, partial, failed, skipped_unchanged, skipped_disabled, skipped_already_running.
  Only one live run per source; runs abandoned for more than 6 hours are failed automatically.

**First real run checklist.** (1) Run `--dry-run` and read the header/row-count report. (2) Confirm the
WHO data licence yourself; it is unverified and `allow_public_export` is deliberately unset. (3) Only then
enable the source (`update public.data_sources set enabled = true ...`) and set `terms_verified_at`.

## Automatic source updates

Each source's acquisition mode follows from what the publisher actually offers (checked 2026-11-13):

| Source | Publisher releases | How VirusWatch gets it | Checked |
|---|---|---|---|
| `who_flunet` | weekly | CSV from WHO's FLUMART OData endpoint | every 12 h |
| `pk_nih_weekly_bulletin` | weekly | newest bulletin PDFs linked from the NIH weekly-bulletin page | every 12 h |
| `cdc_fluview` | weekly | files downloaded by a person (CDC's download endpoint returned HTTP 404) | manual |
| `cdc_nwss` | weekly | no connector yet (per-sample data needs a national aggregation method) | none |
| `pk_kp_idsr_district_panel` | static | one-off research panel | none |

**Running the scheduler** (pick one; they are interchangeable and safe to combine because a due
source is claimed atomically before it is fetched):

```bash
INGESTION_SCHEDULER_ENABLED=true            # API process checks every INGESTION_SCHEDULER_TICK_SECONDS
python -m app.cli scheduler                 # or: a dedicated long-running worker
python -m app.cli ingest-due                # or: one pass, from cron / a CI schedule
```

**Manual refresh:** `POST /api/v1/sources/{slug}/refresh` (admin; 202, or 409 while one runs), the
"Fetch latest now" button on the Data Sources page, or `python -m app.cli ingest --source <slug>`.

**Guarantees.** Unchanged downloads are recognised by checksum and recorded as "checked, no new
data". Observations are upserted on their natural key, so re-fetching never duplicates rows; a
changed value becomes a revision. Timeouts, network errors, HTTP 429 and 5xx are retried within a
run (honouring `Retry-After`); a failed run stores nothing, and the next check backs off
(15 min, 30 min, 1 h ... up to the normal interval). A check that is more than 30 minutes overdue is
flagged in the API (`next_fetch_overdue`) so a stopped scheduler is visible.

**Freshness** is judged on the newest reporting period held versus the publisher's cadence (weekly:
up to date within 14 days of the period end, delayed up to 28, stale beyond), never on the time of
the last download. `data_sources.next_fetch_at`, `consecutive_failures`, `fetch_interval_minutes`
and `reporting_frequency` (migration `20261113000012`) hold the schedule.

**Licence status (reviewed 2026-11-13, stored in `data_sources.licence_review_status`,
migration `20261113000013`).** Permission is **not** confirmed for any automatically fetched source:

- `who_flunet`: `restricted`. WHO's dataset terms (not Creative Commons) allow use, distribution and
  display for public health purposes with attribution, but any modification beyond style changes
  needs WHO's prior written authorization. VirusWatch derives positivity rates, so written
  confirmation from WHO is still needed. Note: `terms_verified_at` was already set on this row before
  the review (2026-11-12); it was not changed, but it conflicts with this finding.
- `pk_nih_weekly_bulletin`: `no_terms_found`. NIH publishes no licence or terms; reuse is neither
  permitted nor restricted. Written confirmation from NIH is needed before public redistribution.

`allow_public_export` stays false for every source.

**Container note:** NIH bulletins are PDFs; parsing needs `pdftotext`/`pdfinfo` (poppler-utils,
installed in the Dockerfile). Without them NIH runs fail with "pdfinfo is not installed" and
nothing is stored.

## Source access control (migration `20261113000014`)

`data_sources.access_level` is `public` or `restricted`. RLS on `observations` shows restricted
sources only to administrators (`public.is_admin()`); visitors (`anon`) and signed-in
non-admins never see them. `pk_nih_weekly_bulletin` is restricted until NIH's written
permission is recorded. Consequences: NIH data appears only to admins in the series explorer,
heatmap and completeness views; CSV export (`/api/observations/export`) and both AI endpoints run
as `anon`, so NIH data is never exported or used in AI answers, even for admins. Source status
metadata (record counts, last fetch) stays visible on the Data Sources page with a "Restricted"
badge. To lift the restriction: `update public.data_sources set access_level = 'public' where
slug = 'pk_nih_weekly_bulletin';` after permission is confirmed.

## Security model

- **RLS enabled on every table.** Client roles (`anon`, `authenticated`) start with no privileges; migration 0005 grants only what is listed.
- **Public data** (sources, geographies, observations, approved analyses, approved documents) is readable by everyone.
  Analyses awaiting/failing review and unapproved documents are not.
- **User data** (profiles, notification preferences/history): a user reads only their own rows. Notification tables are
  read-only for clients; writes go through this API, which validates consent and email ownership. Clients may update only
  presentational profile columns.
- **Operational tables** (ingestion runs, jobs, evaluations, webhook events, roles) have RLS and *no* client policies.
- **Defence in depth in the API:** user endpoints run in a transaction with `SET LOCAL ROLE authenticated` and the verified
  JWT claims, so Postgres itself enforces isolation even if a query forgot a `WHERE user_id = …`. Public endpoints use role `anon`, read-only.
- **JWTs** are verified server-side: ES256/RS256 via the project JWKS, or HS256 with `SUPABASE_JWT_SECRET` (legacy projects).
  Algorithm allow-list, audience `authenticated`, issuer check, `exp`/`sub` required; anon/service-role/anonymous-user tokens are rejected.
- **Hardening to do before production:** create a dedicated least-privilege Postgres role for the API instead of `postgres`
  (it must be able to `SET ROLE anon, authenticated`), and keep `SUPABASE_SERVICE_ROLE_KEY` out of any browser bundle.

## Connecting the Lovable frontend

The browser needs only the project URL, the **anon** key, and this API's base URL. Never the service-role key.

```ts
const { data: { session } } = await supabase.auth.getSession();
const res = await fetch(`${import.meta.env.VITE_API_BASE_URL}/api/v1/me`, {
  headers: { Authorization: `Bearer ${session?.access_token}` },
});
```

Add every frontend origin you use (Lovable preview, published domain, custom domain) **explicitly** to `ALLOWED_ORIGINS`
(comma-separated). Wildcards are rejected at startup. Errors always look like
`{"error": {"code": "...", "message": "...", "request_id": "..."}}`.

## Design decisions worth knowing

- Missing data is `data_status = 'missing'` with NULL values; CHECK constraints stop it being stored as 0.
- Re-ingestion upserts on a natural key (`NULLS NOT DISTINCT`); changed values are kept in `observation_revisions` by trigger.
- Indicators carry an `indicator_type` (clinical, positivity, wastewater, …) so incompatible types are never compared silently.
- Population requires a year **and** a source; none are seeded. All sources are seeded **disabled** with unverified cadence/licence.
- Documents are retrievable only when `review_status = 'approved'`; `authority_level` separates official guidance from research.
- Notification history is unique on `(user_id, deduplication_key)` so retries cannot double-send.
- Embeddings are `vector(768)`; changing to a different dimension needs a new migration plus re-embedding.

## Analysis and surveillance API (Phase 4)

```bash
python -m app.cli analyze --dry-run          # compute and report, store nothing
python -m app.cli analyze                    # store results (idempotent; safe to re-run)
python -m app.cli analyze --as-of 2026-10-30 --json
```

Run `analyze` after each ingestion. It exits 0 even when it flags series: a statistical flag is not a
failure. Full method, thresholds and limitations: [docs/methodology_analysis.md](docs/methodology_analysis.md).
Endpoints, rules and samples: [docs/api_surveillance.md](docs/api_surveillance.md).

In short: only rate indicators with a denominator are analysed (positivity, not raw counts); blank
weeks are skipped, never zero; tiny samples and stale data can never raise an alert; a flag needs both
statistical and practical significance; the strongest status is `possible_anomaly`, which never means
an outbreak; cross-country comparison is side-by-side only, rates only, one sampling stream at a time.

Apply migration `20261029000009` before running `analyze` (`supabase db push`).

## Status

Verified means "actually executed in the build sandbox"; the sandbox had no PyPI access and could not reach who.int.

| Area | State |
|---|---|
| Migrations 0001-0009 | **Applied and tested** on PostgreSQL 16; `tests/db/checks.sql` passes (including 0009, and shown to fail when the key is wrong) |
| Ingestion SQL, analysis SQL, surveillance SQL (as roles `anon` / `service_role`) | **Tested on real PostgreSQL 16**: 66 tests in `tests/db/` |
| Statistics, analysis engine, loading, service, CLI parsing | **Tested**; engine checked by 15 deliberate breakages, all caught |
| Response builders (comparison refusals, live staleness, alert withholding, JSON shape) | **Tested**; checked by 14 deliberate breakages, all caught |
| FluNet parser, connector, runner, ingestion CLI | **Tested** with fakes for HTTP and the database |
| Routers (`/surveillance/*`, `/sources/*`) | **Written, never run**: FastAPI could not be installed. A static test proves each router passes exactly the parameters its SQL declares. |
| `SqlIngestionRepository`, `SqlAnalysisRepository`, `Database`, httpx fetcher | **Written, never run** (sqlalchemy/asyncpg/httpx not installable); the SQL they run is tested |
| Phase 1 FastAPI app and its tests | **Written, never run**. Run `pytest -q` first on a machine with the dependencies. |
| Whole suite in the sandbox | 872 passed, 4 skipped (pgvector-only cases, CI covers them) as of the Phase 8 report date; `test_auth.py`/`test_health_and_errors.py` (need `fastapi`/`structlog`) and `test_config.py` (needs `pydantic-settings`) could not be collected and were excluded; `ruff check` and `ruff format --check` clean |
| Real FluNet download | **Not verified** (who.int unreachable). The parser rejects a header that differs from the WHO dictionary. |
| Detection accuracy | **Not evaluated**: no real history ingested; thresholds are conventional, untuned |
| WHO data licence | **Unverified**; source seeded disabled, export flag unset |
| pgvector column / `match_document_chunks()` | **Written, not executed** locally; CI covers it |
| Supabase project, Gemini, Resend | Not connected: no credentials |
| Dataset provenance/validation (`app/datasets/`), NIH Table-1 parser | **Tested** on the real supplied files (see `docs/DATA_EXPANSION_REPORT.md`); now wired into `app.ingestion.connectors.nih_bulletin` (Phase 7) — see below |
| Email scheduling (`app/notifications/`: schedule, planner, dispatcher, Resend sender, Svix webhook, fail-closed `choose_sender` policy) | **Tested** with fakes and, for the SQL/migration, on real PostgreSQL 16; never run against a live Resend account. See `docs/PHASE6_REPORT.md` and `docs/SCHEDULING.md`. |
| `GET/PUT /api/v1/me/notifications*`, `POST /api/v1/me/notifications/test` | **Written, never run** (FastAPI not installable here); repository methods (`get_preferences`, `history`, `record_test_send`) tested against real PostgreSQL 16; static SQL-contract test confirms correct parameter wiring |
| RAG pipeline (`app/rag/`: catalog, extraction, chunking, pipeline, SQL repository) | **Tested** with fakes; PDF extraction (`pdftotext -layout`) tested against a real NIH bulletin PDF fixture; HTML extraction tested against synthetic HTML built around real WebFetch results (see `docs/PHASE5_REPORT.md`); `match_document_chunks()` retrieval SQL never run against a live pgvector database here (CI only, same as Phase 4) |
| AI workflow (`app/ai/`: workflow steps A-H, citation verification, Gemini provider, LangChain/LangGraph adapters) | **Tested** with fakes; never called the real Gemini API (no key, package not installed) — `AskService` degrades to an "insufficient evidence" answer when Gemini is unconfigured, which is itself the tested, exercised path |
| `POST /api/v1/ai/ask` | **Written, never run** (FastAPI not installable here); static test proves it passes exactly the parameters the AI service expects |
| CDC FluView connector (`app/ingestion/connectors/cdc_fluview*.py`), `app/ingestion/mmwr.py` | **Tested** end to end against the real ILINet.csv/ICL_NREVSS_*.csv you supplied; `fetch()` reads local files by design (CDC's real download endpoint is POST-only with an unconfirmed request schema — see `docs/PHASE7_REPORT.md` §2), never called live |
| NIH bulletin connector (`app/ingestion/connectors/nih_bulletin.py`) | **Tested** end to end against your real Week 26, 2026 bulletin PDF; province-level geography preserved in `metadata` only (schema has no sub-national field yet) |
| CDC NWSS (wastewater) | **Not implemented.** Real public Socrata endpoint identified and documented (`docs/source_notes_cdc_nwss.md`); no column schema could be verified from this sandbox, so no parser was written |
| Cross-source comparability guard (`tests/surveillance/test_cross_source_comparability.py`) | **Tested** against real parsed CDC/NIH data: new indicator slugs are excluded from cross-country comparison by default, CDC's two NREVSS lab types can't be pooled, NIH counts can't be compared as a rate, and each connector's country scoping is proven, not assumed |
| 8 newly attached datasets (Kaggle/OpenDengue dengue, Malaria Atlas Project, Project Tycho, a third-party KP district-week compilation, a research paper) | **Validated and cataloged** (`data/provenance/manifest.json`, `docs/DATASET_AUDIT_REPORT.md` §9) — licence, data class, coverage, known issues; **not ingested** as observations this phase |
| Phase 8 | Done: intelligent-agent enhancement (currently-flagged signal → disease-specific, cited protection guidance), malaria + measles RAG documents, endpoint docs + samples, `docs/FRONTEND_INTEGRATION.md`, route-auth-vs-docs test (`docs/PHASE8_REPORT.md`) |
| Phase 9 | **In progress.** Evaluation: E0-E3 done and reproducible (`research/`), E4 (AI) incomplete. Exports: full filtered CSV export done; research bulk export and `allow_public_export` enforcement pending. Deployment: per-client rate limiting added (`app/core/rate_limit.py`); hosting not set up yet |

## Roadmap

3 WHO FluNet (done) → 4 analysis engine + surveillance APIs (done) → data expansion + email
scheduling (done, see `docs/DATA_EXPANSION_REPORT.md`) → 5 RAG + Gemini (built and tested with
fakes; see `docs/PHASE5_REPORT.md` — never run against live Gemini/pgvector) →
6 Resend digests/alerts (done, see `docs/PHASE6_REPORT.md` and `docs/SCHEDULING.md`; live account
not connected) →
7 NIH + CDC additional data sources (done, see `docs/PHASE7_REPORT.md`; CDC FluView and NIH
bulletin connectors tested end to end against real files, CDC NWSS documented as a real source with
no connector yet) →
8 frontend integration (done) → 9 evaluation, exports, deployment (in progress, see Status).

The master spec (`Prompt.txt`) defines **9 phases** in total: 1 skeleton, 2 schema/RLS/auth,
3 WHO FluNet ingestion, 4 analysis + surveillance API, 5 RAG + Gemini, 6 Resend
notifications, 7 NIH + CDC connectors, 8 frontend integration docs, 9 evaluation/exports/deployment.
