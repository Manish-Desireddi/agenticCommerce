"""ask_model: switch models on failure, stay strict on a visitor's pick, never make up an answer."""
import asyncio

import pytest

import core.free_models as fm
from core.free_models import FreeModel, FreeModelRateLimited, ranked_models, requested_model
from core.model_rotation import AgentUnavailable, UnusableReply, ask_model, first_json_object

A, B, C, TINY = "lab/alpha-70b:free", "lab/beta-70b:free", "lab/gamma-70b:free", "lab/tiny-1.7b:free"


class _Resp:
    model_profile = "m"

    def __init__(self, content):
        self.content = content


class _Models:
    """Replies per model id; an exception is raised, a float sleeps that long."""

    def __init__(self, **replies):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.calls = []

    async def generate(self, messages, model_override, **kwargs):
        self.calls.append((model_override, messages, kwargs))
        item = self.replies[model_override.split("/")[1].split("-")[0]].pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, float):
            await asyncio.sleep(item)
        return _Resp(item)


@pytest.fixture(autouse=True)
def catalog(monkeypatch):
    monkeypatch.setattr(fm, "_catalog", [
        FreeModel(id=TINY, name="Tiny", context_length=900000, json_mode=True), FreeModel(id=A, name="A", context_length=300000, json_mode=True),
        FreeModel(id=B, name="B", context_length=200000, json_mode=False), FreeModel(id=C, name="C", context_length=100000, json_mode=True),
        FreeModel(id=fm.ROUTER_MODEL_ID, name="Router", context_length=999999, json_mode=True)])


async def _ask(models, **kw):
    opts = dict(budget_s=5.0, attempt_timeout_s=1.0, max_tokens=100)
    return await ask_model([{"role": "user", "content": "hi"}], first_json_object, llm=models, **{**opts, **kw})


def test_ranking_prefers_proven_and_capable_models_and_puts_the_router_last():
    assert ranked_models() == [A, B, C, TINY, fm.ROUTER_MODEL_ID]
    fm.record_latency(C, 900.0)
    fm.record_failure(A)
    assert ranked_models() == [C, B, A, TINY, fm.ROUTER_MODEL_ID]


async def test_busy_slow_and_incoherent_models_are_skipped_until_one_works():
    models = _Models(alpha=[FreeModelRateLimited(A, 9.0)], beta=[0.5], gamma=['{"ok": 1}'])
    reply = await _ask(models, attempt_timeout_s=0.1)
    assert reply.value == {"ok": 1} and reply.model_id == C
    assert [a["failure"] for a in reply.attempts] == ["MODEL_RATE_LIMITED", "LLM_TIMEOUT"]


async def test_an_unusable_reply_gets_one_repair_before_switching():
    models = _Models(alpha=["no idea", "still no"], beta=['Sure: {"ok": 2} hope that helps'])
    assert (await _ask(models)).model_id == B
    assert "can't be used" in models.calls[1][1][-1]["content"]


async def test_json_mode_is_requested_only_from_models_that_support_it():
    models = _Models(alpha=[RuntimeError("400")], beta=['{"ok": 1}'])
    await _ask(models)
    assert "response_format" in models.calls[0][2] and "response_format" not in models.calls[1][2]


async def test_a_visitors_pick_is_never_swapped_for_another_model():
    token = requested_model.set(B)
    try:
        models = _Models(beta=[FreeModelRateLimited(B, 12.0)])
        with pytest.raises(AgentUnavailable) as exc:
            await _ask(models)
    finally:
        requested_model.reset(token)
    assert [c[0] for c in models.calls] == [B]
    assert "you picked" in exc.value.customer_message and "12 seconds" in exc.value.customer_message


async def test_a_model_that_frees_up_in_seconds_is_waited_for(monkeypatch):
    token = requested_model.set(B)
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr("core.model_rotation.asyncio.sleep", fake_sleep)
    try:
        reply = await _ask(_Models(beta=[FreeModelRateLimited(B, 5.0), '{"ok": 1}']), budget_s=30.0)
        assert reply.value == {"ok": 1} and slept == [pytest.approx(5.2, abs=0.1)]
    finally:
        requested_model.reset(token)


async def test_the_daily_limit_stops_the_search_at_once():
    models = _Models(alpha=[FreeModelRateLimited(A, 600.0, True)])
    with pytest.raises(AgentUnavailable) as exc:
        await _ask(models)
    assert exc.value.error_code == "DAILY_LIMIT" and len(models.calls) == 1


async def test_busy_models_do_not_use_up_the_attempts():
    models = _Models(alpha=[FreeModelRateLimited(A, 9.0)], beta=[FreeModelRateLimited(B, 9.0)], gamma=[FreeModelRateLimited(C, 9.0)],
                     tiny=[FreeModelRateLimited(TINY, 9.0)])
    models.replies["free"] = ['{"ok": 1}']
    reply = await _ask(models)
    assert reply.model_id == fm.ROUTER_MODEL_ID and len(reply.attempts) == 4


async def test_the_budget_bounds_the_whole_search():
    models = _Models(alpha=[2.0], beta=[2.0], gamma=[2.0], tiny=[2.0])
    start = asyncio.get_running_loop().time()
    with pytest.raises(AgentUnavailable) as exc:
        await _ask(models, budget_s=1.2, attempt_timeout_s=0.5)
    assert exc.value.error_code == "LLM_TIMEOUT" and asyncio.get_running_loop().time() - start < 1.6


@pytest.mark.parametrize("raw", ["", "plain words", "{broken", "[1, 2]"])
def test_replies_without_an_object_are_unusable(raw):
    with pytest.raises(UnusableReply):
        first_json_object(raw)


async def test_once_the_daily_limit_is_hit_later_requests_say_so_without_trying(monkeypatch):
    import time
    monkeypatch.setattr(fm, "_global_cooldown_until", time.time() + 600)
    models = _Models()
    with pytest.raises(AgentUnavailable) as exc:
        await _ask(models)
    assert exc.value.error_code == "DAILY_LIMIT" and "midnight UTC" in exc.value.customer_message and models.calls == []


async def test_an_agent_called_as_a_tool_starts_with_the_model_that_just_answered():
    models = _Models(alpha=[FreeModelRateLimited(A, 0.0), '{"ok": 1}'], beta=['{"ok": 1}', '{"ok": 2}'])
    assert (await _ask(models)).model_id == B
    assert (await _ask(models)).model_id == B, "alpha ranks higher, but beta is the one known to be up"


async def test_when_the_first_busy_model_frees_up_during_the_search_it_is_asked_again(monkeypatch):
    monkeypatch.setattr(fm, "_catalog", [FreeModel(id=A, name="A", context_length=1, json_mode=True)])
    models = _Models(alpha=[FreeModelRateLimited(A, 0.0), '{"ok": 1}'])
    assert (await _ask(models, budget_s=8.0)).value == {"ok": 1}
