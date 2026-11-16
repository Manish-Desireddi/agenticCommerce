import time
from collections import OrderedDict
from typing import List, Dict
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse
from core.telemetry import log_debug_telemetry
from api.rate_limiter import get_client_ip, AsyncRedisRateLimiter, BYPASS_PREFIXES, is_protected_route


class InMemorySlidingWindowLimiter:
    """
    Bounded O(1) in-memory sliding-window rate limiter with LRU client eviction.
    Saves Redis round-trips on standard public GET routes on Render's single worker.
    """
    def __init__(self, limit: int = 100, window: int = 60, maxsize: int = 512):
        self.limit = limit
        self.window = window
        self.maxsize = maxsize
        self._clients: OrderedDict[str, List[float]] = OrderedDict()

    def is_allowed(self, client_ip: str) -> bool:
        now = time.time()
        cutoff = now - self.window

        if client_ip in self._clients:
            self._clients.move_to_end(client_ip)
            timestamps = [t for t in self._clients[client_ip] if t > cutoff]
        else:
            timestamps = []

        if len(timestamps) >= self.limit:
            self._clients[client_ip] = timestamps
            return False

        timestamps.append(now)
        self._clients[client_ip] = timestamps

        while len(self._clients) > self.maxsize:
            self._clients.popitem(last=False)

        return True


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        start_time = time.perf_counter()
        response = await call_next(request)
        process_time_ms = (time.perf_counter() - start_time) * 1000.0
        
        response.headers["X-Process-Time-Ms"] = f"{process_time_ms:.2f}"
        
        log_debug_telemetry("http_request", {
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": round(process_time_ms, 2)
        })
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Distributed Redis-backed rate limiting middleware protecting high-value inference endpoints
    with local bounded in-memory sliding window fallback for public/GET routes.
    Allows 100 requests per minute per IP.
    Fails closed on protected inference routes during Redis outages to guard LLM quotas.
    Fails open on standard non-inference routes.
    """
    def __init__(self, app, rate_limit: int = 100, window: int = 60):
        super().__init__(app)
        self.rate_limiter = AsyncRedisRateLimiter(limit=rate_limit, window=window)
        self.in_memory_limiter = InMemorySlidingWindowLimiter(limit=rate_limit, window=window, maxsize=512)

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)
            
        if request.headers.get("upgrade", "").lower() == "websocket":
            return await call_next(request)

        path = request.url.path
        if any(path.startswith(prefix) for prefix in BYPASS_PREFIXES):
            return await call_next(request)
            
        client_ip = get_client_ip(request)
        fail_closed = is_protected_route(path)

        # Standard non-inference GET routes use the in-memory sliding-window counter
        if not fail_closed and request.method == "GET":
            allowed = self.in_memory_limiter.is_allowed(client_ip)
        else:
            allowed = await self.rate_limiter.is_allowed(client_ip, fail_closed=fail_closed)

        if not allowed:
            log_debug_telemetry("rate_limit_exceeded", {"ip": client_ip, "path": request.url.path, "fail_closed": fail_closed})
            if fail_closed:
                from core.redis_client import get_async_redis_client
                redis_c = await get_async_redis_client()
                if not redis_c:
                    return JSONResponse(
                        status_code=503,
                        content={"detail": "Inference rate limiter backend unavailable. Protected route failed closed."}
                    )
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please try again later."}
            )
            
        return await call_next(request)
