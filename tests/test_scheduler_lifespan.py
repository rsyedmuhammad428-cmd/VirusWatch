"""The API starts the ingestion scheduler by default when a database is configured."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

UNREACHABLE = "postgresql+asyncpg://u:p@127.0.0.1:1/none"  # nothing listens on port 1


def _scheduler_running(client: TestClient) -> bool:
    async def probe() -> bool:
        return any(t.get_name() == "ingestion-scheduler" for t in asyncio.all_tasks())

    return client.portal.call(probe)


def test_scheduler_starts_by_default_and_stops_on_shutdown():
    assert Settings().model_fields["ingestion_scheduler_enabled"].default is True
    settings = Settings(environment="test", supabase_db_url=UNREACHABLE)
    with TestClient(create_app(settings)) as client:
        assert _scheduler_running(client)
    # leaving the context ran the shutdown: the task was cancelled without hanging


def test_scheduler_can_be_switched_off():
    settings = Settings(
        environment="test", supabase_db_url=UNREACHABLE, ingestion_scheduler_enabled=False
    )
    with TestClient(create_app(settings)) as client:
        assert not _scheduler_running(client)


def test_no_scheduler_without_a_database():
    with TestClient(create_app(Settings(environment="test", supabase_db_url=""))) as client:
        assert not _scheduler_running(client)
