import hmac
import hashlib
import json
import logging
import datetime
from uuid import uuid4
from typing import Dict, Any, List, Optional, Tuple
from fastapi import APIRouter, Request, Header, HTTPException, status, Body
from pydantic import BaseModel
from core.config import settings
from core.telemetry import log_debug_telemetry

router = APIRouter()
logger = logging.getLogger(__name__)

SETTLED_STATUSES = frozenset({"SETTLED", "PAID"})
CAPTURE_EVENTS = frozenset({"payment.captured", "order.paid"})
REFUND_EVENTS = frozenset({"refund.processed", "refund.failed"})


class PlatformOrderEntity(BaseModel):
    id: str
    amount: Optional[int] = None
    status: Optional[str] = None
    receipt: Optional[str] = None
    notes: Optional[Any] = None


class PlatformOrder(BaseModel):
    entity: PlatformOrderEntity


class PlatformEntity(BaseModel):
    id: str
    order_id: Optional[str] = None
    amount: Optional[int] = None
    status: Optional[str] = None
    notes: Optional[Any] = None
    error_code: Optional[str] = None
    error_reason: Optional[str] = None


class PlatformPayment(BaseModel):
    entity: PlatformEntity


class PlatformRefundEntity(BaseModel):
    id: str
    payment_id: Optional[str] = None
    amount: Optional[int] = None
    status: Optional[str] = None


class PlatformRefund(BaseModel):
    entity: PlatformRefundEntity


class PlatformPayload(BaseModel):
    payment: Optional[PlatformPayment] = None
    order: Optional[PlatformOrder] = None
    refund: Optional[PlatformRefund] = None


class PlatformWebhookEvent(BaseModel):
    event: str
    payload: PlatformPayload


def _notes(*sources: Any) -> Dict[str, Any]:
    # Razorpay serialises empty notes as [] rather than {}.
    merged: Dict[str, Any] = {}
    for src in sources:
        if isinstance(src, dict):
            for k, v in src.items():
                merged.setdefault(k, v)
    return merged


def _webhook_secret() -> bytes:
    secret_raw = getattr(settings, "razorpay_webhook_secret", None) or getattr(settings, "razorpay_key_secret", None)
    if not secret_raw:
        import os
        if os.environ.get("ENVIRONMENT") == "test" or "PYTEST_CURRENT_TEST" in os.environ:
            secret_raw = "test_webhook_secret_key"
        else:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Razorpay webhook secret is not configured")
    return secret_raw.encode("utf-8")


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _audit(order_rec: Any, action_executed: str, decision: str, reason: str, reference_id: Optional[str], amount_inr: Optional[float] = None):
    from database.models import AuditRecord
    amt = order_rec.amount_inr if amount_inr is None else amount_inr
    return AuditRecord(
        audit_id=f"aud_wh_{uuid4().hex[:10]}",
        user_id=order_rec.user_id or "default_user",
        order_id=order_rec.order_id,
        timestamp=_now_iso(),
        product_id=order_rec.product_id,
        amount_inr=amt,
        financial_amount_inr=amt,
        decision=decision,
        action="razorpay_webhook_" + action_executed.removeprefix("WEBHOOK_").lower(),
        action_executed=action_executed,
        gate_decision=decision,
        claim_reason=reason,
        agentic_commerce_reference_id=reference_id,
    )


async def _locked_order(db: Any, local_ids: List[str], gateway_order_id: Optional[str], payment_id: Optional[str]):
    from database.models import OrderRecord
    from sqlalchemy import select, or_
    conds = [OrderRecord.order_id == oid for oid in local_ids]
    if gateway_order_id:
        conds.append(OrderRecord.razorpay_order_id == gateway_order_id)
        conds.append(OrderRecord.order_id == gateway_order_id)  # orders created before razorpay_order_id existed
    if payment_id:
        conds.append(OrderRecord.razorpay_payment_id == payment_id)
    if not conds:
        return None
    res = await db.execute(select(OrderRecord).where(or_(*conds)).with_for_update())
    return res.scalars().first()


async def _handle_capture(db: Any, order_rec: Any, payment_id: Optional[str], amount: Optional[int]) -> str:
    if amount is not None:
        expected_paise = int(round(float(order_rec.amount_inr or order_rec.total_amount_inr or 0.0) * 100))
        if expected_paise > 0 and abs(int(amount) - expected_paise) > 1:
            # Rolls back the event row too, so the event is not marked handled and stays visible to retries.
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Webhook amount mismatch: received {amount} paise, expected {expected_paise} paise",
            )
    if order_rec.status in SETTLED_STATUSES:
        if not order_rec.razorpay_payment_id or order_rec.razorpay_payment_id == payment_id:
            order_rec.razorpay_payment_id = order_rec.razorpay_payment_id or payment_id
            return "ALREADY_SETTLED"
        # A second successful payment for one order (retry after a timeout, two tabs): the shopper was
        # charged twice. Keep the first settlement and flag the extra capture for refund.
        db.add(_audit(order_rec, "WEBHOOK_DOUBLE_CAPTURE", "REVIEW",
                      f"Second capture {payment_id} on an order already settled by {order_rec.razorpay_payment_id}; refund required",
                      payment_id))
        logger.warning("double capture on order %s: %s", order_rec.order_id, payment_id)
        return "DOUBLE_CAPTURE"

    # A capture after an earlier failed attempt is normal (the shopper retried with another method).
    order_rec.status = "SETTLED"
    if order_rec.delivery_status not in ("DELIVERED", "RESOLVED_STORE_CREDIT", "RESOLVED_REFUND", "RESOLVED_EXCHANGE"):
        order_rec.delivery_status = "PROCESSING"
    order_rec.razorpay_payment_id = payment_id or order_rec.razorpay_payment_id
    db.add(_audit(order_rec, "WEBHOOK_SETTLEMENT", "APPROVED", "Razorpay checkout payment captured", payment_id))
    return "SETTLED"


def _handle_payment_failed(db: Any, order_rec: Any, entity: PlatformEntity) -> str:
    if order_rec.status in SETTLED_STATUSES:
        # Events arrive out of order; a stale failure must never un-settle a paid order.
        return "IGNORED_STALE"
    order_rec.status = "PAYMENT_FAILED"
    reason = entity.error_reason or entity.error_code or "Payment attempt failed at the gateway"
    db.add(_audit(order_rec, "WEBHOOK_PAYMENT_FAILED", "REJECTED", reason, entity.id))
    return "PAYMENT_FAILED"


def _handle_refund(db: Any, order_rec: Any, event_type: str, refund: PlatformRefundEntity) -> str:
    amount_inr = round(refund.amount / 100.0, 2) if refund.amount is not None else None
    if event_type == "refund.processed":
        db.add(_audit(order_rec, "WEBHOOK_REFUND_CONFIRMED", "APPROVED", "Gateway confirmed the refund reached the shopper", refund.id, amount_inr))
        return "REFUND_CONFIRMED"
    # The refund was authorised locally but the money never moved; the order needs a manual re-issue.
    order_rec.resolution_status = "REFUND_FAILED"
    db.add(_audit(order_rec, "WEBHOOK_REFUND_FAILED", "REVIEW", "Gateway reported the refund failed; re-issue required", refund.id, amount_inr))
    logger.warning("refund %s failed for order %s", refund.id, order_rec.order_id)
    return "REFUND_FAILED"


async def _release_hold(product_id: Optional[str], holder_id: Optional[str]) -> bool:
    if not product_id or not holder_id:
        return False
    try:
        from services.inventory_lock import inventory_lock_manager
        await inventory_lock_manager.release_lock_async(str(product_id), holder_id=str(holder_id))
        return True
    except Exception as exc:
        # The hold still expires at its TTL; releasing early only frees stock sooner.
        log_debug_telemetry("webhook_hold_release_failed", {"product_id": product_id, "error": type(exc).__name__})
        return False


async def _broadcast_settlement(order_rec: Any, payment_id: Optional[str]) -> None:
    try:
        from core.redis_bus import redis_bus
        user_id = order_rec.user_id or "global"
        settlement_data = {
            "event": "webhook_settlement_confirmed",
            "order_id": order_rec.order_id,
            "payment_id": payment_id,
            "amount_inr": order_rec.amount_inr,
            "timestamp": _now_iso(),
        }
        await redis_bus.publish(f"a2a:telemetry:{user_id}", settlement_data)
        if redis_bus._redis_client:
            await redis_bus._redis_client.xadd(f"a2a:telemetry_stream:{user_id}", {"payload": json.dumps(settlement_data)}, maxlen=100)
    except Exception as b_err:
        log_debug_telemetry("webhook_broadcast_warning", {"error": str(b_err)})


def _resolve_ids(event_data: PlatformWebhookEvent) -> Tuple[Optional[PlatformEntity], Dict[str, Any], List[str], Optional[str]]:
    payload = event_data.payload
    entity = payload.payment.entity if payload.payment else None
    order_entity = payload.order.entity if payload.order else None
    notes = _notes(entity.notes if entity else None, order_entity.notes if order_entity else None)
    local_ids = [str(v) for v in (notes.get("order_id"), order_entity.receipt if order_entity else None) if v]
    gateway_order_id = (entity.order_id if entity else None) or (order_entity.id if order_entity else None)
    return entity, notes, list(dict.fromkeys(local_ids)), gateway_order_id


@router.post("/razorpay", summary="Ingest and Verify Agentic Commerce Webhooks")
async def handle_agentic_commerce_webhook(
    request: Request,
    event_data: PlatformWebhookEvent = Body(...),
    x_razorpay_signature: str = Header(None),
    x_razorpay_event_id: Optional[str] = Header(None),
) -> Dict[str, Any]:
    """Verifies the HMAC signature, then applies each gateway event exactly once: captures settle the order,
    failures release the inventory hold, refunds reconcile the ledger. Stale events never regress a paid order."""
    raw_body = await request.body()
    if not x_razorpay_signature:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing Agentic Commerce webhook cryptographic signature.")
    expected_sig = hmac.new(_webhook_secret(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, x_razorpay_signature):
        log_debug_telemetry("webhook_signature_mismatch", {"received": x_razorpay_signature})
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Agentic Commerce webhook cryptographic signature.")

    from database.models import AsyncSessionLocal, WebhookEventRecord
    from sqlalchemy.exc import IntegrityError
    if AsyncSessionLocal is None:
        # Without the event ledger there is no exactly-once guarantee; a 503 makes the gateway redeliver later.
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Webhook store unavailable.")

    event_type = event_data.event
    entity, notes, local_ids, gateway_order_id = _resolve_ids(event_data)
    refund = event_data.payload.refund.entity if event_data.payload.refund else None
    payment_id = (entity.id if entity else None) or (refund.payment_id if refund else None)
    amount = entity.amount if entity else None
    # Razorpay redelivers with the same x-razorpay-event-id; the body hash covers senders without the header.
    event_id = x_razorpay_event_id or f"sha256:{hashlib.sha256(raw_body).hexdigest()}"

    outcome = "IGNORED"
    order_rec = None
    async with AsyncSessionLocal() as db:
        event_row = WebhookEventRecord(
            event_id=event_id, event_type=event_type, gateway_order_id=gateway_order_id,
            gateway_payment_id=payment_id, outcome="RECEIVED",
        )
        db.add(event_row)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            log_debug_telemetry("webhook_duplicate_event", {"event_id": event_id, "event": event_type})
            return {"status": "duplicate", "event": event_type, "event_id": event_id}

        if event_type in CAPTURE_EVENTS or event_type == "payment.failed" or event_type in REFUND_EVENTS:
            lookup_payment = refund.payment_id if refund else None
            order_rec = await _locked_order(db, local_ids, gateway_order_id, lookup_payment)
            if order_rec is None:
                outcome = "UNMATCHED"
            elif event_type in CAPTURE_EVENTS:
                outcome = await _handle_capture(db, order_rec, payment_id, amount)
            elif event_type == "payment.failed":
                outcome = _handle_payment_failed(db, order_rec, entity) if entity else "IGNORED"
            else:
                outcome = _handle_refund(db, order_rec, event_type, refund)

        if outcome == "UNMATCHED" and event_type in CAPTURE_EVENTS:
            # Money captured with no local order (browser closed before verify, or a lost verify call).
            # The row is the reconciliation queue; acknowledging stops a retry storm that cannot succeed.
            logger.warning("captured payment %s has no local order (gateway order %s)", payment_id, gateway_order_id)

        event_row.outcome = outcome
        event_row.order_id = order_rec.order_id if order_rec is not None else (local_ids[0] if local_ids else None)
        await db.commit()

    hold_released = False
    if event_type == "payment.failed" and outcome in ("PAYMENT_FAILED", "UNMATCHED"):
        hold_released = await _release_hold(
            notes.get("product_id") or (order_rec.product_id if order_rec is not None else None),
            notes.get("user_id") or (order_rec.user_id if order_rec is not None else None),
        )
    if outcome == "SETTLED" and order_rec is not None:
        await _broadcast_settlement(order_rec, payment_id)

    log_debug_telemetry("webhook_event_processed", {
        "event": event_type, "event_id": event_id, "outcome": outcome,
        "payment_id": payment_id, "hold_released": hold_released,
    })
    db_updated = outcome in ("SETTLED", "PAYMENT_FAILED", "REFUND_CONFIRMED", "REFUND_FAILED", "DOUBLE_CAPTURE")
    return {
        "status": "already_settled" if outcome == "ALREADY_SETTLED" else "processed",
        "event": event_type,
        "event_id": event_id,
        "outcome": outcome,
        "payment_id": payment_id,
        "order_id": order_rec.order_id if order_rec is not None else (local_ids[0] if local_ids else gateway_order_id),
        "amount": amount,
        "db_updated": db_updated,
        "audit_persisted": db_updated,
        "hold_released": hold_released,
    }
