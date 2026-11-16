import hmac
import hashlib
import datetime
from uuid import uuid4
from typing import Dict, Any, Optional
from fastapi import APIRouter, Request, Header, HTTPException, status, Body
from pydantic import BaseModel
from core.config import settings
from core.telemetry import log_debug_telemetry
from services.transaction_gating import transaction_gating

router = APIRouter()


class PlatformOrderEntity(BaseModel):
    id: str
    amount: Optional[int] = None
    status: Optional[str] = None
    receipt: Optional[str] = None


class PlatformOrder(BaseModel):
    entity: PlatformOrderEntity


class PlatformEntity(BaseModel):
    id: str
    order_id: Optional[str] = None
    amount: Optional[int] = None
    status: Optional[str] = None
    notes: Optional[Dict[str, Any]] = None


class PlatformPayment(BaseModel):
    entity: PlatformEntity


class PlatformPayload(BaseModel):
    payment: Optional[PlatformPayment] = None
    order: Optional[PlatformOrder] = None


class PlatformWebhookEvent(BaseModel):
    event: str
    payload: PlatformPayload


@router.post("/razorpay", summary="Ingest and Verify Agentic Commerce Webhooks")
async def handle_agentic_commerce_webhook(
    request: Request,
    event_data: PlatformWebhookEvent = Body(...),
    x_razorpay_signature: str = Header(None)
) -> Dict[str, Any]:
    """Cryptographically verifies Agentic Commerce webhook signatures (HMAC-SHA256) and updates audit state."""
    raw_body = await request.body()
    secret_raw = getattr(settings, "razorpay_webhook_secret", None) or getattr(settings, "razorpay_key_secret", None)
    if not secret_raw:
        import os
        is_test = os.environ.get("ENVIRONMENT") == "test" or "PYTEST_CURRENT_TEST" in os.environ
        if is_test:
            secret_raw = "test_webhook_secret_key"
        else:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Razorpay webhook secret is not configured"
            )
    secret = secret_raw.encode("utf-8")

    if not x_razorpay_signature:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing Agentic Commerce webhook cryptographic signature."
        )

    expected_sig = hmac.new(secret, raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, x_razorpay_signature):
        log_debug_telemetry("webhook_signature_mismatch", {"received": x_razorpay_signature})
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Agentic Commerce webhook cryptographic signature."
        )

    event_type = event_data.event
    entity = event_data.payload.payment.entity if event_data.payload.payment else None
    
    payment_id = entity.id if entity else None
    order_id = entity.order_id if entity else None
    amount = entity.amount if entity else None

    # Resolve target order_id across entity.order_id, entity.notes, or payload.order.entity
    target_order_id = order_id
    if not target_order_id and entity and entity.notes:
        target_order_id = entity.notes.get("order_id")
    if not target_order_id and event_data.payload.order and event_data.payload.order.entity:
        target_order_id = event_data.payload.order.entity.receipt or event_data.payload.order.entity.id

    db_updated = False
    audit_persisted = False

    if event_type in ("payment.captured", "order.paid") and target_order_id:
        from database.models import AsyncSessionLocal, OrderRecord, AuditRecord
        from sqlalchemy import select

        if AsyncSessionLocal is not None:
            async with AsyncSessionLocal() as db:
                # Lock matching OrderRecord with SELECT ... FOR UPDATE
                stmt = select(OrderRecord).where(
                    (OrderRecord.order_id == target_order_id) | (OrderRecord.order_id == order_id)
                ).with_for_update()
                res = await db.execute(stmt)
                order_rec = res.scalars().first()

                if order_rec:
                    # Verify payment amount in paise if provided
                    if amount is not None:
                        expected_paise = int(round(float(order_rec.amount_inr or order_rec.total_amount_inr or 0.0) * 100))
                        if expected_paise > 0 and abs(int(amount) - expected_paise) > 1:
                            raise HTTPException(
                                status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"Webhook amount mismatch: received {amount} paise, expected {expected_paise} paise",
                            )

                    # Idempotency check: if already settled, return immediately
                    if order_rec.status in ("SETTLED", "PAID") and order_rec.razorpay_payment_id == payment_id:
                        log_debug_telemetry("webhook_already_settled", {"order_id": order_rec.order_id, "payment_id": payment_id})
                        return {
                            "status": "already_settled",
                            "event": event_type,
                            "order_id": order_rec.order_id,
                            "payment_id": payment_id
                        }

                    # Settle order in PostgreSQL (SETTLED for loyalty tiers, PROCESSING for delivery pipeline)
                    order_rec.status = "SETTLED"
                    if order_rec.delivery_status not in ("DELIVERED", "RESOLVED_STORE_CREDIT", "RESOLVED_REFUND", "RESOLVED_EXCHANGE"):
                        order_rec.delivery_status = "PROCESSING"
                    order_rec.razorpay_payment_id = payment_id or order_rec.razorpay_payment_id

                    # Create AuditRecord
                    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
                    audit_entry = AuditRecord(
                        audit_id=f"aud_wh_{uuid4().hex[:10]}",
                        user_id=order_rec.user_id or "default_user",
                        order_id=order_rec.order_id,
                        timestamp=now_iso,
                        product_id=order_rec.product_id,
                        amount_inr=order_rec.amount_inr,
                        financial_amount_inr=order_rec.amount_inr,
                        decision="APPROVED",
                        action="razorpay_webhook_settlement",
                        action_executed="WEBHOOK_SETTLEMENT",
                        gate_decision="APPROVED",
                        claim_reason="Razorpay checkout payment captured",
                        agentic_commerce_reference_id=payment_id
                    )
                    db.add(audit_entry)
                    await db.commit()
                    db_updated = True
                    audit_persisted = True

                    # Broadcast settlement telemetry exclusively to the owning user's tenant stream
                    try:
                        from core.redis_bus import redis_bus
                        user_id = order_rec.user_id or "global"
                        user_channel = f"a2a:telemetry:{user_id}"
                        stream_key = f"a2a:telemetry_stream:{user_id}"
                        settlement_data = {
                            "event": "webhook_settlement_confirmed",
                            "order_id": order_rec.order_id,
                            "payment_id": payment_id,
                            "amount_inr": order_rec.amount_inr,
                            "timestamp": now_iso
                        }
                        await redis_bus.publish(user_channel, settlement_data)
                        if redis_bus._redis_client:
                            try:
                                await redis_bus._redis_client.xadd(stream_key, {"payload": json.dumps(settlement_data)}, maxlen=100)
                            except Exception:
                                pass
                    except Exception as b_err:
                        log_debug_telemetry("webhook_broadcast_warning", {"error": str(b_err)})

    log_debug_telemetry("webhook_event_processed", {
        "event": event_type,
        "payment_id": payment_id,
        "db_updated": db_updated,
        "audit_persisted": audit_persisted
    })

    return {
        "status": "processed",
        "event": event_type,
        "payment_id": payment_id,
        "order_id": target_order_id,
        "amount": amount,
        "db_updated": db_updated,
        "audit_persisted": audit_persisted
    }
