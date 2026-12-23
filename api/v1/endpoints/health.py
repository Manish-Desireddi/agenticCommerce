import os
import time
import json
import asyncio
from typing import Dict, Any, Optional
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from core.config import settings
from core.free_models import default_model_id
from core.redis_client import get_async_redis_client

router = APIRouter()


# In-memory TTL cache fallback (300 seconds)
_LOCAL_HEALTH_CACHE: Optional[Dict[str, Any]] = None
_LOCAL_HEALTH_CACHE_TIME: float = 0.0
_HEALTH_CACHE_TTL = 300.0
_REFRESH_LOCK = asyncio.Lock()


async def _probe_database() -> Dict[str, Any]:
    start = time.perf_counter()
    try:
        from database.models import AsyncSessionLocal
        if AsyncSessionLocal is None:
            return {"status": "degraded", "error": "Database session not initialized", "latency_ms": 0.0}
        
        # A reconnect through Supavisor can take 2-4s on Render; only a genuinely stuck database should read as degraded.
        async with asyncio.timeout(6.0):
            async with AsyncSessionLocal() as session:
                res = await session.execute(text("SELECT 1"))
                if res.scalar() != 1:
                    raise ValueError("Unexpected query scalar")
        return {"status": "healthy", "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}
    except Exception as e:
        err_msg = str(e).strip() or type(e).__name__
        return {"status": "degraded", "error": err_msg, "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}


async def _probe_redis() -> Dict[str, Any]:
    start = time.perf_counter()
    try:
        client = await get_async_redis_client()
        if not client:
            return {"status": "degraded", "error": "Redis client unavailable", "latency_ms": 0.0}
        
        async with asyncio.timeout(2.5):
            pong = await client.ping()
            if not pong:
                raise ValueError("Redis ping returned False")
        return {"status": "healthy", "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}
    except Exception as e:
        err_msg = str(e).strip() or type(e).__name__
        return {"status": "degraded", "error": err_msg, "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}


async def _probe_vector_store(deep: bool = False) -> Dict[str, Any]:
    start = time.perf_counter()
    try:
        pc_key = getattr(settings, "pinecone_api_key", None) or os.environ.get("PINECONE_API_KEY", "")
        if not pc_key:
            return {"status": "degraded", "error": "PINECONE_API_KEY missing", "latency_ms": 0.0}
        
        return {"status": "healthy", "mode": "configured", "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}
    except Exception as e:
        err_msg = str(e).strip() or type(e).__name__
        return {"status": "degraded", "error": err_msg, "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}


async def _probe_openrouter(deep: bool = False) -> Dict[str, Any]:
    start = time.perf_counter()
    try:
        api_key = getattr(settings, "openrouter_api_key", None) or os.environ.get("OPENROUTER_API_KEY", "")
        if not api_key:
            return {"status": "degraded", "error": "OPENROUTER_API_KEY missing", "latency_ms": 0.0}

        from core.free_models import daily_limit_remaining_s
        # The key being set says nothing about today's shared free allowance; report it so "healthy" is not misread.
        # It stays out of the overall status: the store is up and browsing and checkout work without a model.
        retry_s = daily_limit_remaining_s()
        return {"status": "healthy", "mode": "configured", "daily_allowance_used_up": retry_s > 0,
                "next_try_in_s": round(retry_s) if retry_s > 0 else 0,
                "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}
    except Exception as e:
        return {"status": "degraded", "error": str(e), "latency_ms": round((time.perf_counter() - start) * 1000.0, 2)}


async def _run_live_probes(deep: bool = False) -> Dict[str, Any]:
    """Execute concurrent live dependency probes."""
    db_res, redis_res, vs_res, or_res = await asyncio.gather(
        _probe_database(),
        _probe_redis(),
        _probe_vector_store(deep=deep),
        _probe_openrouter(deep=deep),
        return_exceptions=True
    )

    checks = {
        "database": db_res if not isinstance(db_res, Exception) else {"status": "degraded", "error": str(db_res)},
        "redis": redis_res if not isinstance(redis_res, Exception) else {"status": "degraded", "error": str(redis_res)},
        "vector_store": vs_res if not isinstance(vs_res, Exception) else {"status": "degraded", "error": str(vs_res)},
        "openrouter": or_res if not isinstance(or_res, Exception) else {"status": "degraded", "error": str(or_res)},
    }

    all_healthy = all(c.get("status") == "healthy" for c in checks.values())

    return {
        "status": "healthy" if all_healthy else "degraded",
        "system_status": "optimal" if all_healthy else "degraded",
        "app_name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "checks": checks,
        "gating_limits": {
            "single_limit_inr": settings.transaction_single_limit_inr,
            "daily_cap_inr": settings.transaction_daily_cap_inr
        },
        "inference_params": {
            # The model that actually serves requests without a visitor pick (retired or paid ids fall back to the router).
            "default_model": default_model_id(),
            "temperature": settings.temperature,
            "max_tokens": settings.max_tokens
        },
        "cached_at": time.time()
    }


@router.get("/health/live", summary="Fast O(1) Process Liveness Probe")
async def process_liveness():
    """Decoupled instant process liveness probe returning HTTP 200 without touching external dependencies."""
    return {"status": "alive", "timestamp": time.time()}


@router.get("/health", summary="Service Health & Live Dependency Probes")
async def health_check(deep: bool = False):
    """
    Decoupled service readiness and health check.
    Dependency probe results are cached in Redis (with in-memory fallback) for 300 seconds
    using a non-blocking background refresh lock to protect upstream resources.
    """
    global _LOCAL_HEALTH_CACHE, _LOCAL_HEALTH_CACHE_TIME

    now = time.time()
    cache_key = "health:probes:cached:deep" if deep else "health:probes:cached"
    lock_key = "health:probe:lock:deep" if deep else "health:probe:lock"

    # 1. Fast path: In-memory freshness (< 300s) for standard probes
    if not deep and _LOCAL_HEALTH_CACHE and (now - _LOCAL_HEALTH_CACHE_TIME) < _HEALTH_CACHE_TTL:
        return JSONResponse(status_code=200, content=_LOCAL_HEALTH_CACHE)

    # 2. Redis distributed cache lookup
    redis_client = None
    try:
        redis_client = await get_async_redis_client()
        if redis_client and not deep:
            raw_cached = await redis_client.get(cache_key)
            if raw_cached:
                cached_data = json.loads(raw_cached)
                _LOCAL_HEALTH_CACHE = cached_data
                _LOCAL_HEALTH_CACHE_TIME = now
                return JSONResponse(status_code=200, content=cached_data)
    except Exception:
        pass

    # 3. Non-blocking lock for live probe execution
    lock_acquired = False
    if redis_client:
        try:
            # Atomic setnx with 30s TTL
            lock_acquired = bool(await redis_client.set(lock_key, "1", ex=30, nx=True))
        except Exception:
            lock_acquired = False

    if not lock_acquired and not deep and _LOCAL_HEALTH_CACHE is not None:
        # Return previous cached state while refresh is running in background
        return JSONResponse(status_code=200, content=_LOCAL_HEALTH_CACHE)

    try:
        payload = await _run_live_probes(deep=deep)
        if not deep:
            _LOCAL_HEALTH_CACHE = payload
            _LOCAL_HEALTH_CACHE_TIME = now

        # Persist to Redis for 300s
        if redis_client:
            try:
                await redis_client.setex(cache_key, int(_HEALTH_CACHE_TTL), json.dumps(payload))
            except Exception:
                pass

        return JSONResponse(status_code=200, content=payload)
    finally:
        if redis_client and lock_acquired:
            try:
                await redis_client.delete(lock_key)
            except Exception:
                pass
