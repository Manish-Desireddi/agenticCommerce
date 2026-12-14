"""Commerce API: mandates."""
import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from core.config import settings
from core.telemetry import log_debug_telemetry
from services.payment_provider import payment_provider
from services.tax_engine import tax_engine
from core.security import (
    get_verified_caller,
    require_merchant_admin,
    AuthenticatedIdentity,
)
from retrieval.chroma_store import chroma_catalog_store

from .schemas import BatchMandateRequest, CreateMandateRequest, GenerateOtpRequest, VerifyMandateRequest, VerifyOtpRequest

import logging
logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/mandates", summary="List the caller's recurring mandates")
async def list_mandates(caller: AuthenticatedIdentity = Depends(get_verified_caller)):
    from sqlalchemy import select
    from database.models import AsyncSessionLocal, MandateRecord
    uid = caller.user_id or caller.sub
    stmt = select(MandateRecord).order_by(MandateRecord.created_at.desc()).limit(50)
    if caller.role != "merchant_admin":
        stmt = stmt.where(MandateRecord.user_id == uid)
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(stmt)).scalars().all()
    iso = lambda dt: dt.isoformat() if dt else None
    return {"mandates": [
        {
            "mandate_id": m.mandate_id, "product_id": m.product_id, "product_title": m.product_title,
            "quantity": m.quantity, "frequency_days": m.frequency_days, "unit_price_inr": m.unit_price_inr,
            "discount_pct": m.discount_pct, "max_amount_inr": m.max_amount_inr, "status": m.status,
            "next_execution_at": iso(m.next_execution_at), "last_executed_at": iso(m.last_executed_at),
        } for m in rows
    ]}


@router.post("/mandates/create", summary="Create Persistent Commerce Mandate")
@router.post("/mandates", summary="Create Persistent Commerce Mandate")
async def create_mandate(
    req: CreateMandateRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    from database.models import MandateRecord
    import uuid
    import datetime
    import hashlib

    user_id = caller.user_id or caller.sub
    prod = chroma_catalog_store.get_product_by_id(req.product_id)
    if not prod:
        from database.models import AsyncSessionLocal, ProductRecord
        from sqlalchemy import select, or_
        if AsyncSessionLocal is not None:
            async with AsyncSessionLocal() as db:
                res_p = await db.execute(select(ProductRecord).filter(
                    or_(ProductRecord.id == req.product_id, ProductRecord.sku == req.product_id)
                ))
                db_p = res_p.scalars().first()
                if db_p:
                    prod = {"id": db_p.id, "title": db_p.title, "price_inr": db_p.price_inr, "category": getattr(db_p, "category", "General")}

    if not prod and req.unit_price_inr is not None:
        prod = {
            "id": req.product_id,
            "title": req.product_title or "Subscription Item",
            "price_inr": req.unit_price_inr,
            "category": req.category or "General"
        }

    if not prod:
        raise HTTPException(status_code=404, detail=f"Product {req.product_id} not found")

    unit_price = float(prod.get("price_inr") or prod.get("price") or 1000.0)
    category = prod.get("category", "General")
    mandate_id = f"man_{uuid.uuid4().hex[:12]}"

    # Statutory Indian GST calculation: Catalog prices are GST-inclusive retail MRP
    discounted_unit = round(unit_price * (1.0 - (req.discount_pct / 100.0)), 2)
    gross_cycle_payable = round(req.max_amount_inr if req.max_amount_inr is not None else discounted_unit * req.quantity, 2)
    invoice_breakdown = tax_engine.calculate_invoice_breakdown(
        total_amount_inr=gross_cycle_payable,
        tax_inclusive=True,
        category=category,
        order_id=mandate_id
    )
    max_amount = gross_cycle_payable

    idempotency_hash = hashlib.sha256(f"{user_id}:{req.product_id}:{req.frequency_days}:{req.quantity}".encode()).hexdigest()
    now_dt = datetime.datetime.now(datetime.timezone.utc)
    next_exec = now_dt + datetime.timedelta(days=req.frequency_days)

    # Create Gateway Subscription in payment provider
    sub = payment_provider.create_subscription(
        plan_id=req.product_id,
        total_count=12,
        notes={"mandate_id": mandate_id, "user_id": user_id, "category": category}
    )
    subscription_id = sub.get("id", f"sub_{uuid.uuid4().hex[:14]}")

    initial_mandate_status = "ACTIVE" if req.razorpay_token_id else "PENDING_AUTH"

    from database.models import AsyncSessionLocal, MandateRecord
    from sqlalchemy import select
    if AsyncSessionLocal is not None:
        try:
            async with AsyncSessionLocal() as db:
                res_m = await db.execute(select(MandateRecord).filter_by(idempotency_hash=idempotency_hash))
                existing = res_m.scalars().first()
                if existing:
                    return {
                        "status": "existing",
                        "mandate_id": existing.mandate_id,
                        "subscription_id": subscription_id,
                        "razorpay_key_id": payment_provider.key_id or "rzp_test_placeholder",
                        "product_id": existing.product_id,
                        "max_amount_inr": existing.max_amount_inr,
                        "status_code": existing.status,
                        "invoice_breakdown": invoice_breakdown
                    }

                record = MandateRecord(
                    mandate_id=mandate_id,
                    user_id=user_id,
                    product_id=req.product_id,
                    product_title=prod.get("title", "Subscription Item"),
                    quantity=req.quantity,
                    frequency_days=req.frequency_days,
                    unit_price_inr=unit_price,
                    discount_pct=req.discount_pct,
                    max_amount_inr=max_amount,
                    razorpay_token_id=req.razorpay_token_id,
                    idempotency_hash=idempotency_hash,
                    status=initial_mandate_status,
                    next_execution_at=next_exec,
                    created_at=now_dt,
                    updated_at=now_dt
                )
                db.add(record)
                await db.commit()
        except Exception as e:
            logger.exception("mandate persist failed")
            raise HTTPException(status_code=500, detail="Could not save the mandate. Please try again.")

    return {
        "status": "created",
        "mandate_id": mandate_id,
        "subscription_id": subscription_id,
        "razorpay_key_id": payment_provider.key_id or "rzp_test_placeholder",
        "mandate_status": initial_mandate_status,
        "product_id": req.product_id,
        "product_title": prod.get("title"),
        "unit_price_inr": unit_price,
        "discount_pct": req.discount_pct,
        "max_amount_inr": max_amount,
        "frequency_days": req.frequency_days,
        "next_execution_at": next_exec.isoformat(),
        "invoice_breakdown": invoice_breakdown
    }


@router.post("/mandates/verify", summary="Verify Mandate Razorpay Subscription Signature")
async def verify_mandate(
    req: VerifyMandateRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    import datetime
    user_id = caller.user_id or caller.sub
    valid = payment_provider.verify_subscription_signature(
        payment_id=req.razorpay_payment_id,
        subscription_id=req.razorpay_subscription_id,
        signature=req.razorpay_signature
    )
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid mandate subscription authorization signature"
        )

    from database.models import AsyncSessionLocal, MandateRecord
    from sqlalchemy import select
    if AsyncSessionLocal is not None:
        async with AsyncSessionLocal() as db:
            res = await db.execute(select(MandateRecord).filter_by(mandate_id=req.mandate_id))
            rec = res.scalars().first()
            if not rec:
                raise HTTPException(status_code=404, detail=f"Mandate {req.mandate_id} not found")
            rec.status = "ACTIVE"
            rec.razorpay_token_id = req.razorpay_token_id or req.razorpay_payment_id
            rec.updated_at = datetime.datetime.now(datetime.timezone.utc)
            await db.commit()
            return {
                "status": "ACTIVE",
                "mandate_id": rec.mandate_id,
                "product_id": rec.product_id,
                "max_amount_inr": rec.max_amount_inr,
                "next_execution_at": rec.next_execution_at.isoformat() if rec.next_execution_at else None,
                "message": "Standing instruction mandate authorized and active."
            }

    return {
        "status": "ACTIVE",
        "mandate_id": req.mandate_id,
        "message": "Standing instruction mandate authorized and active."
    }


@router.post("/mandates/execute-due", summary="Idempotently Execute Due Active Mandates")
async def execute_due_mandates_endpoint(
    admin: AuthenticatedIdentity = Depends(require_merchant_admin)
):
    """
    Autonomous Mandate Execution Endpoint.
    Executes all standing instruction mandates where next_execution_at <= NOW(),
    recording order & audit records, advancing execution schedules, and emitting /stream/a2a frames.
    """
    from core.tasks import execute_due_mandates_job
    executed = await execute_due_mandates_job()
    return {
        "status": "success",
        "executed_count": len(executed),
        "executed_mandates": executed,
        "message": f"Processed {len(executed)} due mandate(s) with live telemetry and audit logging."
    }


@router.post("/stepup/generate-otp", summary="Generate Step-Up 2FA/OTP Challenge")
async def generate_step_up_otp(
    req: Optional[GenerateOtpRequest] = None,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    import secrets
    from core.redis_client import get_async_redis_client
    user_id = caller.user_id or caller.sub
    order_ref = (req.order_ref if req and req.order_ref else "default").strip()
    otp = f"{secrets.randbelow(900000) + 100000}"

    aredis = await get_async_redis_client()
    if aredis:
        try:
            await aredis.setex(f"stepup:otp:{user_id}:{order_ref}", 300, otp)
            await aredis.setex(f"stepup:otp:{user_id}", 300, otp)
        except Exception:
            pass

    log_debug_telemetry("stepup_otp_generated", {"user_id": user_id, "order_ref": order_ref})
    dev_otp = otp if settings.environment.lower() != "production" else None
    return {
        "success": True,
        "message": "6-digit OTP generated and dispatched to registered device.",
        "order_ref": order_ref,
        "dev_otp": dev_otp
    }


@router.post("/stepup/verify-otp", summary="Verify Step-Up 2FA/OTP Challenge")
async def verify_step_up_otp(
    req: VerifyOtpRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    import uuid
    import datetime
    from core.redis_client import get_async_redis_client
    user_id = caller.user_id or caller.sub
    order_ref = (req.order_ref or "default").strip()
    otp_input = str(req.otp).strip()

    aredis = await get_async_redis_client()
    if not aredis:
        raise HTTPException(status_code=503, detail="Step-up verification store unavailable.")
    matched = False
    if aredis:
        try:
            stored_otp = await aredis.get(f"stepup:otp:{user_id}:{order_ref}")
            if not stored_otp:
                stored_otp = await aredis.get(f"stepup:otp:{user_id}")
            if stored_otp and stored_otp.strip() == otp_input:
                matched = True
                await aredis.delete(f"stepup:otp:{user_id}:{order_ref}")
                await aredis.delete(f"stepup:otp:{user_id}")
        except Exception:
            pass

    if not matched:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired 6-digit OTP challenge."
        )

    token = f"step_tok_{uuid.uuid4().hex}"
    try:
        tok_data = json.dumps({
            "user_id": user_id,
            "order_ref": order_ref,
            "verified_at": datetime.datetime.now(datetime.timezone.utc).isoformat()
        })
        await aredis.setex(f"stepup:token:{token}", 900, tok_data)
    except Exception:
        raise HTTPException(status_code=503, detail="Step-up verification store unavailable; no token was issued.")

    return {
        "success": True,
        "step_up_token": token,
        "message": "Step-up OTP challenge verified successfully."
    }


@router.post("/batch-mandates", summary="Execute Batch Mandates")
async def execute_batch_mandates(
    payload: Optional[BatchMandateRequest] = None,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    """Runs the idempotent due-mandate executor for the caller's own mandates (merchant admins: all).
    Shares the SKIP LOCKED / cycle-keyed path with the background runner, so it can never double-execute a cycle."""
    import uuid
    import time
    from core.redis_bus import redis_bus
    from core.tasks import execute_due_mandates_job

    batch_id = str(uuid.uuid4())
    scope = None if caller.role == "merchant_admin" else (caller.user_id or caller.sub)
    executed_mandates = await execute_due_mandates_job(user_id=scope)

    await redis_bus.publish("a2a:telemetry", {
        "id": f"msg_{batch_id[:8]}",
        "from": "commerce_client",
        "to": "mandate_processor",
        "method": "mandate.batch.execute",
        "params": {"batch_id": batch_id, "count": len(executed_mandates)},
        "status": "EXECUTED",
        "time": time.time(),
        "event": "batch_mandates_executed"
    })

    return {
        "status": "success",
        "message": f"Processed {len(executed_mandates)} due mandate(s).",
        "batch_id": batch_id,
        "order_id": executed_mandates[0]["order_id"] if executed_mandates else None,
        "amount_inr": sum(float(e["amount_inr"]) for e in executed_mandates),
        "executed_mandates": executed_mandates,
    }
