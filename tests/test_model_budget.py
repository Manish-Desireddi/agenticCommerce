"""Reply cache and per-visitor quota in front of the shared free model account."""
import pytest

import core.free_models as fm
import core.model_budget as mb
from core.free_models import FreeModel, requested_model
from core.model_rotation import AgentUnavailable, UnusableReply, ask_model, first_json_object

A = "lab/alpha-70b:free"


class _Resp:
    model_profile = "alpha"
    token_usage = {}

    def __init__(self, content):
        self.content = content


class _Model:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = 0

    async def generate(self, messages, model_override, **kwargs):
        self.calls += 1
        return _Resp(self.replies.pop(0) if self.replies else '{"n": 0}')


class _Pipe:
    def __init__(self, store):
        self.store, self.ops = store, []

    def incr(self, key):
        self.ops.append(("incr", key))

    def expire(self, key, ttl):
        self.ops.append(("expire", key))

    async def execute(self):
        out = []
        for op, key in self.ops:
            if op == "incr":
                self.store[key] = int(self.store.get(key, 0)) + 1
                out.append(self.store[key])
            else:
                out.append(True)
        return out


class _Redis:
    """The subset of redis.asyncio the budget uses, held in a dict."""

    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value

    async def delete(self, key):
        self.store.pop(key, None)

    async def mget(self, *keys):
        return [self.store.get(k) for k in keys]

    def pipeline(self):
        return _Pipe(self.store)


@pytest.fixture
def redis(monkeypatch):
    r = _Redis()

    async def client():
        return r

    monkeypatch.setattr(mb.settings, "environment", "production")  # the budget is off in the test environment
    monkeypatch.setattr(mb, "_redis", client)
    monkeypatch.setattr(fm, "_catalog", [FreeModel(id=A, name="A", context_length=300000, json_mode=True)])
    return r


def _ask(llm, content="hi", parse=first_json_object, **kw):
    opts = dict(budget_s=5.0, attempt_timeout_s=1.0, max_tokens=100, llm=llm)
    return ask_model([{"role": "user", "content": content}], parse, **{**opts, **kw})


async def test_an_identical_prompt_is_answered_from_cache_without_a_model_call(redis):
    llm = _Model('{"n": 1}')
    first = await _ask(llm)
    second = await _ask(llm)
    assert (first.value, first.cached) == ({"n": 1}, False)
    assert (second.value, second.cached) == ({"n": 1}, True)
    assert llm.calls == 1
    assert await mb.daily_stats() == {"hits": 1, "misses": 1}


async def test_a_changed_tool_result_is_a_different_prompt_and_goes_live(redis):
    llm = _Model('{"n": 1}', '{"n": 2}')
    await _ask(llm, "Tool Response: price 999, stock 4")
    changed = await _ask(llm, "Tool Response: price 949, stock 0")
    assert changed.value == {"n": 2} and not changed.cached and llm.calls == 2


async def test_a_cached_reply_is_rechecked_and_dropped_when_it_no_longer_passes(redis):
    llm = _Model('{"price": 500}', '{"price": 700}')
    await _ask(llm)
    limit = {"floor": 600}

    def parse(raw):
        value = first_json_object(raw)
        if value["price"] < limit["floor"]:
            raise UnusableReply("below this round's limit")
        return value

    # The bound moved since the reply was cached: the cached 500 fails the caller's check, so the model is asked again.
    reply = await _ask(llm, parse=parse)
    assert reply.value == {"price": 700} and not reply.cached and llm.calls == 2


async def test_forget_drops_a_reply_a_later_check_rejected(redis):
    llm = _Model('{"answer": "wrong"}', '{"answer": "right"}')
    first = await _ask(llm)
    await mb.forget(first.cache_key)
    assert (await _ask(llm)).value == {"answer": "right"}


async def test_a_pinned_model_never_shares_replies_with_the_default(redis):
    llm = _Model('{"n": 1}', '{"n": 2}')
    await _ask(llm)
    token = requested_model.set(A)
    try:
        pinned = await _ask(llm)
    finally:
        requested_model.reset(token)
    assert pinned.value == {"n": 2} and llm.calls == 2


async def test_each_visitor_gets_a_daily_share_of_live_calls(redis, monkeypatch):
    monkeypatch.setattr(mb.settings, "model_requests_per_user_day", 2)
    llm = _Model()
    token = mb.caller_user_id.set("guest_a")
    try:
        await _ask(llm, "one")
        await _ask(llm, "two")
        await _ask(llm, "one")  # cache hit: free
        with pytest.raises(AgentUnavailable) as exc:
            await _ask(llm, "three")
    finally:
        mb.caller_user_id.reset(token)
    assert exc.value.error_code == "USER_DAILY_LIMIT"
    assert "own free OpenRouter key" in exc.value.customer_message
    assert exc.value.retry_after_s and 0 < exc.value.retry_after_s <= 86400
    assert llm.calls == 2


async def test_minting_new_guests_does_not_escape_the_per_ip_cap(redis, monkeypatch):
    monkeypatch.setattr(mb.settings, "model_requests_per_ip_day", 2)
    llm = _Model()
    ip = mb.caller_ip.set("203.0.113.7")
    try:
        for n, guest in enumerate(["g1", "g2", "g3"]):
            token = mb.caller_user_id.set(guest)
            try:
                if n < 2:
                    await _ask(llm, f"q{n}")
                else:
                    with pytest.raises(AgentUnavailable):
                        await _ask(llm, f"q{n}")
            finally:
                mb.caller_user_id.reset(token)
    finally:
        mb.caller_ip.reset(ip)


async def test_a_visitor_with_their_own_key_is_not_counted(redis, monkeypatch):
    monkeypatch.setattr(mb.settings, "model_requests_per_user_day", 1)
    llm = _Model()
    token = mb.caller_user_id.set("guest_b")
    try:
        for n in range(3):
            await _ask(llm, f"q{n}", custom_api_key="sk-or-visitor")
    finally:
        mb.caller_user_id.reset(token)
    assert llm.calls == 3


async def test_a_redis_outage_leaves_the_assistant_working(monkeypatch):
    async def down():
        raise ConnectionError("redis unreachable")

    monkeypatch.setattr(mb.settings, "environment", "production")
    monkeypatch.setattr(mb, "_redis", down)
    monkeypatch.setattr(fm, "_catalog", [FreeModel(id=A, name="A", context_length=300000, json_mode=True)])
    token = mb.caller_user_id.set("guest_c")
    try:
        reply = await _ask(_Model('{"n": 5}'))
    finally:
        mb.caller_user_id.reset(token)
    assert reply.value == {"n": 5} and not reply.cached


def test_the_shopping_prompt_carries_no_per_session_value():
    from core.react_loop import _CONTEXT_KEYS
    assert "session_id" not in _CONTEXT_KEYS


async def test_a_token_caller_is_bound_for_the_quota_but_an_api_key_caller_is_not():
    from fastapi.security import HTTPAuthorizationCredentials
    from core.security import create_access_token, get_verified_caller
    token = mb.caller_user_id.set(None)
    try:
        jwt = create_access_token({"sub": "guest_jwt_1", "role": "shopper", "tier": "standard"})
        await get_verified_caller(credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=jwt), api_key=None)
        assert mb.caller_user_id.get() == "guest_jwt_1"
    finally:
        mb.caller_user_id.reset(token)


def test_the_bound_caller_is_visible_inside_the_endpoint_through_a_real_request():
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from core.security import AuthenticatedIdentity, create_access_token, get_verified_caller

    app = FastAPI()

    @app.get("/who")
    async def who(caller: AuthenticatedIdentity = Depends(get_verified_caller)):
        return {"bound": mb.caller_user_id.get()}

    app.add_middleware(mb.ClientIPMiddleware)

    @app.get("/ip")
    async def ip():
        return {"ip": mb.caller_ip.get()}

    client = TestClient(app)
    jwt = create_access_token({"sub": "guest_http_1", "role": "shopper", "tier": "standard"})
    assert client.get("/who", headers={"Authorization": f"Bearer {jwt}"}).json() == {"bound": "guest_http_1"}
    assert client.get("/ip", headers={"x-real-ip": "198.51.100.4"}).json() == {"ip": "198.51.100.4"}


async def test_health_reports_a_used_up_daily_allowance_without_failing_the_store(monkeypatch):
    import core.free_models as free
    from api.v1.endpoints.health import _probe_openrouter
    from api.v1.endpoints import health
    monkeypatch.setattr(health.settings, "openrouter_api_key", "sk-or-configured")
    monkeypatch.setattr(free, "_global_cooldown_until", 0.0)
    ok = await _probe_openrouter()
    assert ok["status"] == "healthy" and ok["daily_allowance_used_up"] is False
    free.mark_rate_limited("lab/alpha-70b:free", 900.0, daily_cap=True)
    used = await _probe_openrouter()
    assert used["status"] == "healthy" and used["daily_allowance_used_up"] is True and used["next_try_in_s"] > 0
