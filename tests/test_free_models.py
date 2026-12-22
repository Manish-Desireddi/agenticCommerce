"""Free-tier-only guarantees: id gate, per-request selection, 429 cooldowns."""
import pytest

from core import free_models
from core.config import is_free_model_id
from core.free_models import (
    FreeModelOnlyError,
    FreeModelRateLimited,
    cooldown_remaining_s,
    is_daily_cap_response,
    mark_rate_limited,
    parse_retry_after_s,
    require_free_model,
    requested_model,
)
from core.llm_provider import LLMProvider, llm_provider
from core.model_selection import ModelSelectionMiddleware


@pytest.fixture(autouse=True)
def _reset_cooldowns():
    free_models._cooldown_until.clear()
    free_models._global_cooldown_until = 0.0
    yield
    free_models._cooldown_until.clear()
    free_models._global_cooldown_until = 0.0


@pytest.mark.parametrize("model_id", [
    "openrouter/free",
    "nvidia/nemotron-3.5-lightning:free",
    "openrouter/google/gemma-4-31b-it:free",
    "~z-ai/glm-latest:free",
])
def test_free_ids_accepted(model_id):
    assert is_free_model_id(model_id)


@pytest.mark.parametrize("model_id", [
    None, "", "meta-llama/llama-3.1-70b-instruct", "openrouter/auto", "openai/gpt-4o",
    "x:free/evil", "../../etc:free", "a" * 200 + ":free", "vendor/model:free\nX-Y: 1",
])
def test_paid_or_malformed_ids_rejected(model_id):
    assert not is_free_model_id(model_id)
    with pytest.raises(FreeModelOnlyError):
        require_free_model(model_id)


def test_retry_after_header_forms():
    assert parse_retry_after_s({"retry-after": "12"}) == 12.0
    assert parse_retry_after_s({}) is None
    assert parse_retry_after_s({"retry-after": "soon"}) is None


def test_daily_cap_detection():
    assert is_daily_cap_response("Rate limit exceeded: free-models-per-day")
    assert not is_daily_cap_response("Rate limit exceeded: free-models-per-min")


def test_cooldown_is_per_model_and_daily_cap_is_global():
    mark_rate_limited("vendor/a:free", 40)
    assert 30 < cooldown_remaining_s("vendor/a:free") <= 40
    assert cooldown_remaining_s("vendor/b:free") == 0
    mark_rate_limited("vendor/b:free", 100, daily_cap=True)
    assert cooldown_remaining_s("vendor/c:free") > 90


@pytest.mark.asyncio
async def test_middleware_scopes_pick_to_the_request():
    seen = []

    async def app(scope, receive, send):
        seen.append(requested_model.get())

    mw = ModelSelectionMiddleware(app)
    for header, expected in [
        (b"vendor/model:free", "vendor/model:free"),
        (b"openai/gpt-4o", None),
        (None, None),
    ]:
        headers = [(b"x-model-id", header)] if header else []
        await mw({"type": "http", "headers": headers}, None, None)
        assert seen[-1] == expected
    assert requested_model.get() is None


# conftest patches the instance method; the class attribute is the real implementation.
@pytest.mark.asyncio
async def test_generate_refuses_paid_override_and_skips_parked_model(monkeypatch):
    monkeypatch.setattr("core.llm_provider.settings.openrouter_api_key", "sk-or-v1-placeholder")
    with pytest.raises(ValueError):
        await LLMProvider.generate(llm_provider, [{"role": "user", "content": "hi"}], model_override="openai/gpt-4o")

    mark_rate_limited("vendor/parked:free", 60)
    token = requested_model.set("vendor/parked:free")
    try:
        with pytest.raises(FreeModelRateLimited) as info:
            await LLMProvider.generate(llm_provider, [{"role": "user", "content": "hi"}])
        assert info.value.retry_after_s > 50
    finally:
        requested_model.reset(token)


def test_fastest_recent_model_skips_parked_stale_and_slow_models(monkeypatch):
    import core.free_models as fm
    monkeypatch.setattr(fm, "_latency_ms", {})
    monkeypatch.setattr(fm, "_latency_at", {})
    monkeypatch.setattr(fm, "_catalog", [])
    monkeypatch.setattr(fm, "_cooldown_until", {})
    monkeypatch.setattr(fm, "_global_cooldown_until", 0.0)
    assert fm.fastest_recent_model() is None
    fm.record_latency("z-ai/glm-5.3:free", 3000.0)
    fm.record_latency("google/gemma-4-31b-it:free", 1500.0)
    fm.record_latency("openrouter/free", 9000.0)
    fm.record_latency("openai/gpt-4o", 10.0)  # paid ids are never tracked
    assert fm.fastest_recent_model() == "google/gemma-4-31b-it:free"
    fm.mark_rate_limited("google/gemma-4-31b-it:free", 30.0)
    assert fm.fastest_recent_model() == "z-ai/glm-5.3:free"
    assert fm.fastest_recent_model(max_ms=2000.0) is None
    fm._latency_at["z-ai/glm-5.3:free"] -= fm.LATENCY_MAX_AGE_S + 1
    assert fm.fastest_recent_model() == "openrouter/free"
