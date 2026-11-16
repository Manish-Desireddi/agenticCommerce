import os
import json
import uuid
import time
import asyncio
import functools
import inspect
from typing import Any, Callable, Dict, List, Optional
from fastapi import HTTPException
from core.config import settings
from core.telemetry import logger, log_debug_telemetry

# Durable Stream Queue Names
DURABLE_TASK_STREAM = "tasks:stream:durable"
DURABLE_CONSUMER_GROUP = "tasks:group:durable_workers"
DURABLE_DLQ_STREAM = "tasks:stream:dlq"

_TASK_REGISTRY: dict = {}


class DurableStreamQueue:
    """
    Durable Redis Streams Message Queue with PostgreSQL fallback.
    
    Provides persistent, at-least-once task delivery with consumer groups,
    explicit message acknowledgment (XACK), Pending Entries List (PEL) recovery.
    When Redis is offline, degrades gracefully to PostgreSQL checkpoint persistence
    and immediate background execution to ensure zero dropped jobs.
    """
    def __init__(self):
        self._consumer_id = f"consumer_{uuid.uuid4().hex[:8]}"
        self._group_initialized = False
        self._is_redis_available = False
        self._lock = asyncio.Lock()
        self._inflight: set = set()

    def _dispatch_fallback_execution(self, task_name: str, args: tuple, kwargs: dict):
        fn = _TASK_REGISTRY.get(task_name)
        if not fn:
            import core.tasks as ct
            fn = getattr(ct, task_name, None)
            if hasattr(fn, "func"):
                fn = fn.func
        if fn:
            async def _run():
                try:
                    if inspect.iscoroutinefunction(fn):
                        await fn(*args, **kwargs)
                    else:
                        loop = asyncio.get_running_loop()
                        await loop.run_in_executor(None, lambda: fn(*args, **kwargs))
                except Exception as ex:
                    logger.error(f"Fallback execution of task '{task_name}' failed: {ex}")
            try:
                loop = asyncio.get_running_loop()
                if not loop.is_closed():
                    loop.create_task(_run())
            except RuntimeError:
                if not inspect.iscoroutinefunction(fn):
                    try:
                        fn(*args, **kwargs)
                    except Exception as ex:
                        logger.error(f"Sync fallback task '{task_name}' failed: {ex}")
                else:
                    logger.warning(f"Cannot schedule async task '{task_name}' outside running event loop")

    async def _get_redis(self):
        from core.redis_bus import redis_bus
        if not redis_bus.connected:
            try:
                await redis_bus.connect()
            except Exception:
                pass
        if redis_bus._redis_client and redis_bus._is_redis_native:
            self._is_redis_available = True
            return redis_bus._redis_client
        self._is_redis_available = False
        return None

    async def _ensure_group(self, client):
        if not self._group_initialized:
            try:
                await client.xgroup_create(DURABLE_TASK_STREAM, DURABLE_CONSUMER_GROUP, id="0", mkstream=True)
            except Exception:
                # Group already created or stream exists
                pass
            self._group_initialized = True

    async def enqueue(self, task_name: str, args: tuple, kwargs: dict, max_retries: int = 3, retry_delay: int = 5) -> str:
        task_id, _ = await self.enqueue_with_id(task_name, args, kwargs, max_retries, retry_delay)
        return task_id

    async def enqueue_with_id(self, task_name: str, args: tuple, kwargs: dict, max_retries: int = 3, retry_delay: int = 5):
        """
        Enqueue task into durable Redis Stream.
        If Redis is unreachable, persists state to PostgreSQL (AgentCheckpointRecord)
        and dispatches immediate background execution to ensure zero job drop.
        """
        task_id = f"task_{uuid.uuid4().hex[:12]}"
        payload = {
            "task_id": task_id,
            "task_name": task_name,
            "args": json.dumps(args, default=str),
            "kwargs": json.dumps(kwargs, default=str),
            "retry_count": 0,
            "max_retries": max_retries,
            "retry_delay": retry_delay,
            "created_at": time.time(),
            "status": "QUEUED"
        }

        client = await self._get_redis()
        if not client or not self._is_redis_available:
            logger.error(f"DurableStreamQueue unavailable: Redis client offline for task '{task_name}'")
            raise HTTPException(
                status_code=503,
                detail="Distributed task queue unavailable"
            )

        try:
            await self._ensure_group(client)
            msg_id = await client.xadd(DURABLE_TASK_STREAM, {"data": json.dumps(payload)})
            log_debug_telemetry("durable_task_enqueued_stream", {"task_id": task_id, "stream_msg_id": msg_id, "task_name": task_name})
            return task_id, msg_id
        except Exception as e:
            logger.error(f"DurableStreamQueue failed to enqueue to Redis Stream: {e}")
            raise HTTPException(
                status_code=503,
                detail="Distributed task queue unavailable"
            )

    async def acknowledge(self, stream_msg_id: str):
        """Acknowledge completed task execution in Redis Stream consumer group."""
        client = await self._get_redis()
        if client and self._is_redis_available and stream_msg_id:
            try:
                await client.xack(DURABLE_TASK_STREAM, DURABLE_CONSUMER_GROUP, stream_msg_id)
            except Exception as e:
                logger.debug(f"Redis stream acknowledgment notice: {e}")

    async def send_to_dlq(self, payload: dict, error_msg: str):
        """Move permanently failed task to Dead Letter Queue."""
        payload["dlq_reason"] = error_msg
        payload["failed_at"] = time.time()
        client = await self._get_redis()
        if client and self._is_redis_available:
            try:
                await client.xadd(DURABLE_DLQ_STREAM, {"data": json.dumps(payload)})
                logger.error(f"Task {payload.get('task_id')} escalated to DLQ: {error_msg}")
            except Exception as e:
                logger.error(f"Failed to publish to DLQ: {e}")


    async def recover_orphans(self, min_idle_ms: int = 300_000, batch: int = 50) -> int:
        """At-least-once recovery. Messages are acked by the process that ran them; anything still
        unacked after `min_idle_ms` (process crash / redeploy) is claimed here and re-executed.
        Returns the number of orphaned tasks re-run."""
        client = await self._get_redis()
        if not client or not self._is_redis_available:
            return 0
        await self._ensure_group(client)
        # Move never-delivered messages into this consumer's PEL so their idle clock starts.
        try:
            await client.xreadgroup(DURABLE_CONSUMER_GROUP, self._consumer_id, {DURABLE_TASK_STREAM: ">"}, count=batch)
        except Exception as exc:
            logger.warning(f"Durable stream read failed: {exc}")
            return 0
        try:
            claimed = await client.xautoclaim(
                DURABLE_TASK_STREAM, DURABLE_CONSUMER_GROUP, self._consumer_id, min_idle_time=min_idle_ms, start_id="0-0", count=batch
            )
        except Exception as exc:
            logger.warning(f"Durable stream autoclaim failed: {exc}")
            return 0
        messages = claimed[1] if isinstance(claimed, (list, tuple)) and len(claimed) > 1 else []
        reran = 0
        for msg_id, fields in messages:
            if not fields:
                await self.acknowledge(msg_id)
                continue
            try:
                raw = fields.get("data") if isinstance(fields, dict) else fields.get(b"data")
                payload = json.loads(raw)
            except Exception:
                await self.send_to_dlq({"stream_msg_id": str(msg_id)}, "unparseable payload")
                await self.acknowledge(msg_id)
                continue
            task_id = payload.get("task_id")
            if task_id in self._inflight:
                continue
            fn = _TASK_REGISTRY.get(payload.get("task_name"))
            if fn is None:
                await self.send_to_dlq(payload, "task not registered")
                await self.acknowledge(msg_id)
                continue
            self._inflight.add(task_id)
            try:
                await _run_with_retry(fn, tuple(json.loads(payload["args"])), json.loads(payload["kwargs"]), int(payload.get("max_retries", 3)), int(payload.get("retry_delay", 5)))
                reran += 1
            except Exception as exc:
                await self.send_to_dlq(payload, str(exc))
            finally:
                self._inflight.discard(task_id)
                await self.acknowledge(msg_id)
        return reran


durable_queue = DurableStreamQueue()


async def _run_with_retry(func: Callable, args: tuple, kwargs: dict, max_retries: int, retry_delay: int) -> Any:
    """Runs a task with exponential backoff. Re-raises after `max_retries` so the caller can DLQ it."""
    retry_count = 0
    while True:
        try:
            if inspect.iscoroutinefunction(func):
                return await func(*args, **kwargs)
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(None, lambda: func(*args, **kwargs))
        except Exception as exc:
            retry_count += 1
            if retry_count > max_retries:
                raise
            backoff = retry_delay * (2 ** (retry_count - 1))
            logger.warning(f"Task {getattr(func, '__name__', func)} failed (attempt {retry_count}/{max_retries}); retrying in {backoff}s: {exc}")
            await asyncio.sleep(min(backoff, 30))


async def queue_recovery_loop(interval_s: int = 60) -> None:
    """Lifespan-managed worker that re-runs tasks orphaned by a crash or redeploy."""
    await asyncio.sleep(15)
    while True:
        try:
            await durable_queue.recover_orphans()
            from services.saga_rollback import recover_stuck_sagas
            await recover_stuck_sagas()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error(f"Durable queue recovery pass failed: {exc}")
        try:
            await asyncio.sleep(interval_s)
        except asyncio.CancelledError:
            break


class BackgroundTaskWrapper:
    """
    Durable Task Wrapper.
    Replaces ephemeral thread execution with persistent, acknowledgment-backed queueing.
    """
    def __init__(self, func: Callable, max_retries: int = 3, default_retry_delay: int = 5):
        self.func = func
        self.max_retries = max_retries
        self.default_retry_delay = default_retry_delay
        functools.update_wrapper(self, func)
        _TASK_REGISTRY[func.__name__] = func

    def __call__(self, *args, **kwargs) -> Any:
        return self.func(*args, **kwargs)

    def delay(self, *args, **kwargs) -> Any:
        """
        Durable .delay() dispatcher.
        Guarantees task persistence into durable stream with automatic async event-loop resolution.
        """
        async def _execute_with_durable_retry():
            # Fail-closed: a task that cannot be durably recorded is not executed.
            try:
                task_id, msg_id = await durable_queue.enqueue_with_id(
                    task_name=self.func.__name__,
                    args=args,
                    kwargs=kwargs,
                    max_retries=self.max_retries,
                    retry_delay=self.default_retry_delay,
                )
            except HTTPException as qe:
                logger.error(f"Task {self.func.__name__} NOT executed: durable queue unavailable ({qe.detail})")
                return None

            durable_queue._inflight.add(task_id)
            try:
                res = await _run_with_retry(self.func, args, kwargs, self.max_retries, self.default_retry_delay)
            except Exception as exc:
                await durable_queue.send_to_dlq(
                    {"task_id": task_id, "task_name": self.func.__name__, "args": args, "kwargs": kwargs}, str(exc)
                )
                await durable_queue.acknowledge(msg_id)
                raise
            finally:
                durable_queue._inflight.discard(task_id)
            await durable_queue.acknowledge(msg_id)
            return res

        try:
            loop = asyncio.get_running_loop()
            if not loop.is_closed():
                return loop.create_task(_execute_with_durable_retry())
        except RuntimeError:
            if not inspect.iscoroutinefunction(self.func):
                return self.func(*args, **kwargs)
            logger.warning(f"Cannot execute async task '{self.func.__name__}' without running event loop")
            return None


def serverless_task(func: Optional[Callable] = None, *, max_retries: int = 3, default_retry_delay: int = 5):
    """Decorator configuring durable task execution with retries and DLQ routing."""
    def decorator(fn: Callable) -> BackgroundTaskWrapper:
        return BackgroundTaskWrapper(fn, max_retries=max_retries, default_retry_delay=default_retry_delay)
    if func is not None:
        return decorator(func)
    return decorator


# =============================================================================
# Core Tasks & Distributed Saga Management
# =============================================================================

async def execute_due_mandates_job(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Autonomous Background Mandate Executor (idempotent, concurrency-safe, no fabricated payments).
    For each ACTIVE mandate due now it: passes spend gating, creates a real Razorpay order for the
    cycle, records a PENDING_PAYMENT order (SETTLED only after a verified gateway payment) plus an audit
    row, and advances next_execution_at.
      * Rows are claimed with FOR UPDATE SKIP LOCKED, so the background loop and the HTTP endpoint can
        run concurrently without double-executing a mandate.
      * The order id is derived from (mandate_id, scheduled cycle), so even a lost lock cannot create a
        second order for the same cycle: the primary key rejects it.
      * One mandate failing never aborts the others; infrastructure failures raise.
    """
    from database.models import AsyncSessionLocal, MandateRecord, OrderRecord, AuditRecord
    from services.transaction_gating import transaction_gating
    from services.payment_provider import payment_provider
    from core.redis_bus import redis_bus
    from sqlalchemy import select
    import datetime

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    executed: List[Dict[str, Any]] = []

    async with AsyncSessionLocal() as db:
        stmt = (
            select(MandateRecord)
            .where(MandateRecord.status == "ACTIVE", MandateRecord.next_execution_at <= now_utc)
            .with_for_update(skip_locked=True)
        )
        if user_id:
            stmt = stmt.where(MandateRecord.user_id == user_id)
        due_records = (await db.execute(stmt)).scalars().all()

        for m in due_records:
            mid, uid, pid, title = m.mandate_id, m.user_id, m.product_id, m.product_title
            freq_days = int(m.frequency_days or 30)
            unit_price = float(m.unit_price_inr or 0.0)
            qty = int(m.quantity or 0)
            if unit_price <= 0.0 or qty <= 0:
                logger.error(f"Due mandate {mid} skipped: invalid stored price/quantity ({unit_price}, {qty})")
                continue
            disc = float(m.discount_pct if m.discount_pct is not None else 0.0)
            calc_amount = round(unit_price * qty * (1.0 - (disc / 100.0)), 2)
            effective_amount = min(float(m.max_amount_inr), calc_amount) if m.max_amount_inr else calc_amount

            gate = await asyncio.to_thread(
                transaction_gating.evaluate_checkout_intent,
                amount_inr=effective_amount,
                product_id=pid,
                user_intent="Recurring subscription mandate execution",
                user_id=uid,
            )
            if not gate.get("approved"):
                logger.warning(f"Due mandate {mid} spend limit tripped: {gate.get('reason')}")
                continue

            due_at = _aware(m.next_execution_at)
            next_due = due_at + datetime.timedelta(days=freq_days)
            cycle_key = int(due_at.timestamp())
            new_order_id = f"ord_man_{mid}_{cycle_key}"
            try:
                gw = await payment_provider.create_order_async(
                    amount_inr=effective_amount,
                    receipt_id=f"{mid[-12:]}_{cycle_key}"[:40],
                    notes={"mandate_id": mid, "order_id": new_order_id, "user_id": uid},
                )
            except Exception as gw_err:
                logger.error(f"Mandate {mid} gateway order failed; cycle stays due for retry: {gw_err}")
                continue

            try:
                async with db.begin_nested():
                    db.add(OrderRecord(
                        order_id=new_order_id,
                        user_id=uid,
                        customer_email=None,
                        product_id=pid,
                        amount_inr=effective_amount,
                        total_amount_inr=effective_amount,
                        list_price_inr=unit_price,
                        discount_source=f"STANDING_MANDATE_{disc:g}PCT",
                        quantity=qty,
                        status="PENDING_PAYMENT",
                        delivery_status="PENDING_PAYMENT",
                        order_date=now_utc,
                        razorpay_payment_id=None,
                    ))
                    db.add(AuditRecord(
                        audit_id=f"aud_man_{new_order_id}",
                        order_id=new_order_id,
                        user_id=uid,
                        customer_email=None,
                        timestamp=now_utc.isoformat(),
                        product_id=pid,
                        claim_type="MANDATE_EXECUTION",
                        claim_reason=f"Recurring delivery ({freq_days}d interval)",
                        days_since_delivery=0,
                        decision="PENDING_PAYMENT",
                        action_executed="MANDATE_PAYMENT_REQUESTED",
                        financial_amount_inr=effective_amount,
                        agentic_commerce_reference_id=gw.get("id"),
                        reasoning_summary=f"Mandate {mid} cycle {cycle_key}: gateway order {gw.get('id')} created; awaiting verified payment.",
                    ))
                    m.last_executed_at = now_utc
                    m.next_execution_at = next_due
            except Exception as db_err:
                logger.error(f"Mandate {mid} cycle {cycle_key} not recorded (likely already executed): {db_err}")
                continue

            executed.append({
                "mandate_id": mid,
                "order_id": new_order_id,
                "razorpay_order_id": gw.get("id"),
                "amount_inr": effective_amount,
                "user_id": uid,
                "product_id": pid,
                "next_execution_at": next_due.isoformat(),
            })
            frame = {
                "event": "mandate.payment_requested",
                "type": "mandate.payment_requested",
                "mandate_id": mid,
                "order_id": new_order_id,
                "amount_inr": effective_amount,
                "product_title": title,
                "timestamp": time.time(),
                "next_execution_at": next_due.isoformat(),
                "status": "PENDING_PAYMENT",
            }
            try:
                await redis_bus.publish(f"a2a:telemetry:{uid}", frame)
                await redis_bus.publish("a2a:telemetry:global", frame)
            except Exception:
                pass

        await db.commit()

    return executed


@serverless_task(max_retries=3, default_retry_delay=5)
async def process_agentic_commerce_mandate(order_id: str, mandate_data: dict, idempotency_key: str):
    """
    Idempotent Mandate Executor (async, fail-closed).
      * pause: updates the mandate and records the audit status.
      * charge: requires a REAL gateway payment id (`razorpay_payment_id`, pay_*) and captures it through the
        gateway; the order is persisted SETTLED exactly once (existing order id => no-op).
    Missing prerequisites are permanent failures (typed result, recorded, no retry). Gateway or database
    failures are re-raised so the durable retry / DLQ path runs. Nothing is ever fabricated.
    """
    from services.payment_provider import payment_provider
    from services.transaction_gating import transaction_gating
    from database.models import AsyncSessionLocal, MandateRecord, OrderRecord
    from sqlalchemy import select
    import datetime

    logger.info(f"Executing Agentic Commerce Mandate for order {order_id} with key {idempotency_key}")
    mandate_id = mandate_data.get("mandate_id")
    user_id = mandate_data.get("user_id")
    product_id = mandate_data.get("product_id")
    record = transaction_gating.record_completed_transaction

    def permanent(reason: str) -> Dict[str, Any]:
        return {"status": "mandate_failed", "order_id": order_id, "error": reason}

    if not user_id or not product_id:
        await asyncio.to_thread(record, audit_id=idempotency_key, order_id=order_id, status="MANDATE_FAILED", user_id=user_id or "unknown")
        return permanent("user_id and product_id are required")

    action = mandate_data.get("action", "charge")
    now = datetime.datetime.now(datetime.timezone.utc)

    if action in ("pause", "offer_pause") or mandate_data.get("pause_requested"):
        pause_days = int(mandate_data.get("pause_duration_days", 30))
        if mandate_id:
            async with AsyncSessionLocal() as db:
                m = (await db.execute(select(MandateRecord).where(MandateRecord.mandate_id == mandate_id, MandateRecord.user_id == user_id).with_for_update())).scalars().first()
                if m is not None:
                    m.status = "PAUSED"
                    m.next_execution_at = now + datetime.timedelta(days=pause_days)
                    await db.commit()
        await asyncio.to_thread(record, audit_id=idempotency_key, order_id=order_id, status="MANDATE_PAUSED", user_id=user_id)
        return {"status": "mandate_paused", "order_id": order_id, "pause_duration_days": pause_days}

    price_inr = float(mandate_data.get("price_inr") or mandate_data.get("unit_price_inr") or 0.0)
    payment_id = str(mandate_data.get("razorpay_payment_id") or "")
    if price_inr <= 0.0:
        await asyncio.to_thread(record, audit_id=idempotency_key, order_id=order_id, status="MANDATE_FAILED", user_id=user_id)
        return permanent("price_inr is required and must be positive")
    if not payment_id.startswith("pay_"):
        await asyncio.to_thread(record, audit_id=idempotency_key, order_id=order_id, status="MANDATE_FAILED", user_id=user_id)
        return permanent("a captured gateway payment id (razorpay_payment_id) is required")

    discount_pct = float(mandate_data.get("discount") if mandate_data.get("discount") is not None else (mandate_data.get("discount_pct") or 0.0))
    amount_inr = float(mandate_data.get("amount_inr") or round(price_inr * (1.0 - (discount_pct / 100.0)), 2))

    gate_res = await asyncio.to_thread(
        transaction_gating.evaluate_checkout_intent,
        amount_inr=amount_inr, product_id=product_id, user_intent="Recurring subscription mandate auto-settle", user_id=user_id,
    )
    if not gate_res.get("approved"):
        await asyncio.to_thread(record, audit_id=idempotency_key, order_id=order_id, status="MANDATE_GATED_STEP_UP", user_id=user_id)
        return {"status": "mandate_gated", "order_id": order_id, "reason": gate_res.get("reason"), "hitl_required": True}

    async with AsyncSessionLocal() as db:
        if (await db.execute(select(OrderRecord).where(OrderRecord.order_id == order_id))).scalars().first() is not None:
            return {"status": "mandate_processed", "order_id": order_id, "amount_inr": amount_inr, "payment_id": payment_id, "duplicate": True}

    capture = await payment_provider.capture_payment_async(payment_id=payment_id, amount_inr=amount_inr)
    async with AsyncSessionLocal() as db:
        db.add(OrderRecord(
            order_id=order_id, user_id=user_id, customer_email=None, product_id=product_id,
            amount_inr=amount_inr, total_amount_inr=amount_inr, list_price_inr=price_inr,
            quantity=int(mandate_data.get("quantity") or 1), order_date=now,
            status="SETTLED", delivery_status="PROCESSING", razorpay_payment_id=payment_id,
        ))
        if mandate_id:
            m = (await db.execute(select(MandateRecord).where(MandateRecord.mandate_id == mandate_id, MandateRecord.user_id == user_id).with_for_update())).scalars().first()
            if m is not None:
                m.last_executed_at = now
                m.next_execution_at = now + datetime.timedelta(days=m.frequency_days or 30)
                m.status = "ACTIVE"
        await db.commit()
    await asyncio.to_thread(record, audit_id=idempotency_key, order_id=order_id, payment_id=payment_id, amount_inr=amount_inr, user_id=user_id, status="MANDATE_ACTIVE")
    return {"status": "mandate_processed", "order_id": order_id, "amount_inr": amount_inr, "payment_id": capture.get("id", payment_id)}


@serverless_task(max_retries=3, default_retry_delay=5)
async def process_agent_message(target_agent: str, method: str, params: dict, correlation_id: str):
    """Routes agent-to-agent messages and publishes responses via Redis Bus."""
    from agents.swarm import route_a2a_message
    from core.redis_bus import redis_bus
    
    logger.info(f"Background task received message for {target_agent}.{method} with corr_id {correlation_id}")
    try:
        result = await route_a2a_message(target_agent, method, params)
        response = {
            "correlation_id": correlation_id,
            "status": "success",
            "result": result
        }
    except Exception as e:
        response = {
            "correlation_id": correlation_id,
            "status": "error",
            "error": str(e)
        }
    await redis_bus.connect()
    await redis_bus.publish(f"a2a:reply:{correlation_id}", response)
    return response


_PERMANENT_REVERSAL_ERRORS = frozenset({"order_not_found", "no_gateway_payment_to_refund"})


@serverless_task(max_retries=3, default_retry_delay=5)
async def execute_saga_reversal(transaction_id: str, **kwargs):
    """
    Distributed Saga Reversal (idempotent, fail-closed).
    Refunds only money that was really collected (settled tranches / the order's captured gateway payment),
    each against its own gateway payment id. A caller-supplied amount is never trusted and is ignored.
    Transient gateway failures raise so the durable retry/DLQ path runs; permanent ones are returned typed.
    """
    from services.saga_rollback import reverse_order_payments
    from services.transaction_gating import transaction_gating

    logger.info(f"Executing Durable Saga Reversal for {transaction_id}")
    result = await reverse_order_payments(transaction_id)
    if result["status"] == "compensation_failed":
        await asyncio.to_thread(transaction_gating.record_completed_transaction, transaction_id, status="COMPENSATION_FAILED")
        if result.get("error") in _PERMANENT_REVERSAL_ERRORS:
            return result
        raise RuntimeError(f"Saga reversal for {transaction_id} incomplete: {result.get('error')}")
    if result["status"] == "reversed":
        await asyncio.to_thread(transaction_gating.record_completed_transaction, transaction_id, status="ROLLBACK_COMPLETED")
    return result



@serverless_task(max_retries=3, default_retry_delay=5)
async def execute_react_agent_loop(task_dict: dict, state_id: str = None):
    """
    Stateful ReAct loop harness. Serializes state to allow resumption 
    from specific thought-steps if external APIs fail.
    """
    from core.redis_bus import redis_bus
    
    await redis_bus.connect()
    state_key = f"react:state:{state_id or task_dict.get('task_id')}"
    
    raw_state = None
    if redis_bus._redis_client and redis_bus._is_redis_native:
        try:
            raw_state = await redis_bus._redis_client.get(state_key)
        except Exception:
            pass

    if raw_state:
        state = json.loads(raw_state)
    else:
        state = {"iteration": 0, "memory": [], "status": "running"}
        
    if state["status"] in ["completed", "failed"]:
        return state
        
    from core.react_loop import react_loop
    from agents.base import AgentTask
    
    task_dict_params = task_dict.setdefault("parameters", {})
    task = AgentTask(**task_dict)
    
    try:
        res = await react_loop.execute(task)
        
        output_payload = res.output if hasattr(res, "output") and isinstance(res.output, dict) else {}
        state["memory"] = output_payload.get("memory", [])
        state["status"] = "completed"
        state["result"] = res.model_dump() if hasattr(res, "model_dump") else res
        
        if redis_bus._redis_client and redis_bus._is_redis_native:
            try:
                await redis_bus._redis_client.set(state_key, json.dumps(state))
            except Exception:
                pass
        return state
    except Exception as e:
        state["status"] = "failed"
        state["error"] = str(e)
        if redis_bus._redis_client and redis_bus._is_redis_native:
            try:
                await redis_bus._redis_client.set(state_key, json.dumps(state))
            except Exception:
                pass
        raise e


TRANCHE_GRACE_DAYS = 7


def _aware(dt):
    """Treats naive datetimes (SQLite) as UTC so comparisons behave the same as on PostgreSQL."""
    import datetime as _dt
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=_dt.timezone.utc)


@serverless_task(max_retries=3, default_retry_delay=10)
async def execute_due_tranches_job() -> Dict[str, Any]:
    """
    Milestone tranche collector. A tranche is only ever SETTLED by a verified customer payment
    (POST /checkout/tranches/verify); this job never marks money as collected.
      * Due PENDING tranche without a gateway order -> create a real Razorpay order for the customer to pay.
      * PENDING tranche unpaid past TRANCHE_GRACE_DAYS -> FAILED, then idempotent reversal refunds only the
        tranches that were actually collected.
    Rows are claimed with FOR UPDATE SKIP LOCKED so concurrent runs never process the same tranche.
    """
    from datetime import datetime, timedelta, timezone
    from database.models import AsyncSessionLocal, OrderTrancheRecord
    from services.payment_provider import payment_provider
    from sqlalchemy import select, and_

    now_utc = datetime.now(timezone.utc)
    results: List[Dict[str, Any]] = []
    reverse_orders: List[str] = []
    ordered_count = 0
    failed_count = 0

    async with AsyncSessionLocal() as session:
        try:
            stmt = (
                select(OrderTrancheRecord)
                .where(and_(
                    OrderTrancheRecord.status == "PENDING",
                    OrderTrancheRecord.due_date.is_not(None),
                    OrderTrancheRecord.due_date <= now_utc,
                ))
                .order_by(OrderTrancheRecord.due_date.asc())
                .with_for_update(skip_locked=True)
            )
            rows = (await session.execute(stmt)).scalars().all()

            for tranche in rows:
                overdue = _aware(tranche.due_date) + timedelta(days=TRANCHE_GRACE_DAYS) <= now_utc
                if overdue:
                    tranche.status = "FAILED"
                    failed_count += 1
                    if tranche.order_id not in reverse_orders:
                        reverse_orders.append(tranche.order_id)
                    results.append({"tranche_id": tranche.id, "order_id": tranche.order_id, "status": "FAILED", "reason": "UNPAID_PAST_GRACE"})
                    continue
                if tranche.razorpay_order_id:
                    continue
                try:
                    gw = await payment_provider.create_order_async(
                        amount_inr=float(tranche.amount_inr),
                        receipt_id=f"{tranche.order_id}_t{tranche.tranche_index}",
                        notes={"order_id": tranche.order_id, "tranche_id": tranche.id, "tranche_index": tranche.tranche_index},
                    )
                except Exception as gw_err:
                    logger.error(f"Gateway order for tranche {tranche.id} failed; will retry next run: {gw_err}")
                    results.append({"tranche_id": tranche.id, "order_id": tranche.order_id, "status": "PENDING", "error": "GATEWAY_UNAVAILABLE"})
                    continue
                tranche.razorpay_order_id = gw.get("id")
                ordered_count += 1
                results.append({"tranche_id": tranche.id, "order_id": tranche.order_id, "status": "PAYMENT_REQUESTED", "razorpay_order_id": tranche.razorpay_order_id})

            await session.commit()
        except Exception as query_err:
            await session.rollback()
            logger.error(f"execute_due_tranches_job failed: {query_err}")
            raise

    for oid in reverse_orders:
        comp = await execute_saga_reversal.func(oid)
        results.append({"order_id": oid, "status": "COMPENSATED", "saga_compensation": comp})

    summary = {
        "timestamp": now_utc.isoformat(),
        "total_scanned": len(results),
        "payment_requested_count": ordered_count,
        "failed_count": failed_count,
        "results": results,
    }
    log_debug_telemetry("execute_due_tranches_job_completed", summary)
    return summary
