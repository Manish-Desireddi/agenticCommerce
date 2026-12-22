import time
import logging
from typing import Optional, Dict, Tuple
from fastapi import Request, HTTPException, status
from core.telemetry import log_debug_telemetry, logger as _log
from core.redis_client import get_async_redis_client

logger = logging.getLogger(__name__)

BYPASS_PREFIXES = (
    "/api/v1/health",
    "/api/v1/stream/a2a",
    "/api/v1/auth/demo",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/static",
    "/favicon.ico"
)

PROTECTED_INFERENCE_ROUTES = (
    "/api/v1/commerce/chat",
    "/api/v1/commerce/negotiate",
    "/api/v1/agents/run",
    "/api/v1/retrieval/query",
    "/api/v1/commerce/create-order",
    "/api/v1/commerce/resolution",
)

def is_protected_route(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in PROTECTED_INFERENCE_ROUTES)


LUA_RATE_LIMIT = """
local c = redis.call('INCR', KEYS[1])
if c == 1 or redis.call('TTL', KEYS[1]) < 0 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return c
"""


def get_client_ip(request: Request) -> str:
    """
    Extract real client IP address checking Cloudflare / proxy headers first,
    then X-Forwarded-For (second-to-last proxy-verified hop or first if single hop),
    and finally request.client.host.
    """
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip and cf_ip.strip():
        return cf_ip.strip()

    true_client_ip = request.headers.get("true-client-ip")
    if true_client_ip and true_client_ip.strip():
        return true_client_ip.strip()

    xff = request.headers.get("x-forwarded-for")
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if len(parts) >= 2:
            return parts[-2]
        elif parts:
            return parts[0]

    x_real_ip = request.headers.get("x-real-ip")
    if x_real_ip and x_real_ip.strip():
        return x_real_ip.strip()

    return request.client.host if request.client else "127.0.0.1"


def get_rate_limit_key(request: Request) -> str:
    """
    Derive partitioned rate limit key: authenticated user UUID if Bearer token present,
    falling back to proxy-safe client IP.
    """
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        try:
            import jwt
            payload = jwt.decode(token, options={"verify_signature": False})
            sub = payload.get("sub") or payload.get("user_id")
            if sub:
                return f"user:{sub}"
        except Exception:
            pass
    client_ip = get_client_ip(request)
    return client_ip


class AsyncRedisRateLimiter:
    """
    Distributed Redis-backed rate limiter with sliding window TTL enforcement
    and non-blocking local token caching for low-latency (<1ms) SLA execution.
    Fails CLOSED on protected routes when Redis is unreachable to protect LLM quotas.
    Fails OPEN on standard non-inference routes.
    """
    def __init__(self, limit: int = 100, window: int = 60) -> None:
        self.limit = limit
        self.window = window
        self._local_counts: Dict[str, Tuple[int, float]] = {}

    async def is_allowed(self, client_key: str, fail_closed: bool = False) -> bool:
        redis_key = f"ratelimit:{client_key}"
        now = time.time()
        local_entry = self._local_counts.get(client_key)
        if local_entry:
            cnt, win_start = local_entry
            if (now - win_start) < self.window:
                if cnt + 1 < self.limit:
                    self._local_counts[client_key] = (cnt + 1, win_start)
                    # Non-blocking async background redis sync
                    async def _sync_redis():
                        try:
                            client = await get_async_redis_client()
                            if client:
                                await client.eval(LUA_RATE_LIMIT, 1, redis_key, self.window)
                        except Exception as exc:
                            _log.warning("rate-limit counter rollback failed: %s", exc)
                    import asyncio
                    asyncio.create_task(_sync_redis())
                    return True
                elif cnt + 1 > self.limit:
                    return False
            else:
                self._local_counts[client_key] = (1, now)
        else:
            self._local_counts[client_key] = (1, now)

        try:
            client = await get_async_redis_client()
            if not client:
                if fail_closed:
                    logger.error(f"Rate limiter fail-closed triggered for client {client_key} (Redis client is None)")
                    return False
                return True

            current_count = await client.eval(LUA_RATE_LIMIT, 1, redis_key, self.window)
            current_count = int(current_count) if current_count is not None else 1
            self._local_counts[client_key] = (current_count, now)

            if current_count > self.limit:
                log_debug_telemetry("rate_limit_exceeded", {"client_key": client_key, "count": current_count})
                return False
            return True
        except Exception as e:
            log_debug_telemetry("redis_ratelimit_transport_degraded", {"error": str(e), "client_key": client_key})
            if fail_closed:
                logger.error(f"Rate limiter fail-closed triggered for client {client_key}: {e}")
                return False
            logger.warning(f"Rate limiter fail-open triggered for {client_key}: {e}")
            return True


rate_limiter = AsyncRedisRateLimiter(limit=100, window=60)
demo_rate_limiter = AsyncRedisRateLimiter(limit=120, window=60)
RedisRateLimiter = AsyncRedisRateLimiter


async def check_rate_limit(request: Request) -> None:
    if request.method == "OPTIONS":
        return
    path = request.url.path
    if any(path.startswith(prefix) for prefix in BYPASS_PREFIXES):
        return

    # Dedicated rate limit check for demo auth
    if path.rstrip("/").endswith("/auth/demo"):
        demo_ip = get_client_ip(request)
        demo_allowed = await demo_rate_limiter.is_allowed(f"auth_demo:{demo_ip}", fail_closed=True)
        if not demo_allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded for demo authentication. Limit is 120 requests per minute."
            )

    client_key = get_rate_limit_key(request)
    fail_closed = is_protected_route(path)
    allowed = await rate_limiter.is_allowed(client_key, fail_closed=fail_closed)
    if not allowed:
        if fail_closed:
            client = await get_async_redis_client()
            if not client:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Inference rate limiter backend unavailable. Protected route failed closed."
                )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests in a short time. Wait a few seconds and try again."
        )
