import json
import time
import uuid
from typing import Any, Dict, Optional, Union
from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from core.telemetry import log_debug_telemetry
from core.redis_client import get_sync_redis_client, get_async_redis_client

ACQUIRE_LOCK_LUA = """
local holds_key = KEYS[1]
local holder = ARGV[1]
local req_qty = tonumber(ARGV[2])
local total_stock = tonumber(ARGV[3])
local now = tonumber(ARGV[4])
local ttl_seconds = tonumber(ARGV[5])
local lock_id = ARGV[6]

local raw_holds = redis.call('HGETALL', holds_key)
local reserved_by_others = 0
local expired = {}

for i = 1, #raw_holds, 2 do
    local k = raw_holds[i]
    local v_str = raw_holds[i+1]
    local success, entry = pcall(cjson.decode, v_str)
    if success and entry and entry.expires_at then
        if tonumber(entry.expires_at) < now then
            table.insert(expired, k)
        else
            if k ~= holder then
                reserved_by_others = reserved_by_others + (tonumber(entry.qty) or 1)
            end
        end
    else
        table.insert(expired, k)
    end
end

for _, exp_k in ipairs(expired) do
    redis.call('HDEL', holds_key, exp_k)
end

if (reserved_by_others + req_qty) <= total_stock then
    local new_entry = {
        qty = req_qty,
        expires_at = now + ttl_seconds,
        lock_id = lock_id,
        holder_id = holder,
        timestamp = now
    }
    redis.call('HSET', holds_key, holder, cjson.encode(new_entry))
    redis.call('EXPIRE', holds_key, ttl_seconds * 2)
    local remaining = total_stock - (reserved_by_others + req_qty)
    return cjson.encode({
        acquired = true,
        lock_id = lock_id,
        holder_id = holder,
        reserved_qty = req_qty,
        expires_in_sec = ttl_seconds,
        available_remaining = remaining
    })
else
    local available_now = total_stock - reserved_by_others
    if available_now < 0 then available_now = 0 end
    return cjson.encode({
        acquired = false,
        reason = "Product " .. tostring(KEYS[1]) .. " has insufficient available stock. Requested: " .. tostring(req_qty) .. ", Reserved: " .. tostring(reserved_by_others) .. ", Available: " .. tostring(available_now) .. " of " .. tostring(total_stock) .. " units.",
        requested_qty = req_qty,
        available_remaining = available_now,
        status_code = 409
    })
end
"""

RELEASE_LOCK_LUA = """
local holds_key = KEYS[1]
local target_holder = ARGV[1]
local lock_id = ARGV[2]
local released = false

if target_holder and #target_holder > 0 then
    local count = redis.call('HDEL', holds_key, target_holder)
    if count > 0 then
        released = true
    end
end

if (not released) and lock_id and #lock_id > 0 then
    local raw_holds = redis.call('HGETALL', holds_key)
    for i = 1, #raw_holds, 2 do
        local k = raw_holds[i]
        local v_str = raw_holds[i+1]
        local success, entry = pcall(cjson.decode, v_str)
        if success and entry and entry.lock_id == lock_id then
            redis.call('HDEL', holds_key, k)
            released = true
            break
        end
    end
end

if KEYS[2] then
    redis.call('DEL', KEYS[2])
end

return released and 1 or 0
"""


class InventoryLockManager:
    """
    Quantity-aware multi-buyer inventory reservation manager.
    Tracks active per-buyer holds in a Redis hash ledger (inv_holds:{product_id})
    via atomic server-side Lua scripts, eliminating TOCTOU race conditions.
    Decoupled async and sync operations guarantee event-loop safety without stack-frame inspection.
    """
    def __init__(self, default_hold_seconds: int = 120) -> None:
        self.default_hold_seconds = default_hold_seconds

    @staticmethod
    def _stock_from_catalog_cache(product_id: str) -> Optional[int]:
        from retrieval.chroma_store import chroma_catalog_store
        prod = chroma_catalog_store.get_product_by_id(product_id)
        if not prod:
            return None
        for field in ("stock_quantity", "stock"):
            if prod.get(field) is not None:
                return int(prod[field])
        return None

    @staticmethod
    def _unresolved_stock(product_id: str, store_error: Optional[BaseException]) -> HTTPException:
        # Never fall back to an assumed quantity: a hold against stock that may not exist is an oversell.
        log_debug_telemetry("inventory_stock_unresolved", {
            "product_id": product_id,
            "store_error": type(store_error).__name__ if store_error else None,
        })
        if store_error is not None:
            return HTTPException(status_code=503, detail="Inventory is temporarily unavailable. Please try again shortly.")
        return HTTPException(status_code=404, detail=f"Product {product_id} is not in the catalog.")

    def _get_stock_quantity(self, product_id: str) -> int:
        """Authoritative stock from PostgreSQL, then the catalog cache; raises when neither knows the SKU."""
        store_error: Optional[BaseException] = None
        try:
            from database.models import SessionLocal, ProductRecord
            if SessionLocal is not None:
                with SessionLocal() as db:
                    p = db.query(ProductRecord).filter(ProductRecord.id == product_id).first()
                    if p and p.stock_quantity is not None:
                        return int(p.stock_quantity)
        except Exception as exc:
            store_error = exc
        try:
            stock = self._stock_from_catalog_cache(product_id)
            if stock is not None:
                return stock
        except Exception as exc:
            store_error = store_error or exc
        raise self._unresolved_stock(product_id, store_error)

    async def _get_stock_quantity_async(self, product_id: str) -> int:
        """Async variant of _get_stock_quantity via AsyncSessionLocal."""
        store_error: Optional[BaseException] = None
        try:
            from database.models import AsyncSessionLocal, ProductRecord
            from sqlalchemy import select
            if AsyncSessionLocal is not None:
                async with AsyncSessionLocal() as db:
                    q = await db.execute(select(ProductRecord).where(ProductRecord.id == product_id))
                    p = q.scalars().first()
                    if p and p.stock_quantity is not None:
                        return int(p.stock_quantity)
        except Exception as exc:
            store_error = exc
        try:
            stock = self._stock_from_catalog_cache(product_id)
            if stock is not None:
                return stock
        except Exception as exc:
            store_error = store_error or exc
        raise self._unresolved_stock(product_id, store_error)

    def _prepare_params(
        self,
        product_id: str,
        quantity: Any = 1,
        holder_id: Optional[str] = None,
        available_stock: Optional[int] = None,
        hold_seconds: Optional[int] = None,
        user_id: Optional[str] = None,
    ):
        if isinstance(quantity, str) and not quantity.isdigit():
            effective_holder = holder_id or user_id or quantity
            req_qty = 1
        else:
            try:
                req_qty = int(quantity)
            except (ValueError, TypeError):
                req_qty = 1
            effective_holder = holder_id or user_id or "default"

        ttl_seconds = hold_seconds if hold_seconds is not None else self.default_hold_seconds
        now = time.time()
        lock_id = f"lock_{uuid.uuid4().hex[:8]}"
        total_stock = (
            available_stock
            if available_stock is not None
            else self._get_stock_quantity(product_id)
        )
        holds_key = f"inv_holds:{product_id}"
        return holds_key, effective_holder, req_qty, total_stock, now, ttl_seconds, lock_id

    async def _prepare_params_async(
        self,
        product_id: str,
        quantity: Any = 1,
        holder_id: Optional[str] = None,
        available_stock: Optional[int] = None,
        hold_seconds: Optional[int] = None,
        user_id: Optional[str] = None,
    ):
        if isinstance(quantity, str) and not quantity.isdigit():
            effective_holder = holder_id or user_id or quantity
            req_qty = 1
        else:
            try:
                req_qty = int(quantity)
            except (ValueError, TypeError):
                req_qty = 1
            effective_holder = holder_id or user_id or "default"

        ttl_seconds = hold_seconds if hold_seconds is not None else self.default_hold_seconds
        now = time.time()
        lock_id = f"lock_{uuid.uuid4().hex[:8]}"
        total_stock = (
            available_stock
            if available_stock is not None
            else await self._get_stock_quantity_async(product_id)
        )
        holds_key = f"inv_holds:{product_id}"
        return holds_key, effective_holder, req_qty, total_stock, now, ttl_seconds, lock_id

    async def acquire_lock_async(
        self,
        product_id: str,
        quantity: Any = 1,
        holder_id: Optional[str] = None,
        available_stock: Optional[int] = None,
        hold_seconds: Optional[int] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically reserve quantity for a buyer via async Redis Lua script without blocking the event loop."""
        holds_key, effective_holder, req_qty, total_stock, now, ttl_seconds, lock_id = await self._prepare_params_async(
            product_id, quantity, holder_id, available_stock, hold_seconds, user_id
        )
        client = await get_async_redis_client()
        if not client:
            raise HTTPException(status_code=503, detail="Distributed inventory lock service unavailable: Redis unreachable")

        try:
            raw_res = await client.eval(
                ACQUIRE_LOCK_LUA,
                1,
                holds_key,
                effective_holder,
                req_qty,
                total_stock,
                now,
                ttl_seconds,
                lock_id
            )
            res = json.loads(raw_res) if isinstance(raw_res, str) else raw_res
            log_debug_telemetry("inventory_hold_lua_result_async", {
                "product_id": product_id,
                "holder_id": effective_holder,
                "res": res
            })
            return res
        except HTTPException:
            raise
        except Exception as e:
            log_debug_telemetry("inventory_lock_error", {"error": str(e)})
            raise HTTPException(status_code=503, detail=f"Distributed inventory lock service unavailable: {e}")

    def acquire_lock_sync(
        self,
        product_id: str,
        quantity: Any = 1,
        holder_id: Optional[str] = None,
        available_stock: Optional[int] = None,
        hold_seconds: Optional[int] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically reserve quantity for a buyer via synchronous Redis Lua script."""
        holds_key, effective_holder, req_qty, total_stock, now, ttl_seconds, lock_id = self._prepare_params(
            product_id, quantity, holder_id, available_stock, hold_seconds, user_id
        )
        client = get_sync_redis_client()
        if not client:
            raise HTTPException(status_code=503, detail="Distributed inventory lock service unavailable: Redis unreachable")

        try:
            raw_res = client.eval(
                ACQUIRE_LOCK_LUA,
                1,
                holds_key,
                effective_holder,
                req_qty,
                total_stock,
                now,
                ttl_seconds,
                lock_id
            )
            res = json.loads(raw_res) if isinstance(raw_res, str) else raw_res
            log_debug_telemetry("inventory_hold_lua_result_sync", {
                "product_id": product_id,
                "holder_id": effective_holder,
                "res": res
            })
            return res
        except HTTPException:
            raise
        except Exception as e:
            log_debug_telemetry("inventory_lock_error", {"error": str(e)})
            raise HTTPException(status_code=503, detail=f"Distributed inventory lock service unavailable: {e}")

    def acquire_lock(
        self,
        product_id: str,
        quantity: Any = 1,
        holder_id: Optional[str] = None,
        available_stock: Optional[int] = None,
        hold_seconds: Optional[int] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Synchronous entrypoint delegating strictly to acquire_lock_sync."""
        return self.acquire_lock_sync(
            product_id, quantity, holder_id, available_stock, hold_seconds, user_id
        )

    async def availability_async(self, product_id: str) -> Dict[str, Any]:
        """Stock a shopper can still buy: authoritative stock minus unexpired holds. Read-only; raises like a hold would
        when the SKU or the stock store is unknown. A Redis outage is reported as unknown holds, not as zero."""
        total = await self._get_stock_quantity_async(product_id)
        reserved, active, holds_known = 0, 0, True
        try:
            client = await get_async_redis_client()
            raw = await client.hgetall(f"inv_holds:{product_id}") if client else {}
            now = time.time()
            for value in (raw or {}).values():
                try:
                    entry = json.loads(value)
                except (TypeError, ValueError):
                    continue
                if float(entry.get("expires_at") or 0) >= now:
                    active += 1
                    reserved += int(entry.get("qty") or 1)
        except Exception as exc:
            holds_known = False
            log_debug_telemetry("inventory_availability_holds_unknown", {"product_id": product_id, "error": type(exc).__name__})
        available = max(0, total - reserved)
        return {
            "total_stock": total,
            "available_stock": available,
            "active_locks": active,
            "holds_known": holds_known,
            "low_stock_warning": 0 < available <= 3,
        }

    async def release_lock_async(
        self,
        product_id: str,
        lock_id: Optional[str] = None,
        holder_id: Optional[str] = None,
    ) -> bool:
        """Atomically release held reservation via async Redis Lua script."""
        client = await get_async_redis_client()
        if not client:
            raise HTTPException(status_code=503, detail="Distributed inventory lock service unavailable: Redis unreachable")

        holds_key = f"inv_holds:{product_id}"
        legacy_key = f"inv_lock:{product_id}"
        target_holder = holder_id or lock_id or ""
        target_lock = lock_id or ""

        try:
            raw_res = await client.eval(
                RELEASE_LOCK_LUA,
                2,
                holds_key,
                legacy_key,
                target_holder,
                target_lock
            )
            released = bool(raw_res)
            log_debug_telemetry("inventory_hold_released_async", {
                "product_id": product_id,
                "lock_id": lock_id,
                "holder_id": holder_id,
                "released": released
            })
            return True
        except HTTPException:
            raise
        except Exception as e:
            log_debug_telemetry("inventory_lock_release_error", {"error": str(e)})
            raise HTTPException(status_code=503, detail=f"Distributed inventory lock service unavailable: {e}")

    def release_lock_sync(
        self,
        product_id: str,
        lock_id: Optional[str] = None,
        holder_id: Optional[str] = None,
    ) -> bool:
        """Atomically release held reservation via synchronous Redis Lua script."""
        client = get_sync_redis_client()
        if not client:
            raise HTTPException(status_code=503, detail="Distributed inventory lock service unavailable: Redis unreachable")

        holds_key = f"inv_holds:{product_id}"
        legacy_key = f"inv_lock:{product_id}"
        target_holder = holder_id or lock_id or ""
        target_lock = lock_id or ""

        try:
            raw_res = client.eval(
                RELEASE_LOCK_LUA,
                2,
                holds_key,
                legacy_key,
                target_holder,
                target_lock
            )
            released = bool(raw_res)
            log_debug_telemetry("inventory_hold_released_sync", {
                "product_id": product_id,
                "lock_id": lock_id,
                "holder_id": holder_id,
                "released": released
            })
            return True
        except HTTPException:
            raise
        except Exception as e:
            log_debug_telemetry("inventory_lock_release_error", {"error": str(e)})
            raise HTTPException(status_code=503, detail=f"Distributed inventory lock service unavailable: {e}")

    def release_lock(
        self,
        product_id: str,
        lock_id: Optional[str] = None,
        holder_id: Optional[str] = None,
    ) -> bool:
        """Synchronous entrypoint delegating strictly to release_lock_sync."""
        return self.release_lock_sync(product_id, lock_id, holder_id)


inventory_lock_manager = InventoryLockManager()


async def acquire_advisory_xact_lock(db: AsyncSession, product_id: str) -> bool:
    """
    Acquire a PostgreSQL transactional advisory lock for product_id using 64-bit hashtext.
    Automatically released upon transaction commit or rollback.
    """
    try:
        stmt = select(func.pg_try_advisory_xact_lock(func.hashtext(product_id)))
        result = await db.execute(stmt)
        locked = bool(result.scalar())
        log_debug_telemetry("pg_advisory_xact_lock_attempt", {
            "product_id": product_id,
            "acquired": locked
        })
        return locked
    except Exception as e:
        log_debug_telemetry("pg_advisory_xact_lock_error", {
            "product_id": product_id,
            "error": str(e)
        })
        return False


def acquire_advisory_xact_lock_sync(db: Session, product_id: str) -> bool:
    """
    Synchronous variant to acquire a PostgreSQL transactional advisory lock.
    """
    try:
        stmt = select(func.pg_try_advisory_xact_lock(func.hashtext(product_id)))
        result = db.execute(stmt)
        locked = bool(result.scalar())
        log_debug_telemetry("pg_advisory_xact_lock_sync_attempt", {
            "product_id": product_id,
            "acquired": locked
        })
        return locked
    except Exception as e:
        log_debug_telemetry("pg_advisory_xact_lock_sync_error", {
            "product_id": product_id,
            "error": str(e)
        })
        return False
