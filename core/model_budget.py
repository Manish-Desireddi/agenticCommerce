"""Spend the shared free model quota carefully: replay identical prompts from cache, cap live calls per visitor.

Reply cache. The key is a hash of everything that shapes a reply: the messages (which carry live tool results,
so a changed price or stock level is a different key), temperature, token limit, JSON mode and a visitor's pinned
model. A cached reply is handed to the caller's own `parse`, the same check a live reply gets, and dropped if it
fails. There is no semantic (similar-prompt) cache: "phones under 10k" and "phones under 15k" embed almost
identically but must not share an answer.

Quota. Each live model call is counted against the caller and their IP for the UTC day. A visitor with their own
OpenRouter key spends their own quota and is not counted. Both controls fail open when Redis is unreachable:
they protect availability, not money, and a cache outage must not take the assistant down.
"""
from __future__ import annotations

import hashlib
import json
import time
from contextvars import ContextVar
from typing import Any, Dict, List, Optional

from core.config import settings
from core.telemetry import log_debug_telemetry

CACHE_PREFIX = "llmc:v1:"
MAX_CACHED_REPLY_CHARS = 32_000
_DAY_S = 86_400

caller_user_id: ContextVar[Optional[str]] = ContextVar("model_caller_user_id", default=None)
caller_ip: ContextVar[Optional[str]] = ContextVar("model_caller_ip", default=None)


class QuotaExceeded(Exception):
    def __init__(self, scope: str, retry_after_s: float) -> None:
        super().__init__(scope)
        self.scope = scope
        self.retry_after_s = retry_after_s


def _enabled() -> bool:
    # Pytest scripts model replies per test; a shared cache or counter would let one test answer another.
    return settings.environment != "test"


async def _redis():
    from core.redis_client import get_async_redis_client
    return await get_async_redis_client()


def _day() -> str:
    return time.strftime("%Y%m%d", time.gmtime())


def _seconds_to_midnight_utc() -> float:
    return float(_DAY_S - int(time.time()) % _DAY_S)


def cache_key(messages: List[Dict[str, Any]], *, temperature: float, max_tokens: int, expects_json: bool,
              pinned_model: Optional[str]) -> str:
    material = json.dumps(
        {"m": messages, "t": round(float(temperature), 3), "n": int(max_tokens), "j": bool(expects_json), "p": pinned_model},
        sort_keys=True, ensure_ascii=False, default=str,
    )
    return CACHE_PREFIX + hashlib.sha256(material.encode("utf-8")).hexdigest()


async def _count(stat: str) -> None:
    try:
        r = await _redis()
        if r is not None:
            key = f"llmc:stats:{_day()}:{stat}"
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.expire(key, 8 * _DAY_S)
            await pipe.execute()
    except Exception:
        return


async def cached_reply(key: str) -> Optional[Dict[str, Any]]:
    if not (_enabled() and settings.model_cache_ttl_s > 0):
        return None
    try:
        r = await _redis()
        raw = await r.get(key) if r is not None else None
    except Exception as exc:
        log_debug_telemetry("model_cache_read_failed", {"error": type(exc).__name__})
        return None
    if not raw:
        await _count("miss")
        return None
    try:
        entry = json.loads(raw)
    except ValueError:
        await forget(key)
        return None
    await _count("hit")
    return entry if isinstance(entry, dict) and isinstance(entry.get("raw"), str) else None


async def store_reply(key: str, raw: str, model_id: str, model_profile: str) -> None:
    if not (_enabled() and settings.model_cache_ttl_s > 0) or not raw or len(raw) > MAX_CACHED_REPLY_CHARS:
        return
    try:
        r = await _redis()
        if r is not None:
            await r.set(key, json.dumps({"raw": raw, "model": model_id, "profile": model_profile, "at": int(time.time())}),
                        ex=int(settings.model_cache_ttl_s))
    except Exception as exc:
        log_debug_telemetry("model_cache_write_failed", {"error": type(exc).__name__})


async def forget(key: Optional[str]) -> None:
    """Drop a reply that later failed a check, so the same prompt is answered live next time."""
    if not key or not _enabled():
        return
    try:
        r = await _redis()
        if r is not None:
            await r.delete(key)
    except Exception as exc:
        log_debug_telemetry("model_cache_forget_failed", {"error": type(exc).__name__})


async def charge_live_call(own_key: bool) -> None:
    """Count one live model call for the current caller and IP; raise QuotaExceeded once a daily cap is passed."""
    if own_key or not _enabled():
        return
    scopes = [
        ("user", caller_user_id.get(), settings.model_requests_per_user_day),
        ("ip", caller_ip.get(), settings.model_requests_per_ip_day),
    ]
    scopes = [(name, ident, limit) for name, ident, limit in scopes if ident and limit > 0]
    if not scopes:
        return
    try:
        r = await _redis()
        if r is None:
            return
        pipe = r.pipeline()
        for name, ident, _ in scopes:
            key = f"llmq:{_day()}:{name}:{hashlib.sha256(str(ident).encode()).hexdigest()[:24]}"
            pipe.incr(key)
            pipe.expire(key, 2 * _DAY_S)
        counts = (await pipe.execute())[0::2]
    except Exception as exc:
        log_debug_telemetry("model_quota_unavailable", {"error": type(exc).__name__})
        return
    for (name, _, limit), used in zip(scopes, counts):
        if int(used) > limit:
            log_debug_telemetry("model_quota_exceeded", {"scope": name, "limit": limit})
            raise QuotaExceeded(name, _seconds_to_midnight_utc())


async def daily_stats(day: Optional[str] = None) -> Dict[str, int]:
    """Cache hits and misses for a UTC day; a hit is one model request not spent."""
    day = day or _day()
    try:
        r = await _redis()
        if r is None:
            return {"hits": 0, "misses": 0}
        hits, misses = await r.mget(f"llmc:stats:{day}:hit", f"llmc:stats:{day}:miss")
        return {"hits": int(hits or 0), "misses": int(misses or 0)}
    except Exception:
        return {"hits": 0, "misses": 0}


class ClientIPMiddleware:
    """Puts the caller's IP in a context variable for the model quota (pure ASGI, so it reaches endpoint tasks)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from starlette.requests import Request
        from api.rate_limiter import get_client_ip
        token = caller_ip.set(get_client_ip(Request(scope)))
        try:
            await self.app(scope, receive, send)
        finally:
            caller_ip.reset(token)
