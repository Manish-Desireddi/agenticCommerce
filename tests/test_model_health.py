"""What was learned about free models outlives a restart, so a fresh server starts with a model known to be quick."""
import asyncio
import json
import time

import pytest

import core.free_models as fm
import core.model_health as mh
from core.free_models import FreeModel, ranked_models

BIG, QUICK, SLOW = "lab/big-400b:free", "lab/quick-70b:free", "lab/slow-70b:free"


class _Redis:
    def __init__(self):
        self.store, self.reads = {}, 0

    async def get(self, key):
        self.reads += 1
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value


@pytest.fixture
def redis(monkeypatch):
    r = _Redis()

    async def _client():
        return r

    monkeypatch.setattr(mh, "_redis", _client)
    monkeypatch.setattr(mh, "_enabled", lambda: True)
    monkeypatch.setattr(mh, "_loaded", False)
    monkeypatch.setattr(fm, "_catalog", [
        FreeModel(id=BIG, name="Big", context_length=1000000, json_mode=True),
        FreeModel(id=SLOW, name="Slow", context_length=500000, json_mode=True),
        FreeModel(id=QUICK, name="Quick", context_length=100000, json_mode=True)])
    return r


def _restart(monkeypatch):
    for name in ("_failures", "_latency_ms", "_latency_at"):
        monkeypatch.setattr(fm, name, {})
    monkeypatch.setattr(mh, "_loaded", False)


async def test_a_restarted_server_starts_with_the_model_that_was_quick(redis, monkeypatch):
    fm.record_latency(QUICK, 3000.0)
    fm.record_latency(SLOW, 20000.0)
    fm.record_failure(BIG)
    await mh.save()
    _restart(monkeypatch)
    assert ranked_models()[0] == BIG, "without the record the biggest context window goes first"
    await mh.load_once()
    assert ranked_models() == [QUICK, SLOW, BIG]


async def test_an_hours_old_record_still_beats_guessing(redis, monkeypatch):
    redis.store[mh.KEY] = json.dumps({"latency": {QUICK: [3000.0, time.time() - 4 * 3600], SLOW: [20000.0, time.time() - 4 * 3600]}, "failures": {}})
    await mh.load_once()
    assert ranked_models() == [QUICK, BIG, SLOW]


async def test_the_record_is_read_once_and_never_overwrites_newer_observations(redis):
    redis.store[mh.KEY] = json.dumps({"latency": {QUICK: [9000.0, time.time() - 60]}, "failures": {}})
    fm.record_latency(QUICK, 1000.0)
    await asyncio.gather(mh.load_once(), mh.load_once())
    await mh.load_once()
    assert redis.reads == 1 and fm._latency_ms[QUICK] == 1000.0


@pytest.mark.parametrize("bad", ["not json", "[]", '{"latency": {"lab/quick-70b:free": "x"}}', '{"latency": null, "failures": 3}'])
async def test_a_damaged_record_is_ignored(redis, bad):
    redis.store[mh.KEY] = bad
    await mh.load_once()
    assert ranked_models()[0] == BIG
