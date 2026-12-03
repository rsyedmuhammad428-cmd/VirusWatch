"""Pure-ASGI per-client rate limiting (in-process, sliding 60-second window).

Two budgets per client IP: a strict one for the AI routes (each call costs Gemini quota) and a
general one for everything else. /health, /ready and CORS preflights are never limited.

Limits are per API process. With several replicas the effective limit is multiplied by the
replica count; put a shared limiter (gateway or Redis) in front if that matters.

Client IP: the socket peer, unless TRUSTED_PROXY_COUNT > 0, in which case the address that many
hops from the right of X-Forwarded-For is used (the leftmost entries are client-controlled and
therefore spoofable).
"""

from __future__ import annotations

import json
import math
import time
from collections import deque
from collections.abc import Callable

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.logging_config import get_logger

log = get_logger(__name__)

WINDOW_SECONDS = 60.0
_EXEMPT_PATHS = {"/health", "/ready"}
_AI_PREFIXES = ("/api/v1/ai/",)
_MAX_TRACKED_KEYS = 10_000


class RateLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        general_per_minute: int,
        ai_per_minute: int,
        trusted_proxy_count: int = 0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.app = app
        self.limits = {"general": general_per_minute, "ai": ai_per_minute}
        self.trusted_proxy_count = trusted_proxy_count
        self.clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def client_ip(self, scope: Scope) -> str:
        if self.trusted_proxy_count > 0:
            raw = dict(scope["headers"]).get(b"x-forwarded-for", b"").decode("latin-1")
            hops = [h.strip() for h in raw.split(",") if h.strip()]
            if len(hops) >= self.trusted_proxy_count:
                return hops[-self.trusted_proxy_count]
        client = scope.get("client")
        return client[0] if client else "unknown"

    def _prune(self, now: float) -> None:
        cutoff = now - WINDOW_SECONDS
        for key in [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]:
            del self._hits[key]

    def check(self, bucket: str, ip: str) -> float | None:
        """Record a hit; return None if allowed, else seconds until a slot frees up."""
        now = self.clock()
        if len(self._hits) > _MAX_TRACKED_KEYS:
            self._prune(now)
        hits = self._hits.setdefault((bucket, ip), deque())
        cutoff = now - WINDOW_SECONDS
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= self.limits[bucket]:
            return max(hits[0] + WINDOW_SECONDS - now, 0.0)
        hits.append(now)
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or path in _EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        bucket = "ai" if path.startswith(_AI_PREFIXES) else "general"
        ip = self.client_ip(scope)
        retry_after = self.check(bucket, ip)
        if retry_after is None:
            await self.app(scope, receive, send)
            return

        seconds = max(1, math.ceil(retry_after))
        log.warning("rate_limited", bucket=bucket, limit_per_minute=self.limits[bucket])
        request_id = scope.get("state", {}).get("request_id")
        body = json.dumps(
            {
                "error": {
                    "code": "rate_limited",
                    "message": f"Too many requests. Try again in {seconds} s.",
                    "request_id": request_id,
                }
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"retry-after", str(seconds).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
