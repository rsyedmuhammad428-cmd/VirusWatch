from __future__ import annotations

import pytest

from app.ai.gemini import LLMError
from app.ai.ports import GenerationRequest, GenerationResult
from app.ai.resilient import ResilientLLMProvider, is_transient
from tests.ai.fakes import FakeLLMProvider
from tests.ai.test_assistant_workflow import ask

REQ = GenerationRequest("s", "u", 10, 1.0)


class Scripted:
    def __init__(self, script, name="m"):
        self.script, self.calls, self.name = list(script), 0, name

    async def generate(self, request):
        item = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        return GenerationResult(text=item, model_identifier=self.name)


async def _nosleep(_):
    return None


def test_transient_classification():
    assert is_transient(LLMError("Gemini request failed: 503 UNAVAILABLE high demand"))
    assert not is_transient(LLMError("GEMINI_API_KEY is not configured"))
    assert not is_transient(LLMError("404 model not found"))


async def test_retries_a_temporary_503_then_succeeds():
    p = Scripted([LLMError("503 UNAVAILABLE"), LLMError("503 UNAVAILABLE"), "ok"])
    out = await ResilientLLMProvider(p, sleep=_nosleep).generate(REQ)
    assert out.text == "ok" and p.calls == 3


async def test_does_not_retry_permanent_errors():
    p = Scripted([LLMError("404 model not found")])
    with pytest.raises(LLMError):
        await ResilientLLMProvider(p, sleep=_nosleep).generate(REQ)
    assert p.calls == 1


async def test_falls_back_to_another_model_when_primary_stays_down():
    a, b = Scripted([LLMError("503 UNAVAILABLE")], "a"), Scripted(["from b"], "b")
    out = await ResilientLLMProvider(a, [b], retries=1, sleep=_nosleep).generate(REQ)
    assert out.model_identifier == "b" and a.calls == 2


async def test_backoff_is_bounded_and_exponential():
    sleeps = []

    async def rec(s):
        sleeps.append(s)

    p = Scripted([LLMError("503")])
    with pytest.raises(LLMError):
        await ResilientLLMProvider(p, retries=2, backoff_seconds=1.0, sleep=rec).generate(REQ)
    assert sleeps == [1.0, 2.0] and p.calls == 3


async def test_when_the_model_is_down_the_user_still_gets_links_and_a_clear_message():
    llm = FakeLLMProvider(answers=["x"], raise_on_call=1)
    answer, *_ = await ask("What is influenza?", llm=llm)
    # Official guidance exists for influenza, so the user gets it quoted, not a dead end.
    assert answer.answer_mode == "official_guidance"
    assert any("AI model was unavailable" in lim for lim in answer.limitations)
    assert any("influenza" in (c.source_url or "") for c in answer.citations)
    assert answer.follow_ups


async def test_model_down_without_curated_guidance_still_gives_links_and_a_clear_message():
    llm = FakeLLMProvider(answers=["x"], raise_on_call=1)
    answer, *_ = await ask("What is dengue?", llm=llm)
    assert answer.answer_mode == "insufficient_evidence"
    assert any("temporarily busy" in lim for lim in answer.limitations)
    assert any("dengue" in (c.source_url or "") for c in answer.citations)


async def test_total_time_is_capped_even_when_every_call_is_slow():
    now = [0.0]

    class Slow:
        calls = 0

        async def generate(self, request):
            Slow.calls += 1
            now[0] += 12.0
            raise LLMError("Gemini request failed: 503 UNAVAILABLE")

    async def nosleep(s):
        now[0] += s

    p = ResilientLLMProvider(
        Slow(),
        [Slow(), Slow()],
        retries=5,
        budget_seconds=25.0,
        clock=lambda: now[0],
        sleep=nosleep,
    )
    with pytest.raises(LLMError):
        await p.generate(REQ)
    assert Slow.calls <= 3 and now[0] <= 25.0 + 12.0 + 3


async def test_a_timeout_is_not_retried_on_the_same_model():
    a = Scripted([LLMError("Gemini request timed out after 12s")], "a")
    b = Scripted(["ok"], "b")
    out = await ResilientLLMProvider(a, [b], sleep=_nosleep).generate(REQ)
    assert a.calls == 1 and out.text == "ok"


QUOTA = LLMError(
    "Gemini request failed: 429 RESOURCE_EXHAUSTED. You exceeded your current quota. "
    "{'retryDelay': '37s'}"
)


async def test_quota_exhaustion_switches_model_at_once_without_retrying():
    sleeps: list[float] = []

    async def rec(s):
        sleeps.append(s)

    a, b = Scripted([QUOTA], "primary"), Scripted(["from fallback"], "fallback")
    cooldowns: dict[str, float] = {}
    out = await ResilientLLMProvider(a, [b], retries=2, sleep=rec, cooldowns=cooldowns).generate(REQ)
    assert out.model_identifier == "fallback"
    assert a.calls == 1 and sleeps == []  # no retry, no waiting on a quota
    assert cooldowns["primary"] > 0  # remembered (Gemini's retryDelay: 37 s)


async def test_a_model_over_quota_is_skipped_until_its_cooldown_ends():
    now = [100.0]
    a, b = Scripted([QUOTA, "primary back"], "primary"), Scripted(["fallback"], "fallback")
    cooldowns: dict[str, float] = {}
    provider = ResilientLLMProvider(
        a, [b], sleep=_nosleep, clock=lambda: now[0], cooldowns=cooldowns
    )
    await provider.generate(REQ)
    await provider.generate(REQ)
    assert a.calls == 1 and b.calls == 2  # second request did not touch the exhausted model
    now[0] += 38.0
    out = await provider.generate(REQ)
    assert out.text == "primary back"


async def test_every_model_over_quota_fails_fast():
    a, b = Scripted([QUOTA], "a"), Scripted([QUOTA], "b")
    cooldowns: dict[str, float] = {}
    provider = ResilientLLMProvider(a, [b], sleep=_nosleep, cooldowns=cooldowns)
    with pytest.raises(LLMError):
        await provider.generate(REQ)
    with pytest.raises(LLMError, match="over quota"):
        await provider.generate(REQ)
    assert a.calls == 1 and b.calls == 1  # the second request made no network call at all


def test_low_thinking_applies_to_every_gemini_3_model_name():
    from app.ai.gemini import _is_gemini_3

    for name in ("gemini-3.6-flash", "gemini-3.1-flash-lite", "gemini-3-flash-preview"):
        assert _is_gemini_3(name), name
    assert not _is_gemini_3("gemini-2.5-flash")
