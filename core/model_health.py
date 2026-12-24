"""Remember which free models answer quickly across restarts.

core.free_models ranks models by what it has seen since the process started. Every deploy or idle spin-down on the
free host clears that, and the next shopper pays for rediscovering it one slow model at a time. A copy lives in Redis;
it is best effort, so an unreachable or damaged record only means starting without a head start.
"""
from __future__ import annotations

import asyncio
import json
from typing import Optional, Set

from core import free_models
from core.config import settings
from core.telemetry import log_debug_telemetry

KEY = "llmh:v1"

_loaded = False
_load_lock: Optional[asyncio.Lock] = None
_saves: Set["asyncio.Task[None]"] = set()  # asyncio keeps only weak references to running tasks


def _enabled() -> bool:
    return settings.environment != "test"


async def _redis():
    from core.redis_client import get_async_redis_client
    return await get_async_redis_client()


async def load_once() -> None:
    """Restore the saved record the first time a model is needed in this process."""
    global _loaded, _load_lock
    if _loaded or not _enabled():
        return
    if _load_lock is None:
        _load_lock = asyncio.Lock()
    async with _load_lock:
        if _loaded:
            return
        try:
            r = await _redis()
            raw = await r.get(KEY) if r is not None else None
            if raw:
                free_models.restore_health(json.loads(raw))
        except Exception as exc:
            log_debug_telemetry("model_health_load_skipped", {"error": type(exc).__name__})
        _loaded = True


async def save() -> None:
    if not _enabled():
        return
    try:
        r = await _redis()
        if r is not None:
            await r.set(KEY, json.dumps(free_models.health_snapshot()), ex=int(free_models.LATENCY_PRIOR_MAX_AGE_S))
    except Exception as exc:
        log_debug_telemetry("model_health_save_skipped", {"error": type(exc).__name__})


def save_soon() -> None:
    """Save without making the shopper wait for the write."""
    if not _enabled():
        return
    task = asyncio.create_task(save())
    _saves.add(task)
    task.add_done_callback(_saves.discard)
