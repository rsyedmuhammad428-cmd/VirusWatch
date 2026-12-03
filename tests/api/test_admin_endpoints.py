"""Administration API (app/api/v1/admin.py): admin gate, stages, review rules, licence guard."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi.testclient import TestClient

from app.api.deps import get_db, require_admin, require_user
from app.api.v1 import admin
from app.config import Settings
from app.core.auth import AuthenticatedUser
from app.core.errors import AppError
from app.main import create_app

ADMIN_ID = UUID("00000000-0000-0000-0000-0000000000ad")
DOC_ID = "11111111-1111-1111-1111-111111111111"


class _Result:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> _Result:
        return self

    def all(self) -> list[dict[str, Any]]:
        return self._rows

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def scalar_one(self) -> Any:
        return next(iter(self._rows[0].values()))


class FakeDb:
    """Answers each statement by a marker in its SQL; records every write."""

    def __init__(self, answers: dict[str, list[dict[str, Any]]]) -> None:
        self.answers = answers
        self.writes: list[tuple[str, dict[str, Any]]] = []

    @asynccontextmanager
    async def session(self, *args: Any, **kwargs: Any):
        db = self

        class Conn:
            async def execute(self, statement: Any, params: dict[str, Any] | None = None):
                sql = str(statement)
                if sql.lstrip().startswith(("update", "insert")):
                    db.writes.append((sql, params or {}))
                for marker, rows in db.answers.items():
                    if marker in sql:
                        return _Result(rows)
                return _Result([])

        yield Conn()


def make_client(
    answers: dict[str, list[dict[str, Any]]], *, is_admin: bool = True, **settings: Any
):
    app = create_app(Settings(environment="test", supabase_db_url="", **settings))
    db = FakeDb(answers)
    app.dependency_overrides[get_db] = lambda: db
    user = AuthenticatedUser(
        id=ADMIN_ID, email="a@example.org", role="authenticated", is_anonymous=False, claims={}
    )
    app.dependency_overrides[require_user] = lambda: user
    if is_admin:
        app.dependency_overrides[require_admin] = lambda: user
    else:

        def _deny() -> AuthenticatedUser:
            raise AppError(403, "forbidden", "Administrator access required.")

        app.dependency_overrides[require_admin] = _deny
    return TestClient(app), db


def doc_row(**overrides: Any) -> dict[str, Any]:
    row = {
        "id": DOC_ID,
        "title": "Dengue",
        "publisher": "World Health Organization",
        "source_url": "https://www.emro.who.int/health-topics/dengue/index.html",
        "document_type": "fact_sheet",
        "authority_level": "official",
        "country_code": None,
        "disease": "dengue",
        "review_status": "pending",
        "retrieved_at": datetime(2026, 11, 14, tzinfo=UTC),
        "updated_at": datetime(2026, 11, 14, tzinfo=UTC),
        "chunk_count": 3,
    }
    row.update(overrides)
    return row


RESTRICTED = {"from public.data_sources where access_level": [
    {"slug": "pk_nih_weekly_bulletin", "source_url": "https://www.nih.org.pk/phb/weekly-bulletin"}
]}


class TestStages:
    def test_stage_comes_only_from_recorded_state(self):
        assert admin.document_stage("pending", 3) == "requires_review"
        assert admin.document_stage("approved", 3) == "indexed"
        assert admin.document_stage("approved", 0) == "approved_without_chunks"
        assert admin.document_stage("rejected", 3) == "rejected"
        assert admin.document_stage("superseded", 3) == "superseded"

    def test_restricted_host_match_ignores_www_and_paths(self):
        restricted = [("pk_nih_weekly_bulletin", "https://www.nih.org.pk/phb/weekly-bulletin")]
        assert admin.restricted_by("https://nih.org.pk/x.pdf", restricted) == "pk_nih_weekly_bulletin"
        assert admin.restricted_by("https://www.who.int/x", restricted) is None


class TestGate:
    def test_every_route_refuses_non_admins(self):
        client, db = make_client({}, is_admin=False)
        for method, path in [
            ("get", "/api/v1/admin/documents"),
            ("get", "/api/v1/admin/documents/catalog"),
            ("get", "/api/v1/admin/jobs"),
            ("get", "/api/v1/admin/ingestion-runs"),
        ]:
            assert getattr(client, method)(path).status_code == 403
        assert client.post("/api/v1/admin/documents/ingest", json={}).status_code == 403
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "approved"})
        assert r.status_code == 403
        assert db.writes == []


class TestDocuments:
    def test_lists_documents_with_stage_and_licence_flag(self):
        nih = doc_row(id="d2", source_url="https://www.nih.org.pk/phb/bulletin.pdf")
        client, _ = make_client({"from public.documents d": [doc_row(), nih], **RESTRICTED})
        body = client.get("/api/v1/admin/documents").json()
        assert [d["stage"] for d in body] == ["requires_review", "requires_review"]
        assert body[0]["restricted_source"] is None
        assert body[1]["restricted_source"] == "pk_nih_weekly_bulletin"

    def test_catalog_marks_ingested_entries(self):
        client, _ = make_client({"from public.documents d": [doc_row(review_status="approved")]})
        body = client.get("/api/v1/admin/documents/catalog").json()
        by_slug = {c["slug"]: c for c in body}
        assert by_slug["who_dengue_fact_sheet"]["stage"] == "indexed"
        assert by_slug["cdc_malaria_prevention"]["stage"] == "not_ingested"


class TestReview:
    def test_approves_a_pending_document(self):
        client, db = make_client({"where d.id = cast": [doc_row()], **RESTRICTED})
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "approved"})
        assert r.status_code == 200
        assert r.json()["stage"] == "indexed"
        assert db.writes[-1][1] == {"document_id": DOC_ID, "review_status": "approved"}

    def test_refuses_to_approve_content_from_a_restricted_publisher(self):
        nih = doc_row(source_url="https://www.nih.org.pk/phb/bulletin.pdf")
        client, db = make_client({"where d.id = cast": [nih], **RESTRICTED})
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "approved"})
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "restricted_source"
        assert db.writes == []

    def test_rejecting_a_restricted_document_is_allowed(self):
        nih = doc_row(source_url="https://www.nih.org.pk/phb/bulletin.pdf")
        client, db = make_client({"where d.id = cast": [nih], **RESTRICTED})
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "rejected"})
        assert r.status_code == 200
        assert len(db.writes) == 1

    def test_superseded_and_empty_documents_cannot_be_approved(self):
        client, _ = make_client({"where d.id = cast": [doc_row(review_status="superseded")]})
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "approved"})
        assert r.json()["error"]["code"] == "superseded"
        client, _ = make_client({"where d.id = cast": [doc_row(chunk_count=0)]})
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "approved"})
        assert r.json()["error"]["code"] == "no_chunks"

    def test_unknown_document_and_invalid_decision(self):
        client, _ = make_client({})
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "approved"})
        assert r.status_code == 404
        r = client.post(f"/api/v1/admin/documents/{DOC_ID}/review", json={"decision": "superseded"})
        assert r.status_code == 422


class TestIngest:
    def test_unknown_catalog_filter_is_404(self):
        client, db = make_client({})
        r = client.post("/api/v1/admin/documents/ingest", json={"source": "no-such-thing"})
        assert r.status_code == 404
        assert db.writes == []

    def test_refuses_without_embedding_configuration(self):
        client, db = make_client({}, gemini_api_key="", gemini_embedding_model="")
        r = client.post("/api/v1/admin/documents/ingest", json={"source": "cdc"})
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "embeddings_not_configured"
        assert db.writes == []
