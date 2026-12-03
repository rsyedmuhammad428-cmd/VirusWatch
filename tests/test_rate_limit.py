"""Per-client rate limiting: budgets, exemptions, proxy handling, error envelope."""

from __future__ import annotations

import pytest

from tests.conftest import make_settings

pytest.importorskip("fastapi")


def _client(**overrides):
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app(make_settings(**overrides)), raise_server_exceptions=False)


def test_general_limit_returns_429_with_envelope_and_retry_after():
    client = _client(rate_limit_per_minute=3)
    for _ in range(3):
        assert client.get("/nope").status_code == 404
    r = client.get("/nope", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    err = r.json()["error"]
    assert err["code"] == "rate_limited"
    assert err["request_id"] == r.headers["x-request-id"]
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_health_and_ready_are_never_limited():
    client = _client(rate_limit_per_minute=1)
    for _ in range(5):
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503  # no database configured


def test_ai_routes_have_their_own_stricter_budget():
    client = _client(rate_limit_per_minute=100, ai_rate_limit_per_minute=2)
    statuses = [client.post("/api/v1/ai/ask", json={}).status_code for _ in range(3)]
    assert statuses[-1] == 429 and 429 not in statuses[:2]
    assert client.get("/nope").status_code == 404  # general budget untouched


def test_disabled_limiter_allows_everything():
    client = _client(rate_limit_enabled=False, rate_limit_per_minute=1)
    assert all(client.get("/nope").status_code == 404 for _ in range(5))


def test_window_slides_and_clients_are_separate():
    from app.core.rate_limit import RateLimitMiddleware

    now = [0.0]
    rl = RateLimitMiddleware(None, general_per_minute=2, ai_per_minute=1, clock=lambda: now[0])
    assert rl.check("general", "a") is None
    assert rl.check("general", "a") is None
    assert rl.check("general", "a") == pytest.approx(60.0)
    assert rl.check("general", "b") is None  # other client unaffected
    now[0] = 60.5
    assert rl.check("general", "a") is None


def test_client_ip_uses_trusted_hop_of_forwarded_for():
    from app.core.rate_limit import RateLimitMiddleware

    scope = {"headers": [(b"x-forwarded-for", b"6.6.6.6, 203.0.113.9")], "client": ("10.0.0.1", 1)}
    assert RateLimitMiddleware(None, general_per_minute=1, ai_per_minute=1).client_ip(scope) == "10.0.0.1"
    trusted = RateLimitMiddleware(None, general_per_minute=1, ai_per_minute=1, trusted_proxy_count=1)
    assert trusted.client_ip(scope) == "203.0.113.9"  # spoofed leftmost entry ignored
