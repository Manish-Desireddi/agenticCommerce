"""
services/saga_rollback.py

Persistent, Asynchronous Distributed Saga Coordinator for Agentic Commerce.
Implements Two-Phase Commit and Compensating Transactions across distributed
services (Upstash Redis locks, PostgreSQL Order/Product persistence, Razorpay Gateway).
Dual-writes state transitions to Upstash Redis (low-latency) and PostgreSQL saga_states (durable ACID).
"""

import asyncio
import time
import json
import uuid
import inspect
from typing import List, Callable, Dict, Any, Optional
from core.telemetry import log_debug_telemetry, ExecutionTimer
from core.redis_client import get_sync_redis_client
from database.models import AsyncSessionLocal, SessionLocal, SagaStateRecord
from sqlalchemy import select

COMPENSATION_ATTEMPTS = 3
SETTLED_ORDER_STATES = frozenset({"PAID", "SETTLED"})

_SPEND_REVERT_LUA = (
    "local v = redis.call('GET', KEYS[1]) if not v then return 0 end "
    "local n = tonumber(v) - tonumber(ARGV[1]) if n < 0 then n = 0 end "
    "redis.call('SET', KEYS[1], tostring(n), 'KEEPTTL') return n"
)


class SagaStep:
    """Represents a single forward action paired with its compensating transaction."""
    def __init__(
        self,
        name: str,
        action: Callable,
        compensate: Callable,
        payload: Optional[Dict[str, Any]] = None
    ) -> None:
        self.name = name
        self.action = action
        self.compensate = compensate
        self.payload = payload or {}
        self.executed = False
        self.compensated = False
        self.result: Any = None
        self.error: Optional[str] = None


class SagaTransactionCoordinator:
    """
    Asynchronous Distributed Saga Coordinator with Dual-Write Persistence.
    Coordinates forward multi-step pipelines and guarantees reverse LIFO compensation
    upon any intermediate failure.
    """

    def __init__(
        self,
        transaction_id: Optional[str] = None,
        order_id: Optional[str] = None,
        user_id: Optional[str] = None
    ) -> None:
        self._explicit_id = transaction_id is not None
        self.saga_id = transaction_id or f"saga_{uuid.uuid4().hex[:12]}"
        self.transaction_id = self.saga_id
        self.order_id = order_id
        self.user_id = user_id or "default_user"
        self.steps: List[SagaStep] = []
        self.executed_steps: List[SagaStep] = []
        self.status: str = "PENDING"
        self.redis_key = f"saga:{self.saga_id}"

    def add_step(
        self,
        name: str,
        action: Callable,
        compensate: Callable,
        payload: Optional[Dict[str, Any]] = None
    ) -> None:
        """Appends a new forward action and rollback handler to the saga pipeline."""
        self.steps.append(SagaStep(name=name, action=action, compensate=compensate, payload=payload))

    async def _apersist_state(
        self,
        status: str,
        current_step: Optional[str] = None,
        error: Optional[str] = None,
        receipt: Optional[Dict[str, Any]] = None,
        strict: bool = False
    ) -> None:
        """Dual-writes saga progress asynchronously via AsyncSessionLocal and Redis without event-loop blocking."""
        self.status = status
        steps_summary = [
            {
                "name": s.name,
                "executed": s.executed,
                "compensated": s.compensated,
                "error": s.error
            }
            for s in self.steps
        ]
        steps_json_str = json.dumps(steps_summary)
        receipt_json_str = json.dumps(receipt or {})

        # 1. Fast Upstash Redis State Hash
        try:
            from core.redis_client import get_async_redis_client
            aredis = await get_async_redis_client()
            if aredis:
                state_map = {
                    "saga_id": self.saga_id,
                    "order_id": self.order_id or "",
                    "user_id": self.user_id,
                    "status": status,
                    "current_step": current_step or "",
                    "steps": steps_json_str,
                    "receipt": receipt_json_str,
                    "updated_at": str(time.time())
                }
                await aredis.hset(self.redis_key, mapping=state_map)
                await aredis.expire(self.redis_key, 86400)
        except Exception as r_err:
            log_debug_telemetry("saga_redis_persist_warning", {"error": str(r_err)})

        # 2. Durable PostgreSQL ACID Checkpoint via AsyncSessionLocal
        try:
            async with AsyncSessionLocal() as db:
                res = await db.execute(select(SagaStateRecord).filter(SagaStateRecord.saga_id == self.saga_id))
                existing = res.scalars().first()
                if not existing:
                    record = SagaStateRecord(
                        saga_id=self.saga_id,
                        order_id=self.order_id,
                        user_id=self.user_id,
                        status=status,
                        current_step=current_step,
                        steps_json=steps_json_str,
                        receipt_json=receipt_json_str,
                        error=error
                    )
                    db.add(record)
                else:
                    existing.status = status
                    existing.current_step = current_step
                    existing.steps_json = steps_json_str
                    existing.receipt_json = receipt_json_str
                    existing.error = error
                await db.commit()
        except Exception as db_err:
            log_debug_telemetry("saga_db_persist_warning", {"error": str(db_err)})
            if strict:
                from fastapi import HTTPException
                raise HTTPException(status_code=503, detail="Saga checkpoint store unavailable; refusing to start an unrecoverable saga.")

    def _persist_state(
        self,
        status: str,
        current_step: Optional[str] = None,
        error: Optional[str] = None,
        receipt: Optional[Dict[str, Any]] = None
    ) -> None:
        """Dual-writes saga progress to Upstash Redis and PostgreSQL saga_states."""
        self.status = status
        steps_summary = [
            {
                "name": s.name,
                "executed": s.executed,
                "compensated": s.compensated,
                "error": s.error
            }
            for s in self.steps
        ]
        steps_json_str = json.dumps(steps_summary)
        receipt_json_str = json.dumps(receipt or {})

        # 1. Fast Upstash Redis State Hash
        redis = get_sync_redis_client()
        if redis:
            try:
                state_map = {
                    "saga_id": self.saga_id,
                    "order_id": self.order_id or "",
                    "user_id": self.user_id,
                    "status": status,
                    "current_step": current_step or "",
                    "steps": steps_json_str,
                    "receipt": receipt_json_str,
                    "updated_at": str(time.time())
                }
                redis.hset(self.redis_key, mapping=state_map)
                redis.expire(self.redis_key, 86400)  # 24 hour retention
            except Exception as r_err:
                log_debug_telemetry("saga_redis_persist_warning", {"error": str(r_err)})

        # 2. Durable PostgreSQL ACID Checkpoint
        if SessionLocal is not None:
            try:
                with SessionLocal() as db:
                    existing = db.query(SagaStateRecord).filter(SagaStateRecord.saga_id == self.saga_id).first()
                    if not existing:
                        record = SagaStateRecord(
                            saga_id=self.saga_id,
                            order_id=self.order_id,
                            user_id=self.user_id,
                            status=status,
                            current_step=current_step,
                            steps_json=steps_json_str,
                            receipt_json=receipt_json_str,
                            error=error
                        )
                        db.add(record)
                    else:
                        existing.status = status
                        existing.current_step = current_step
                        existing.steps_json = steps_json_str
                        existing.receipt_json = receipt_json_str
                        existing.error = error
                    db.commit()
            except Exception as db_err:
                log_debug_telemetry("saga_db_persist_warning", {"error": str(db_err)})

    async def _invoke_callable(self, fn: Callable, payload: Dict[str, Any]) -> Any:
        """Executes a function whether it is a synchronous callable or an async coroutine."""
        if inspect.iscoroutinefunction(fn):
            return await fn(**payload)
        res = fn(**payload)
        if inspect.isawaitable(res):
            return await res
        return res

    async def execute(self) -> Dict[str, Any]:
        """
        Executes all registered forward steps sequentially.
        If any step throws, immediately initiates reverse LIFO compensation.
        """
        with ExecutionTimer(f"saga_{self.saga_id}"):
            log_debug_telemetry("saga_execution_started", {"saga_id": self.saga_id, "step_count": len(self.steps)})
            await self._apersist_state(status="RUNNING", strict=True)

            for step in self.steps:
                try:
                    await self._apersist_state(status="RUNNING", current_step=step.name)
                    if callable(step.action):
                        res = await self._invoke_callable(step.action, step.payload)
                        step.result = res
                    step.executed = True
                    self.executed_steps.append(step)
                except Exception as e:
                    step.error = str(e)
                    log_debug_telemetry(
                        "saga_step_failed_triggering_rollback",
                        {"saga_id": self.saga_id, "failed_step": step.name, "error": str(e)}
                    )
                    receipt = await self.rollback(failed_step=step.name, error=str(e))
                    return {
                        "status": "rolled_back" if receipt.get("status") == "COMPENSATED_ROLLED_BACK" else "compensation_failed",
                        "saga_id": self.saga_id,
                        "order_id": self.order_id,
                        "failed_step": step.name,
                        "error": str(e),
                        "receipt": receipt
                    }

            await self._apersist_state(status="COMPLETED")
            log_debug_telemetry("saga_execution_completed", {"saga_id": self.saga_id})
            return {
                "status": "committed",
                "saga_id": self.saga_id,
                "order_id": self.order_id,
                "executed_steps": [s.name for s in self.executed_steps]
            }

    async def rollback(
        self,
        failed_step: Optional[str] = None,
        error: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes compensating transactions in strict reverse (LIFO) order.
        Produces and persists a CompensatedSagaReceipt.
        """
        log_debug_telemetry("saga_rollback_initiated", {"saga_id": self.saga_id, "steps_to_compensate": len(self.executed_steps)})
        await self._apersist_state(status="COMPENSATING", current_step=failed_step, error=error)

        compensated_log: List[Dict[str, Any]] = []
        all_ok = True

        for step in reversed(self.executed_steps):
            entry: Dict[str, Any] = {"step": step.name, "status": "FAILED", "timestamp": time.time(), "attempts": 0}
            if not callable(step.compensate):
                entry["status"] = "SKIPPED"
                compensated_log.append(entry)
                continue
            for attempt in range(1, COMPENSATION_ATTEMPTS + 1):
                entry["attempts"] = attempt
                try:
                    await self._invoke_callable(step.compensate, step.payload)
                    step.compensated = True
                    entry["status"] = "COMPENSATED"
                    entry.pop("error", None)
                    log_debug_telemetry("saga_step_compensated", {"saga_id": self.saga_id, "step": step.name})
                    break
                except Exception as re:
                    entry["error"] = str(re)
                    log_debug_telemetry(
                        "saga_rollback_step_error",
                        {"saga_id": self.saga_id, "step": step.name, "attempt": attempt, "error": str(re)}
                    )
                    if attempt < COMPENSATION_ATTEMPTS:
                        await asyncio.sleep(0.25 * (2 ** (attempt - 1)))
            if entry["status"] != "COMPENSATED":
                all_ok = False
            compensated_log.append(entry)

        final_status = "COMPENSATED_ROLLED_BACK" if all_ok else "COMPENSATION_FAILED"
        receipt = {
            "saga_id": self.saga_id,
            "order_id": self.order_id,
            "failed_step": failed_step,
            "error": error,
            "compensations": compensated_log,
            "status": final_status,
            "timestamp": time.time()
        }

        await self._apersist_state(status=final_status, error=error, receipt=receipt)
        await self._broadcast_step(
            "SAGA_ROLLED_BACK" if all_ok else "SAGA_COMPENSATION_FAILED",
            f"Saga {self.saga_id} rolled back successfully" if all_ok else f"Saga {self.saga_id} compensation incomplete; manual review required",
            receipt,
        )
        return receipt

    async def _broadcast_step(self, step_name: str, message: str, payload: Optional[Dict[str, Any]] = None) -> None:
        """Broadcasts compensation and saga lifecycle steps live over /stream/a2a via redis_bus."""
        from core.redis_bus import redis_bus
        event_data = {
            "event": "saga.compensation_step",
            "type": "saga.compensation_step",
            "saga_id": self.saga_id,
            "order_id": self.order_id,
            "user_id": self.user_id,
            "step": step_name,
            "message": message,
            "timestamp": time.time(),
            "payload": payload or {}
        }
        try:
            await redis_bus.publish(f"a2a:telemetry:{self.user_id}", event_data)
            await redis_bus.publish("a2a:telemetry:global", event_data)
        except Exception as e:
            log_debug_telemetry("saga_broadcast_error", {"error": str(e)})

    async def execute_lifo_compensation(
        self,
        reason: str = "TRANSACTION_ABORTED",
        debited_store_credit_inr: float = 0.0,
        product_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Idempotent, ownership-checked abort of a not-yet-settled checkout:
        (1) release Redis inventory locks, (2) re-credit exactly the store credit the LEDGER shows debited for
        this order and not yet returned, (3) revert the 24h spend atomically (Lua), (4) refund any tranche that
        was really collected, otherwise mark the order ABORTED_COMPENSATED, (5) persist and broadcast the receipt.

        `debited_store_credit_inr` is accepted for API compatibility but IGNORED: a client never decides how much
        credit is returned. Calling this twice returns the stored receipt. A settled order is refused (409): it
        can only be reversed through the resolution flow.
        """
        from datetime import datetime, timezone
        from fastapi import HTTPException
        from core.redis_client import get_async_redis_client
        from database.models import (
            OrderRecord, OrderTrancheRecord, StoreCreditLedgerRecord, AuditRecord, UserSettingRecord,
        )
        from sqlalchemy import func

        if self.order_id and not self._explicit_id:
            self.saga_id = f"comp_{self.order_id}"
            self.redis_key = f"saga:{self.saga_id}"

        async with AsyncSessionLocal() as db:
            prior = (await db.execute(select(SagaStateRecord).where(SagaStateRecord.saga_id == self.saga_id))).scalars().first()
            if prior and prior.status == "COMPENSATED_ROLLED_BACK":
                try:
                    stored = json.loads(prior.receipt_json or "{}")
                except ValueError:
                    stored = {}
                if stored.get("compensations"):
                    return stored

            if self.order_id:
                pre = (await db.execute(select(OrderRecord).where(OrderRecord.order_id == self.order_id))).scalars().first()
                if pre is not None:
                    if pre.user_id != self.user_id:
                        raise HTTPException(status_code=403, detail="This order does not belong to the authenticated user.")
                    if pre.status in SETTLED_ORDER_STATES:
                        raise HTTPException(status_code=409, detail="A settled order cannot be aborted; use the returns and resolution flow.")

        receipt_compensations: List[Dict[str, Any]] = []
        aredis = None
        try:
            aredis = await get_async_redis_client()
        except Exception as e:
            log_debug_telemetry("saga_redis_init_error", {"saga_id": self.saga_id, "error": str(e)})

        # Step 1: release Redis inventory locks
        lock_keys = [
            f"inv_lock:{product_id}" if product_id else None,
            f"lock:order:{self.order_id}" if self.order_id else None,
            f"stock_lock:{product_id}" if product_id else None
        ]
        released_locks = []
        if aredis:
            for lk in lock_keys:
                if lk:
                    try:
                        await aredis.delete(lk)
                        released_locks.append(lk)
                    except Exception as e:
                        log_debug_telemetry("saga_lock_delete_error", {"lock_key": lk, "error": str(e)})
        step_1_info = {"step": "RELEASE_INVENTORY_LOCK", "status": "COMPENSATED", "released_locks": released_locks}
        receipt_compensations.append(step_1_info)
        await self._broadcast_step("INVENTORY_LOCK_RELEASED", f"Released Redis inventory reservation locks: {released_locks}", step_1_info)

        await self._apersist_state(status="COMPENSATING", error=reason)

        # Steps 2-4: one transaction. The order row lock serializes concurrent aborts, so the ledger-derived
        # credit below can never be returned twice.
        recredited_amount = 0.0
        need_reversal = False
        order_status_after: Optional[str] = None
        async with AsyncSessionLocal() as db:
            ord_rec = None
            if self.order_id:
                ord_rec = (await db.execute(
                    select(OrderRecord).where(OrderRecord.order_id == self.order_id).with_for_update()
                )).scalars().first()
                if ord_rec is not None:
                    if ord_rec.user_id != self.user_id:
                        raise HTTPException(status_code=403, detail="This order does not belong to the authenticated user.")
                    if ord_rec.status in SETTLED_ORDER_STATES:
                        raise HTTPException(status_code=409, detail="A settled order cannot be aborted; use the returns and resolution flow.")

                    debited = float((await db.execute(
                        select(func.coalesce(func.sum(StoreCreditLedgerRecord.amount_inr), 0.0)).where(
                            StoreCreditLedgerRecord.user_id == self.user_id,
                            StoreCreditLedgerRecord.reference_id == self.order_id,
                            StoreCreditLedgerRecord.transaction_type == "DEBIT",
                        )
                    )).scalar() or 0.0)
                    returned = float((await db.execute(
                        select(func.coalesce(func.sum(StoreCreditLedgerRecord.amount_inr), 0.0)).where(
                            StoreCreditLedgerRecord.user_id == self.user_id,
                            StoreCreditLedgerRecord.reference_id == self.order_id,
                            StoreCreditLedgerRecord.transaction_type == "CREDIT",
                        )
                    )).scalar() or 0.0)
                    recredited_amount = round(max(0.0, debited - returned), 2)
                    if recredited_amount > 0:
                        db.add(StoreCreditLedgerRecord(
                            id=f"sc_rev_{uuid.uuid4().hex[:10]}",
                            user_id=self.user_id,
                            amount_inr=recredited_amount,
                            transaction_type="CREDIT",
                            reference_id=self.order_id,
                            notes=f"LIFO Saga compensation reversal for {reason}"[:512],
                        ))
                        settings_row = (await db.execute(
                            select(UserSettingRecord).where(UserSettingRecord.user_id == self.user_id).with_for_update()
                        )).scalars().first()
                        if settings_row is not None:
                            settings_row.store_credit_balance_inr = float(settings_row.store_credit_balance_inr or 0.0) + recredited_amount

                    collected = (await db.execute(
                        select(func.count(OrderTrancheRecord.id)).where(
                            OrderTrancheRecord.order_id == self.order_id,
                            OrderTrancheRecord.status == "SETTLED",
                        )
                    )).scalar() or 0
                    need_reversal = collected > 0
                    if not need_reversal:
                        ord_rec.status = "ABORTED_COMPENSATED"
                        ord_rec.delivery_status = "ABORTED"
                        order_status_after = "ABORTED_COMPENSATED"

                    db.add(AuditRecord(
                        audit_id=f"comp_{self.order_id}_{uuid.uuid4().hex[:8]}",
                        order_id=self.order_id,
                        user_id=self.user_id,
                        customer_email=getattr(ord_rec, "customer_email", None),
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        product_id=product_id or getattr(ord_rec, "product_id", None) or "prod_checkout",
                        claim_type="CHECKOUT_COMPENSATION",
                        claim_reason=reason,
                        days_since_delivery=0,
                        decision="ABORTED_COMPENSATED",
                        action_executed="LIFO_SAGA_ROLLBACK",
                        financial_amount_inr=recredited_amount,
                        reasoning_summary=f"Automated LIFO compensation executed. Saga: {self.saga_id}. Reason: {reason}"
                    ))
            await db.commit()

        failed = False
        if need_reversal:
            rev = await reverse_order_payments(self.order_id)
            failed = rev["status"] not in ("reversed", "already_reversed")
            order_status_after = "ROLLED_BACK" if not failed else None
            receipt_compensations.append({
                "step": "REFUND_COLLECTED_TRANCHES",
                "status": "COMPENSATION_FAILED" if failed else "COMPENSATED",
                "refunded": rev.get("refunded", []),
                "error": rev.get("error"),
            })

        # Atomic 24h spend revert (server-side Lua; no read-modify-write race)
        if aredis and recredited_amount > 0:
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            spend_key = f"spend:{self.user_id}:{today_str}"
            try:
                await aredis.eval(_SPEND_REVERT_LUA, 1, spend_key, str(recredited_amount))
            except Exception as e:
                log_debug_telemetry("saga_spend_revert_error", {"key": spend_key, "error": str(e)})

        step_3_info = {"step": "RECREDIT_STORE_CREDIT_AND_SPEND", "status": "COMPENSATED", "recredited_amount": recredited_amount}
        receipt_compensations.append(step_3_info)
        await self._broadcast_step("STORE_CREDIT_REVERTED", f"Recredited INR {recredited_amount:.2f} to store credit ledger and decremented 24h spend", step_3_info)

        step_4_info = {"step": "TRANSITION_ORDER_ABORTED", "status": "COMPENSATION_FAILED" if failed else "COMPENSATED", "order_status": order_status_after}
        receipt_compensations.append(step_4_info)
        await self._broadcast_step("ORDER_ABORTED_COMPENSATED", f"Order {self.order_id} transitioned to {order_status_after}", step_4_info)

        final_status = "COMPENSATION_FAILED" if failed else "COMPENSATED_ROLLED_BACK"
        full_receipt = {
            "saga_id": self.saga_id,
            "order_id": self.order_id,
            "user_id": self.user_id,
            "reason": reason,
            "compensations": receipt_compensations,
            "timestamp": time.time(),
            "status": final_status
        }
        await self._apersist_state(status=final_status, error=reason, receipt=full_receipt)
        return full_receipt

    @classmethod
    def get_saga_state(cls, saga_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves saga state from Redis or PostgreSQL."""
        redis = get_sync_redis_client()
        if redis:
            try:
                data = redis.hgetall(f"saga:{saga_id}")
                if data:
                    return data
            except Exception as e:
                log_debug_telemetry("saga_redis_get_state_error", {"saga_id": saga_id, "error": str(e)})

        if SessionLocal is not None:
            try:
                with SessionLocal() as db:
                    row = db.query(SagaStateRecord).filter(SagaStateRecord.saga_id == saga_id).first()
                    if row:
                        return {
                            "saga_id": row.saga_id,
                            "order_id": row.order_id,
                            "user_id": row.user_id,
                            "status": row.status,
                            "current_step": row.current_step,
                            "steps_json": row.steps_json,
                            "receipt_json": row.receipt_json,
                            "error": row.error,
                            "created_at": str(row.created_at),
                            "updated_at": str(row.updated_at)
                        }
            except Exception as e:
                log_debug_telemetry("saga_db_get_state_error", {"saga_id": saga_id, "error": str(e)})
        return None


async def reverse_order_payments(order_id: str) -> Dict[str, Any]:
    """Refunds exactly the money that was really collected for an order, once.

    Collected money = SETTLED tranches that carry a gateway payment id (pay_*), or, for orders without
    tranches, the order's own captured gateway payment. Each payment is refunded against its own id and
    marked REFUNDED, so a retry never refunds twice. Fails closed: no resolvable gateway payment means
    nothing is refunded and the result is typed `compensation_failed`."""
    from fastapi import HTTPException
    from database.models import OrderRecord, OrderTrancheRecord
    from services.payment_provider import payment_provider

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(OrderRecord).where(OrderRecord.order_id == order_id).with_for_update())
        order = res.scalars().first()
        if order is None:
            return {"status": "compensation_failed", "order_id": order_id, "error": "order_not_found"}
        if order.status == "ROLLED_BACK":
            return {"status": "already_reversed", "order_id": order_id}

        t_res = await db.execute(
            select(OrderTrancheRecord)
            .where(OrderTrancheRecord.order_id == order_id)
            .with_for_update()
        )
        tranches = list(t_res.scalars().all())

        targets: List[Dict[str, Any]] = []
        if tranches:
            for t in tranches:
                if t.status == "SETTLED" and str(t.razorpay_payment_id or "").startswith("pay_"):
                    targets.append({"row": t, "payment_id": t.razorpay_payment_id, "amount": float(t.amount_inr)})
        elif str(order.razorpay_payment_id or "").startswith("pay_"):
            targets.append({"row": None, "payment_id": order.razorpay_payment_id, "amount": float(order.amount_inr or 0.0)})

        refunded: List[Dict[str, Any]] = []
        errors: List[str] = []
        for tgt in targets:
            if tgt["amount"] <= 0.0:
                continue
            try:
                gw = await payment_provider.issue_refund_async(
                    tgt["payment_id"], tgt["amount"],
                    {"reason": "saga_reversal", "order_id": order_id},
                )
            except HTTPException as exc:
                errors.append(f"{tgt['payment_id']}: {exc.detail}")
                continue
            if tgt["row"] is not None:
                tgt["row"].status = "REFUNDED"
            refunded.append({"payment_id": tgt["payment_id"], "amount_inr": tgt["amount"], "refund_id": gw.get("id")})

        for t in tranches:
            if t.status == "PENDING":
                t.status = "CANCELLED"

        if errors or (not tranches and not targets and order.status in ("PAID", "SETTLED")):
            # Money may still be held and nothing (or only part) was returned: keep the order open, commit what succeeded.
            await db.commit()
            return {
                "status": "compensation_failed",
                "order_id": order_id,
                "refunded": refunded,
                "error": "; ".join(errors) if errors else "no_gateway_payment_to_refund",
            }

        order.status = "ROLLED_BACK"
        order.delivery_status = "ROLLED_BACK"
        await db.commit()
    return {
        "status": "reversed",
        "order_id": order_id,
        "refunded": refunded,
        "amount_inr": round(sum(r["amount_inr"] for r in refunded), 2),
    }


async def recover_stuck_sagas(max_age_s: int = 600, limit: int = 20) -> int:
    """Finds sagas left RUNNING / COMPENSATING by a crash and finishes them at the money level.

    Step callables cannot be rebuilt after a restart, so recovery reverses what was really collected for the
    saga's order via `reverse_order_payments`. Only a confirmed reversal closes the saga as rolled back;
    anything else (no order id, order never persisted, gateway error) is marked COMPENSATION_FAILED so it is
    visible for manual review instead of looking healthy. Returns the number of sagas finished."""
    from datetime import datetime, timedelta, timezone

    cutoff = datetime.now(timezone.utc) - timedelta(seconds=max_age_s)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(SagaStateRecord)
            .where(SagaStateRecord.status.in_(("RUNNING", "COMPENSATING")), SagaStateRecord.updated_at < cutoff)
            .limit(limit)
        )).scalars().all()
        targets = [(r.saga_id, r.order_id) for r in rows]

    finished = 0
    for saga_id, order_id in targets:
        outcome = {"status": "compensation_failed", "error": "no_order_to_reverse"}
        if order_id:
            try:
                outcome = await reverse_order_payments(order_id)
            except Exception as exc:
                outcome = {"status": "compensation_failed", "error": str(exc)}
        ok = outcome.get("status") in ("reversed", "already_reversed")
        async with AsyncSessionLocal() as db:
            rec = (await db.execute(select(SagaStateRecord).where(SagaStateRecord.saga_id == saga_id).with_for_update())).scalars().first()
            if rec is not None and rec.status in ("RUNNING", "COMPENSATING"):
                rec.status = "COMPENSATED_ROLLED_BACK" if ok else "COMPENSATION_FAILED"
                rec.error = "RECOVERED_AFTER_CRASH" if ok else f"RECOVERY_FAILED: {outcome.get('error')}"
                rec.receipt_json = json.dumps({"saga_id": saga_id, "order_id": order_id, "recovery": outcome}, default=str)
                await db.commit()
                finished += 1
        log_debug_telemetry("saga_recovered" if ok else "saga_recovery_failed", {"saga_id": saga_id, "order_id": order_id, "outcome": outcome.get("status")})
    return finished
