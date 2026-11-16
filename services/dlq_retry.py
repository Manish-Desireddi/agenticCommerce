import time
import json
import asyncio
from typing import Dict, List, Any, Callable
from core.telemetry import log_debug_telemetry
from core.redis_client import get_async_redis_client


class DeadLetterQueueDispatcher:
    """Enterprise Dead-Letter Queue (DLQ) with exponential backoff and Redis queue persistence."""
    def __init__(self, max_retries: int = 3, initial_delay: float = 1.0) -> None:
        self.max_retries = max_retries
        self.initial_delay = initial_delay

    async def execute_with_retry(self, operation_name: str, func: Callable, *args, **kwargs) -> Any:
        delay = self.initial_delay
        last_exception = None

        for attempt in range(1, self.max_retries + 1):
            try:
                if asyncio.iscoroutinefunction(func):
                    return await func(*args, **kwargs)
                else:
                    return func(*args, **kwargs)
            except Exception as e:
                last_exception = e
                log_debug_telemetry("dlq_retry_attempt_failed", {
                    "operation": operation_name,
                    "attempt": attempt,
                    "max_retries": self.max_retries,
                    "error": str(e)
                })
                if attempt < self.max_retries:
                    await asyncio.sleep(delay)
                    delay *= 2.0  # exponential backoff

        # Escalate to DLQ
        dlq_record = {
            "operation": operation_name,
            "failed_at": time.time(),
            "error": str(last_exception),
            "payload": kwargs
        }
        from core.redis_client import get_async_redis_client
        client = await get_async_redis_client()
        if not client:
            raise RuntimeError("Distributed dead letter queue unavailable: Redis client unreachable")

        try:
            await client.lpush("dlq:dead_letters", json.dumps(dlq_record))
            await client.ltrim("dlq:dead_letters", 0, 99)
        except Exception as e:
            raise RuntimeError(f"Failed to persist dead letter to Redis: {e}") from e

        log_debug_telemetry("dlq_item_enqueued", dlq_record)
        raise last_exception

    async def get_dead_letters(self) -> List[Dict[str, Any]]:
        from core.redis_client import get_async_redis_client
        client = await get_async_redis_client()
        if not client:
            raise RuntimeError("Distributed dead letter queue unavailable: Redis client unreachable")

        try:
            raw_items = await client.lrange("dlq:dead_letters", 0, 99)
            if raw_items:
                return [json.loads(i) for i in raw_items]
            return []
        except Exception as e:
            raise RuntimeError(f"Failed to read dead letters from Redis: {e}") from e


dlq_dispatcher = DeadLetterQueueDispatcher()
