# AI Research Assistant -- audit and improvement report

Scope: `POST /ai/ask` (app/ai, app/api/v1/ai.py) and `Frontend/src/routes/_authenticated/assistant.tsx`.

## Weaknesses found (before)

Software engineering
1. Greetings were handled by a single regex in the workflow; follow-ups had no conversation state, so "what about malaria?" was answered with no context.
2. Retrieval ignored the disease/country named in the question (newest rows of anything).
3. One generation attempt; failure of the embedding service failed the whole request.
4. Route, schema and logic were mixed in one file; the frontend sent only `{question}`.
5. Frontend attempted a streaming endpoint that does not exist, kept no history, showed citation titles only.

Scientific
1. Only citation *markers* were checked; numbers in model text were not verified against evidence.
2. Observed data, statistical flags and model interpretation were blended in one paragraph.
3. Missing values, stale periods, non-final status and reporting delay were not surfaced per item.
4. No provenance (publisher, licence, terms status, period, status) or reproducibility record.
5. Empty retrieval could be read as "zero cases".

## Changes

* Deterministic conversation layer (`conversation.py`, `scope.py`): turn classification, scope extraction, follow-up inheritance from user turns only, disclosed in `data_notes`.
* Evidence scoped to the resolved disease/country; embedding overlapped with DB reads, cached, and degraded gracefully on failure.
* Observed facts and screening flags rendered by code (`facts.py`), with per-item caveats; model text labelled "AI interpretation".
* Verification of markers **and numbers**; two bounded attempts with precise feedback; otherwise `data_only`.
* Provenance on every citation; `AnswerTrace` (prompt/evidence/question hashes, temperature 0).
* Evidence-aware follow-up suggestions (`followups.py`).
* Route split into `schemas.py`; all HTTP additions optional, so the connected frontend keeps working.
* Frontend: sends history, renders facts, labels, provenance, clickable (http/https only) citations, follow-up chips, notes, mode badge; pure mapping module with tests.

## Test results (actual)

* Backend: `pytest tests` (excluding 4 files that need FastAPI, which is not installable here): **978 passed, 4 skipped**; AI suite alone ~181 tests incl. 15 contract tests.
* Frontend: 5 unit tests for `aiMapping.ts` pass via a minimal harness; strict `tsc` passes on `aiMapping.ts`/`types.ts`. The React files were only syntax-checked: `node_modules` cannot be installed offline, so `vitest`, the full type-check and the UI were **not run**.
* `ruff check app`: clean. Two pre-existing E501 in `tests/ingestion/test_sql_contract.py` untouched.

## Remaining weaknesses / work

* No live run against Gemini, FastAPI or Supabase from this environment; the route and `service.py` were only compile-checked.
* Intent/scope tables are English-only keyword heuristics (Urdu not supported).
* Structured evidence = newest 20 rows per scope; no per-series latest/trend query. Only influenza positivity is comparable across countries.
* Streaming endpoint `/api/ai/ask/stream` does not exist (one failed request then fallback); no `/ai/feedback` endpoint (buttons stay disabled).
* The number check proves a number is present in the evidence, not that it is attached to the right quantity.
* No quantitative evaluation yet (retrieval recall, citation precision, faithfulness): Phase 9. A small gold set is the next step.
