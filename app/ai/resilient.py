"""Retry and fallback around an LLM provider, so a temporary Gemini outage (HTTP 503 "high
demand", 429 rate limit, timeout) does not immediately degrade the answer.

Only *transient* failures are retried (bounded, short backoff); a configuration error such as a
missing key or an unknown model is raised straight away. After the primary model's retries are
used up, the optional fallback models are tried once each, in order. The answer-verification
rules downstream are unchanged, so a fallback model cannot weaken them.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Sequence

from app.ai.gemini import LLMError
from app.ai.ports import GenerationRequest, GenerationResult, LLMProvider
from app.core.logging_config import get_logger

log = get_logger(__name__)

_TRANSIENT_MARKERS = (
    "503",
    "429",
    "500",
    "502",
    "504",
    "unavailable",
    "overloaded",
    "high demand",
    "resource_exhausted",
    "rate limit",
    "timed out",
    "temporarily",
    "deadline",
)


# A quota 429 ("RESOURCE_EXHAUSTED ... exceeded your current quota") does not clear in a second or
# two: retrying the same model only adds delay. That model is skipped for a cooldown (Gemini's own
# retryDelay when given, else a default) and the next configured model is used immediately.
DEFAULT_QUOTA_COOLDOWN_SECONDS = 60.0
MAX_QUOTA_COOLDOWN_SECONDS = 300.0
_RETRY_DELAY = re.compile(r"retry\s*(?:delay|in)?['\"]?\s*[:=]?\s*['\"]?(\d+(?:\.\d+)?)\s*s", re.I)
# model -> monotonic time until which it is skipped (process-wide: providers are built per request)
_QUOTA_COOLDOWNS: dict[str, float] = {}


def is_quota_exhausted(error: Exception) -> bool:
    text = str(error).lower()
    return "resource_exhausted" in text or "quota" in text


def quota_cooldown_seconds(error: Exception) -> float:
    match = _RETRY_DELAY.search(str(error))
    if match:
        return min(max(float(match.group(1)), 1.0), MAX_QUOTA_COOLDOWN_SECONDS)
    return DEFAULT_QUOTA_COOLDOWN_SECONDS


def _model_key(provider: object) -> str:
    return str(
        getattr(provider, "_model", None) or getattr(provider, "name", None) or id(provider)
    )


def is_transient(error: Exception) -> bool:
    text = str(error).lower()
    return any(marker in text for marker in _TRANSIENT_MARKERS)


class ResilientLLMProvider:
    def __init__(
        self,
        primary: LLMProvider,
        fallbacks: Sequence[LLMProvider] = (),
        *,
        retries: int = 2,
        backoff_seconds: float = 1.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        budget_seconds: float = 25.0,
        clock: Callable[[], float] = time.monotonic,
        cooldowns: dict[str, float] | None = None,
    ) -> None:
        self._providers = [primary, *fallbacks]
        self._retries = retries
        self._backoff = backoff_seconds
        self._sleep = sleep
        self._budget = budget_seconds
        self._clock = clock
        self._cooldowns = _QUOTA_COOLDOWNS if cooldowns is None else cooldowns

    async def generate(self, request: GenerationRequest) -> GenerationResult:
        """Total time is capped by `budget_seconds` however many retries/fallbacks remain, so a
        struggling provider can never hold a user's request for minutes."""
        start = self._clock()
        last: LLMError | None = None
        ready = [
            (i, p)
            for i, p in enumerate(self._providers)
            if self._cooldowns.get(_model_key(p), 0.0) <= start
        ]
        if not ready:
            # Every configured model is over quota: fail at once so the caller's deterministic
            # fallback (data, quoted guidance) answers without a long wait.
            raise LLMError("Gemini request failed: every configured model is over quota (429)")
        for index, provider in ready:
            attempts = self._retries + 1 if index == 0 else 1
            for attempt in range(attempts):
                if self._clock() - start >= self._budget:
                    raise last or LLMError("LLM time budget exhausted")
                try:
                    return await provider.generate(request)
                except LLMError as exc:
                    last = exc
                    # Operators need to see why answers degrade; the message carries no secrets.
                    log.warning(
                        "llm_attempt_failed",
                        provider_index=index,
                        attempt=attempt + 1,
                        transient=is_transient(exc),
                        error=str(exc)[:300],
                    )
                    if is_quota_exhausted(exc):
                        cooldown = quota_cooldown_seconds(exc)
                        self._cooldowns[_model_key(provider)] = self._clock() + cooldown
                        log.warning(
                            "llm_model_over_quota",
                            provider_index=index,
                            cooldown_seconds=cooldown,
                        )
                        break  # next model now; do not wait on a quota
                    if not is_transient(exc) or _is_timeout(exc):
                        break  # permanent, or already slow: move on instead of waiting again
                    delay = self._backoff * (2**attempt)
                    if attempt + 1 < attempts and self._clock() - start + delay < self._budget:
                        await self._sleep(delay)
        raise last if last else LLMError("no LLM provider configured")


def _is_timeout(error: Exception) -> bool:
    return "timed out" in str(error).lower()
