# Administration API

Base path `/api/v1`. Every route requires a Supabase JWT **and** the `admin` role in
`public.user_roles`, re-checked on each request by `require_admin` (the client's own claim is
never trusted). Errors use the standard envelope `{"error": {"code", "message", "request_id"}}`.
Implementation: `app/api/v1/admin.py`. Used by the Administration page (`/admin`).

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /admin/documents/catalog` | admin | The explicit RAG document catalog and each entry's processing stage |
| `GET /admin/documents` | admin | Every stored document with review status, chunk count and stage |
| `POST /admin/documents/ingest` | admin | Start a background job that downloads, extracts, chunks and embeds catalog documents |
| `POST /admin/documents/{id}/review` | admin | Set a document to `approved`, `rejected` or back to `pending` |
| `GET /admin/jobs` | admin | Document-processing jobs from `public.job_runs` |
| `GET /admin/ingestion-runs` | admin | Recent ingestion runs of every data source, including error text |

## Processing stages

Only stages the database actually records are reported:

- Job (`job_runs.status`): `running`, `succeeded`, `failed`. Per-document results are in
  `details.results`. Download, extraction, chunking and embedding happen in one pipeline call and
  are **not** tracked as separate stages.
- Document: `requires_review` (pending), `indexed` (approved, chunks stored),
  `approved_without_chunks`, `rejected`, `superseded`; catalog entries never ingested are
  `not_ingested`.

## Rules enforced

- Only URLs in `app/rag/catalog.py` can be ingested. There is no arbitrary-URL or file-upload
  ingestion: adding a document means adding a reviewed catalog entry.
- New documents are stored as `pending`; the AI assistant can only retrieve `approved` ones (RLS).
- A document whose host is the host of a `restricted` data source (today: `nih.org.pk`) cannot be
  approved, because approved documents become public through AI answers. Record redistribution
  permission first (set that source's `access_level` to `public`).
- Superseded versions cannot be re-reviewed; a document with no chunks cannot be approved.
- One document job at a time (409 `job_in_progress`). Embedding needs `GEMINI_API_KEY` and
  `GEMINI_EMBEDDING_MODEL` (503 `embeddings_not_configured` otherwise).

Ingestion of surveillance data is triggered with `POST /sources/{slug}/refresh` (see
`docs/api_surveillance.md`); this page only adds the cross-source run history.
