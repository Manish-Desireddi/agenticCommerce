"""Small in-process TTL cache for read-mostly lookups on the request path.

Render -> Supabase round trips cost 200ms+ each, so repeat reads of slow-changing rows (unit cost, catalog row,
alternatives) are served from memory for a short window. Only successful loads are stored; callers that mutate
the underlying row must call `invalidate`.
"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Dict, Hashable, Tuple


class TTLCache:
    def __init__(self, ttl_s: float, max_entries: int = 2048) -> None:
        self._ttl = ttl_s
        self._max = max_entries
        self._store: Dict[Hashable, Tuple[float, Any]] = {}

    def get(self, key: Hashable) -> Any:
        hit = self._store.get(key)
        if hit is None:
            return None
        if hit[0] < time.monotonic():
            self._store.pop(key, None)
            return None
        return hit[1]

    def put(self, key: Hashable, value: Any) -> None:
        if len(self._store) >= self._max:
            # Drop the soonest-to-expire entry; O(n) but only on overflow.
            self._store.pop(min(self._store, key=lambda k: self._store[k][0]), None)
        self._store[key] = (time.monotonic() + self._ttl, value)

    def invalidate(self, key: Hashable) -> None:
        self._store.pop(key, None)

    async def get_or_load(self, key: Hashable, loader: Callable[[], Awaitable[Any]]) -> Any:
        cached = self.get(key)
        if cached is not None:
            return cached
        value = await loader()
        if value is not None:
            self.put(key, value)
        return value
