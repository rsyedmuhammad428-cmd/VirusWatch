# VirusWatch final audit and fixes (2026-11-14)

Scope: the prompt "Final Remaining Fixes and Full System Verification". Every item below is marked
**Fixed + verified**, **Fixed, not live-verified** (code + tests, but not exercised end to end),
**Needs your decision/approval**, or **Recommendation** (not implemented). Nothing was committed
or pushed. No data was deleted. No migration was applied to the live database.

## 1. Critical: secrets in Git history (needs your action)

- Local commit `f435380` ("Add sanitized environment example") contains **real** values in
  `.env.example`: `SUPABASE_SERVICE_ROLE_KEY`, the Postgres password inside `SUPABASE_DB_URL`,
  `GEMINI_API_KEY`, `RESEND_API_KEY` and the Supabase publishable key. The working-tree
  `.env.example` additionally still held the Resend key in a pasted Python snippet.
- `origin/main` on GitHub (`5447f06`) is a commit this clone does not have, so whether `f435380`
  was pushed **cannot be determined from here**. Treat every key above as exposed.
- **Fixed:** the working-tree `.env.example` now contains placeholders only (stray script removed,
  project-specific URLs replaced).
- **You must:** rotate the Supabase service-role key, the database password, the Gemini key and
  the Resend key (and the Resend webhook secret if it was ever real). Rotation is the only
  reliable fix: `Frontend/AGENTS.md` says the repo is synced to Lovable and history must not be
  rewritten, so I did not rewrite it. If `f435380` was never pushed, you may instead drop it
  locally before your next push (your decision).

## 2. AI Research Assistant

Root causes found by probing the live assistant (`POST /api/v1/ai/ask`):

| Problem | Cause | Status |
|---|---|---|
| "How has influenza in Pakistan changed over the last few weeks?" answered with generic background, ignoring 2,752 stored rows | Intent keywords lacked change/weeks/etc.; question routed to "guidance" | Fixed + verified live |
| Weekly trends impossible | Evidence = newest 20 rows; one FluNet country-week is ~16 rows (5 subtypes x 2 streams x 3 indicators), so ~1 week of mixed subtypes | Fixed + verified live: series-aware selection, last 8 weeks of the requested/core series |
| Subtype labels unclear | `pathogen` was not carried into the evidence, so H3N2, H1N1pdm09, B and the total were indistinguishable | Fixed + verified live |
| Positives / tests / positivity / sentinel / missing conflated | No definitions in the prompt | Fixed: plain-language series labels, a definitions block, "NOT REPORTED (missing; not zero)" |
| Model asked not to compute changes, so trends could not be explained | Rule 12 | Fixed: week-over-week and window comparisons computed in code (`app/ai/indicators.py`), shown as "How it changed" facts, quotable by the model and accepted by the number verifier |
| Answers truncated mid-sentence, then rejected | Gemini 3 "thinking" used ~750-850 of the 1,024 output tokens; `MAX_TOKENS` finish not checked | Fixed + verified: budget 4,096, `MAX_TOKENS` is now an error, never shown |
| Correct answers rejected | Model writes grouped markers `[S7, S8]`; verifier only knew `[S7][S8]` | Fixed + verified: normalised before verification and display |
| "Compare with the United States" follow-up dropped Pakistan | Follow-up replaced the country | Fixed + tested: explicit multi-country comparison scope, fetched per country |
| Polio question answered with unrelated influenza rows | Disease not in the scope vocabulary | Fixed + tested: 18 more diseases recognised |
| CDC public-health / clinical lab questions got FluNet rows (manuscript E4, A2/A3) | No indicator or source matching | Fixed + tested |
| Prevention advice | Must come from approved guidance | Prompt requires `[D#]` support; disease-scoped questions now also search documents. **The document store is empty (0 documents)**, so today the assistant says it holds no reviewed guidance and links WHO pages; the existing, fenced "general background" mode (no numbers, labelled AI-written) remains for questions with no data at all |
| LLM failures invisible | No logging | Fixed: `llm_attempt_failed` warnings |

Live verification (2026-11-14): the trend, subtype and Pakistan-vs-US questions each produced a
**verified** answer on the first attempt, explaining the latest week, the week-over-week change,
what positivity/positives/tests mean, subtypes as parts of totals, and staleness. Later calls hit
**Gemini HTTP 429 (quota exhausted)** on this key; the assistant then correctly fell back to
showing verified data only. `WORKFLOW_VERSION` is now `ai-workflow-2` (the research E4 run used
`ai-workflow-1`).

## 3. Frontend

| Item | Status |
|---|---|
| Surveillance: admins could never see authorised NIH rows (route always ran as `anon`) | Fixed + verified: `/api/v1/surveillance/*` use `viewer_conn`. RLS checked live: anon 0, plain user 0, admin 990 (admin role inserted inside a rolled-back transaction) |
| CSV export only the visible 20 rows | Fixed + verified live: server export of the complete filtered dataset (2,752 rows), table sort honoured, cap 50,000 with truncation warning, attribution columns, formula-injection guard |
| Free-text filters | Fixed: disease, geography, indicator and source are dropdowns built from the series the caller may see |
| Error messages always "Request failed with status N" | Fixed: client reads the backend error envelope |
| Admin UI never recognised admins (`user_roles` has no client grants) | Fixed: role checked via `GET /api/v1/me` |
| Administration page was placeholders | Fixed, not live-verified as admin (no admin account exists): document catalog, processing jobs, review/approve/reject, ingestion run history with errors, fetch-now |
| Notification preferences was a stub | Fixed, not live-verified (needs sign-in): full form against the existing backend endpoint |
| Signup display name never saved | Fixed (client copies it on first sign-in; tested). Migration `20261114000015` written, **not applied** |
| Settings save reported success even if no row changed | Fixed |
| Dashboard counted a disabled source as delayed | Fixed + verified: paused sources listed separately |
| Reports download could open non-http URLs | Fixed |
| Assistant facts panel: 40 rows | Collapsed to the latest 6, trends shown first |

Pages behind sign-in (Dashboard, Disease, Geography, Reports, Notifications, Data Sources,
Settings, Administration) were **not clicked through in a browser**: that needs your credentials.
Every endpoint they call was exercised live with the expected status (200; 401 without token;
404 for an unknown disease), the production build succeeds and the type-check is clean.

## 4. Backend, database, ingestion

- **Performance (fixed + measured):** pages took 4.6-12 s. Queries run in 3-9 ms on the server;
  the time was round trips to the Sydney pooler (~0.3 s each), ~14 per request. One-statement
  `BEGIN READ ONLY`, a single combined `set_config(...)` for timeout/claims/role, and prepared
  statement caching on session-mode connections halved it (diseases 6.5 s -> 2.5 s). Role switch,
  read-only enforcement and RLS were re-verified live after the change.
- **Restricted metadata:** `/api/sources` listed every NIH disease to anonymous visitors; coverage
  lists of restricted sources are now admin-only (row count and period stay visible).
- **NIH parser (fixed):** Git Bash puts xpdf's `pdftotext` 4.00 before Poppler on PATH; the real
  Week 26 bulletin then yields 1 row instead of 30, silently. Extraction now refuses a non-Poppler
  `pdftotext` with a clear error. Run the backend with Poppler first on PATH.
- **Scheduler / refresh / duplicates (verified):** scheduler starts and re-checks every 300 s;
  unchanged downloads are skipped; 0 duplicate observations by natural key; 0 stuck runs; dry runs
  excluded from the activity feed; backfills now labelled "Backfill".
- **Admin API (new):** `docs/api_admin.md`. Only catalog URLs can be ingested; new documents
  are `pending`; a document from the host of a restricted source cannot be approved (it would
  reach public AI answers).

## 5. Security

- Every public table has RLS; `anon`/`authenticated` have no table-level write grants; two
  SECURITY DEFINER functions (`is_admin`, `handle_new_user`) reviewed. JWT verification uses an
  algorithm allow-list, audience and issuer checks.
- No secret value appears in the frontend build output. `.env` and `Frontend/.env` are untracked.
- See section 1 for the exposed keys.

## 6. Research validation

- Snapshot SHA-256 matches the manifest; 2,752 rows, WHO FluNet + CDC FluView only (no NIH).
- `research/results/tables.md` regenerates byte-identically from the saved results.
- Every number in the abstract was traced to a results file. `r = 0.99999` is not in any saved
  file (the CSV rounds to 1.0); recomputed from the snapshot it is 0.9999909, so the claim holds.
- Limitations are documented in the manuscript: incomplete AI evaluation (quota, human review
  pending, no approved documents), no independent outbreak labels (E3b), no revision history,
  WHO redistribution terms.
- **Reproducibility (verified):** E0-E3 were re-run from scratch on the pinned snapshot in a
  separate copy of the repository; every `rows.csv`, `summary.csv` and `source_overlap.csv` is
  byte-identical to the committed results. E4 (AI) was not re-run: it needs Gemini quota, and the
  assistant has changed since (`ai-workflow-2`), so a re-run would evaluate a different system.

## Tests executed (final)

| Suite | Result |
|---|---|
| Backend `pytest` (Poppler first on PATH) | 1,116 passed, 0 failed, 146 skipped (need a disposable Postgres; Docker not running) |
| Frontend `vitest` | 27 passed (8 files) |
| Frontend `tsc --noEmit` | clean |
| Frontend `vite build` | succeeds |
| Research `tests/research` | 13 passed |
| Live: endpoints, export, RLS, session security, AI questions | as described above |
| Not run | `ruff` (not installed), DB-migration tests, browser click-through of signed-in pages, `verify_references.py` (external calls) |

## Needs your decision or approval

1. Rotate the exposed keys (section 1); decide what to do with local commit `f435380`.
2. Apply migration `20261114000015_profile_name_from_signup.sql` (replaces one trigger function;
   backfill fills only NULL names).
3. Grant the admin role to an account (`insert into public.user_roles (user_id, role) ...`): no
   admin exists, so the Administration page and NIH access cannot be used yet.
4. Export licensing: exports exclude restricted sources for everyone; `allow_public_export` is false
   for every source but is not enforced. Enforcing it would disable all exports today.
5. Process and approve guidance documents (Administration page) so prevention advice can be
   cited. Each approval is a content decision.
6. Gemini quota: the key hits HTTP 429; consider a paid tier or `GEMINI_FALLBACK_MODELS`.
7. Deploy the backend in the database's region (ap-southeast-2) to remove most remaining latency.
8. Remove `uvicorn-local.log` from Git tracking (`git rm --cached`) and ignore `*.log`.

## Addendum: influenza prevention questions (later the same day)

**Failure (reproduced live):** "How to protect themselves for influenza?" returned
`insufficient_evidence`. Root cause: the approved-document store is empty, so guidance questions
depended entirely on Gemini text; the configured model (`gemini-3.6-flash`) was over quota (429),
no fallback model was configured, quota errors were retried on the same model, and document search
itself needed a Gemini embedding call. With no surveillance rows either, nothing remained.

**Fix:**
- `app/ai/guidance.py` + `app/ai/guidance_data/influenza.json`: 13 passages from the WHO
  influenza fact sheet (28 Feb 2025), copied verbatim and checked word for word by
  `scripts/build_guidance.py` (URL, retrieval time and page SHA-256 recorded). CDC pages (block
  automated download) and the Pakistan NIH Dec 2025 influenza advisory (restricted; scanned PDF)
  are cited as links only, never quoted.
- Guidance topics (prevention, spread, children, what to do when sick, symptoms, vaccination,
  high-risk) are detected by rules; retrieval needs no embedding, model or surveillance data.
- When no verified model answer is available, the answer quotes the passages with `[D#]`
  citations (`answer_mode = "official_guidance"`). With Gemini available, its answer is verified
  against the same passages.
- Gemini: a quota 429 now moves to the next model at once and skips the exhausted model for
  Gemini's `retryDelay` (default 60 s, max 300 s); if every model is over quota the call fails
  immediately. `GEMINI_FALLBACK_MODELS=gemini-3.1-flash-lite,gemini-3-flash-preview` added to
  `.env` (both verified working by `scripts/check_gemini_models.py`). Low thinking now applies to
  every Gemini 3 model name (`gemini-3-flash-preview` previously hit MAX_TOKENS).
- Frontend: new answer label; answers keep their line breaks.

**Tests:** `tests/ai/test_influenza_guidance.py` (14) failed before the fix (13 of 14) and pass
after; 4 new resilience tests; full backend 1,135 passed, 0 failed; frontend 27 passed.
`WORKFLOW_VERSION = ai-workflow-3`.
