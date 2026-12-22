import time
import json
import asyncio
import sys
import inspect
from typing import Dict, Any, Optional
from fastapi import HTTPException, status
from core.telemetry import log_debug_telemetry
from core.redis_client import get_sync_redis_client, get_async_redis_client


def _is_caller_async() -> bool:
    try:
        frame = sys._getframe(2)
        return bool(frame.f_code.co_flags & inspect.CO_COROUTINE)
    except Exception:
        return False


class IdempotencyEngine:
    """
    Fail-closed distributed idempotency engine backed strictly by Upstash Redis.
    Guarantees strict single-execution semantics across multi-instance clusters
    using atomic SET ... NX EX operations. Zero in-memory split-brain bypass.
    """
    def __init__(self, in_progress_ttl_seconds: int = 300, completed_ttl_seconds: int = 86400) -> None:
        # A completed result must outlive client and gateway retries (UPI app round-trips, mobile reconnects,
        # 24h webhook redelivery), or a late retry re-executes the charge. The in-progress marker stays short
        # so a worker that dies mid-request does not block that key for a day.
        self.in_progress_ttl_seconds = in_progress_ttl_seconds
        self.completed_ttl_seconds = completed_ttl_seconds

    async def check_and_set_async(self, key: str, payload_hash: str) -> Dict[str, Any]:
        """Async fail-closed idempotency acquisition via non-blocking Redis client."""
        client = await get_async_redis_client()
        if not client:
            log_debug_telemetry("idempotency_fail_closed_503", {"key": key, "reason": "redis_unavailable"})
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Distributed idempotency store unavailable: Redis cluster unreachable."
            )

        redis_key = f"idempotency:{key}"
        now = time.time()

        try:
            raw = await client.get(redis_key)
            if raw:
                record = json.loads(raw) if isinstance(raw, str) else raw
                if record.get("payload_hash") != payload_hash:
                    return {"status": "mismatch", "message": "Idempotency key reused with different payload."}
                if record.get("status") == "in_progress":
                    return {"status": "in_progress", "message": "Transaction currently processing."}
                if record.get("status") == "completed":
                    return {"status": "cached", "response": record.get("response")}

            new_rec = {
                "payload_hash": payload_hash,
                "status": "in_progress",
                "created_at": now,
                "response": None
            }
            # Atomic set with NX (only if key does not exist) and EX (TTL)
            acquired = await client.set(redis_key, json.dumps(new_rec), nx=True, ex=self.in_progress_ttl_seconds)
            if not acquired:
                # Concurrent race condition: another request set the key in the window between GET and SET
                raw_race = await client.get(redis_key)
                if raw_race:
                    record_race = json.loads(raw_race) if isinstance(raw_race, str) else raw_race
                    if record_race.get("payload_hash") != payload_hash:
                        return {"status": "mismatch", "message": "Idempotency key reused with different payload."}
                    return {"status": "in_progress", "message": "Transaction currently processing."}
                return {"status": "in_progress", "message": "Transaction currently processing."}

            log_debug_telemetry("idempotency_key_acquired_redis_async", {"key": key})
            return {"status": "acquired"}
        except HTTPException:
            raise
        except Exception as e:
            log_debug_telemetry("idempotency_redis_error", {"error": str(e)})
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Distributed idempotency store error: {e}"
            )

    def check_and_set_sync(self, key: str, payload_hash: str) -> Dict[str, Any]:
        """Synchronous fail-closed idempotency acquisition via synchronous Redis client."""
        client = None
        try:
            client = get_sync_redis_client()
        except Exception:
            client = None

        if not client:
            log_debug_telemetry("idempotency_fail_closed_503", {"key": key, "reason": "sync_redis_unavailable"})
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Distributed idempotency store unavailable: Redis cluster unreachable."
            )

        redis_key = f"idempotency:{key}"
        now = time.time()

        try:
            raw = client.get(redis_key)
            if raw:
                record = json.loads(raw) if isinstance(raw, str) else raw
                if record.get("payload_hash") != payload_hash:
                    return {"status": "mismatch", "message": "Idempotency key reused with different payload."}
                if record.get("status") == "in_progress":
                    return {"status": "in_progress", "message": "Transaction currently processing."}
                if record.get("status") == "completed":
                    return {"status": "cached", "response": record.get("response")}

            new_rec = {
                "payload_hash": payload_hash,
                "status": "in_progress",
                "created_at": now,
                "response": None
            }
            acquired = client.set(redis_key, json.dumps(new_rec), nx=True, ex=self.in_progress_ttl_seconds)
            if not acquired:
                raw_race = client.get(redis_key)
                if raw_race:
                    record_race = json.loads(raw_race) if isinstance(raw_race, str) else raw_race
                    if record_race.get("payload_hash") != payload_hash:
                        return {"status": "mismatch", "message": "Idempotency key reused with different payload."}
                    return {"status": "in_progress", "message": "Transaction currently processing."}
                return {"status": "in_progress", "message": "Transaction currently processing."}

            log_debug_telemetry("idempotency_key_acquired_redis_sync", {"key": key})
            return {"status": "acquired"}
        except HTTPException:
            raise
        except Exception as e:
            log_debug_telemetry("idempotency_redis_error", {"error": str(e)})
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Distributed idempotency store error: {e}"
            )

    def check_and_set(self, key: str, payload_hash: str) -> Dict[str, Any]:
        """Unified entrypoint: executes synchronous Redis check and set."""
        return self.check_and_set_sync(key, payload_hash)

    async def commit_async(self, key: str, response: Dict[str, Any]) -> None:
        """Async commit of response payload into Redis."""
        client = await get_async_redis_client()
        if not client:
            return
        redis_key = f"idempotency:{key}"
        try:
            raw = await client.get(redis_key)
            rec = json.loads(raw) if raw else {"payload_hash": "", "created_at": time.time()}
            rec["status"] = "completed"
            rec["response"] = response
            await client.set(redis_key, json.dumps(rec), ex=self.completed_ttl_seconds)
            log_debug_telemetry("idempotency_committed_redis_async", {"key": key})
        except Exception as e:
            log_debug_telemetry("idempotency_commit_error", {"error": str(e)})

    def commit_sync(self, key: str, response: Dict[str, Any]) -> None:
        """Sync commit of response payload into Redis."""
        client = None
        try:
            client = get_sync_redis_client()
        except Exception:
            client = None
        if not client:
            return
        redis_key = f"idempotency:{key}"
        try:
            raw = client.get(redis_key)
            rec = json.loads(raw) if raw else {"payload_hash": "", "created_at": time.time()}
            rec["status"] = "completed"
            rec["response"] = response
            client.set(redis_key, json.dumps(rec), ex=self.completed_ttl_seconds)
            log_debug_telemetry("idempotency_committed_redis_sync", {"key": key})
        except Exception as e:
            log_debug_telemetry("idempotency_commit_error", {"error": str(e)})

    def commit(self, key: str, response: Dict[str, Any]) -> None:
        """Unified entrypoint: executes synchronous commit to distributed Redis store."""
        return self.commit_sync(key, response)

    async def release_async(self, key: str) -> None:
        """Async release of acquired idempotency lock upon failure or abort."""
        client = await get_async_redis_client()
        if not client:
            return
        try:
            await client.delete(f"idempotency:{key}")
            log_debug_telemetry("idempotency_released_async", {"key": key})
        except Exception as e:
            log_debug_telemetry("idempotency_release_error", {"error": str(e)})

    def release_sync(self, key: str) -> None:
        """Sync release of acquired idempotency lock upon failure or abort."""
        client = None
        try:
            client = get_sync_redis_client()
        except Exception:
            client = None
        if not client:
            return
        try:
            client.delete(f"idempotency:{key}")
            log_debug_telemetry("idempotency_released_sync", {"key": key})
        except Exception as e:
            log_debug_telemetry("idempotency_release_error", {"error": str(e)})

    def release(self, key: str) -> None:
        """Unified entrypoint: executes synchronous lock release."""
        return self.release_sync(key)


idempotency_engine = IdempotencyEngine()
