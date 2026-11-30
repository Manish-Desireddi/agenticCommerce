"""
api/v1/endpoints/checkout.py

Razorpay High-Ticket Multi-Tranche Settlement Engine.
Enforces the Razorpay test-mode gateway ceiling (e.g. INR 40,000.00 / 49,999.00 per order).
When cart total exceeds the gateway ceiling (e.g. INR 1,83,259.81 enterprise GPUs),
automatically decomposes the transaction into linked, idempotent multi-part milestone/tranche settlements
within a single parent order_id, recording the full settlement schedule in PostgreSQL.
"""

import math
import uuid
import json
import time
import hashlib
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status, Header
from pydantic import BaseModel, Field
from sqlalchemy import select, func, distinct
from sqlalchemy.ext.asyncio import AsyncSession

from core.security import AuthenticatedIdentity, get_verified_caller
from core.config import settings
from database.models import OrderRecord, AuditRecord, OrderTrancheRecord, get_async_db
from services.payment_provider import payment_provider
from services.idempotency import idempotency_engine
from core.telemetry import log_debug_telemetry, logger as _log

router = APIRouter()

RAZORPAY_TEST_MODE_CEILING_INR = 40000.00


class TrancheCalculationRequest(BaseModel):
    total_amount_inr: float = Field(..., gt=0, description="Cart total amount in INR")
    ceiling_inr: float = Field(default=RAZORPAY_TEST_MODE_CEILING_INR, description="Per-tranche gateway ceiling")


class TrancheItem(BaseModel):
    tranche_index: int
    tranche_total_count: int
    amount_inr: float
    milestone_name: str
    status: str  # PENDING, AUTHORIZED, SETTLED


class TrancheCalculationResponse(BaseModel):
    total_amount_inr: float
    is_multi_tranche: bool
    tranche_count: int
    ceiling_inr: float
    tranches: List[TrancheItem]


class InitiateTrancheRequest(BaseModel):
    parent_order_id: str
    tranche_index: int = 1
    amount_inr: float
    product_id: Optional[str] = None
    items: Optional[List[Dict[str, Any]]] = None
    total_tranches: Optional[int] = None
    total_amount_inr: Optional[float] = None


class VerifyTrancheRequest(BaseModel):
    parent_order_id: str
    tranche_index: int
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str
    total_tranches: Optional[int] = None
    amount_inr: Optional[float] = None


def compute_tranches(total_amount_inr: float, ceiling_inr: float = RAZORPAY_TEST_MODE_CEILING_INR) -> List[TrancheItem]:
    """Decompose high-ticket amount into balanced milestone tranches."""
    if total_amount_inr <= ceiling_inr:
        return [
            TrancheItem(
                tranche_index=1,
                tranche_total_count=1,
                amount_inr=round(total_amount_inr, 2),
                milestone_name="Full Settlement Authorization",
                status="PENDING"
            )
        ]

    count = math.ceil(total_amount_inr / ceiling_inr)
    milestone_names = [
        "Milestone 1: Procurement & Reservation Lock",
        "Milestone 2: Security & Allocation Verification",
        "Milestone 3: Quality Compliance & Packaging",
        "Milestone 4: Dispatch & Transit Handover",
        "Milestone 5: Final Delivery Clearance",
        "Milestone 6: Extended Warranty Activation",
    ]

    remaining = total_amount_inr
    tranches = []
    for i in range(1, count + 1):
        if i == count:
            tranche_amt = round(remaining, 2)
        else:
            tranche_amt = round(ceiling_inr, 2)
            remaining -= tranche_amt

        name = milestone_names[i - 1] if i - 1 < len(milestone_names) else f"Milestone {i}: Tranche Settlement"
        tranches.append(
            TrancheItem(
                tranche_index=i,
                tranche_total_count=count,
                amount_inr=tranche_amt,
                milestone_name=name,
                status="PENDING"
            )
        )
    return tranches


@router.post("/tranches/calculate", response_model=TrancheCalculationResponse, summary="Calculate High-Ticket Tranche Schedule")
async def calculate_tranches(req: TrancheCalculationRequest):
    """Calculates idempotent milestone tranche schedule for amounts crossing Razorpay gateway test ceilings."""
    tranches = compute_tranches(req.total_amount_inr, req.ceiling_inr)
    return TrancheCalculationResponse(
        total_amount_inr=round(req.total_amount_inr, 2),
        is_multi_tranche=len(tranches) > 1,
        tranche_count=len(tranches),
        ceiling_inr=req.ceiling_inr,
        tranches=tranches
    )


@router.post("/tranches/initiate", summary="Initiate Gateway Order for High-Ticket Tranche")
async def initiate_tranche(
    req: InitiateTrancheRequest,
    x_idempotency_key: Optional[str] = Header(None),
    caller: AuthenticatedIdentity = Depends(get_verified_caller),
    db: AsyncSession = Depends(get_async_db)
):
    """
    Creates a Razorpay gateway order for a single tranche milestone capped under the gateway limit.
    Records the milestone in the parent order audit ledger with strict idempotency deduplication.
    """
    payload_hash = hashlib.sha256(
        f"{caller.user_id}:{req.parent_order_id}:{req.tranche_index}:{req.amount_inr}".encode()
    ).hexdigest()

    if x_idempotency_key:
        idem_res = await idempotency_engine.check_and_set_async(x_idempotency_key, payload_hash)
        if idem_res.get("status") == "cached":
            return idem_res.get("response")
        if idem_res.get("status") == "in_progress":
            raise HTTPException(status_code=409, detail="Tranche initiation already in progress")
        if idem_res.get("status") == "mismatch":
            raise HTTPException(status_code=422, detail="Idempotency key reused with mismatched payload")

    # Verify parent order exists in PostgreSQL
    from core.memory import memory_coordinator
    shopper_profile = await memory_coordinator.hydrate_shopper_profile(user_id=caller.user_id or "default_user", session_id=None)

    stmt = select(OrderRecord).where(OrderRecord.order_id == req.parent_order_id)
    res = await db.execute(stmt)
    parent_order = res.scalars().first()
    if not parent_order:
        if x_idempotency_key:
            await idempotency_engine.release_async(x_idempotency_key)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Parent order {req.parent_order_id} does not exist in order ledger."
        )

    # Enforce per-tranche ceiling
    capped_amount = min(req.amount_inr, RAZORPAY_TEST_MODE_CEILING_INR)
    
    # Create Razorpay order via official SDK payment provider
    rp_res = payment_provider.create_order(
        amount_inr=capped_amount,
        receipt=f"tranche_{req.tranche_index}_{req.parent_order_id[:16]}",
        notes={
            "parent_order_id": req.parent_order_id,
            "tranche_index": req.tranche_index,
            "user_id": caller.user_id or caller.sub,
            "is_multi_tranche": True
        }
    )

    log_debug_telemetry("tranche_initiated", {
        "parent_order_id": req.parent_order_id,
        "tranche_index": req.tranche_index,
        "amount_inr": capped_amount,
        "razorpay_order_id": rp_res.get("razorpay_order_id")
    })

    result_payload = {
        "status": "TRANCHE_READY",
        "parent_order_id": req.parent_order_id,
        "tranche_index": req.tranche_index,
        "amount_inr": capped_amount,
        "razorpay_order_id": rp_res.get("razorpay_order_id"),
        "razorpay_key_id": rp_res.get("razorpay_key_id"),
        "currency": "INR"
    }

    if x_idempotency_key:
        await idempotency_engine.commit_async(x_idempotency_key, result_payload)

    return result_payload


@router.post("/tranches/verify", summary="Verify Razorpay Payment Signature for Tranche")
async def verify_tranche_payment(
    req: VerifyTrancheRequest,
    x_idempotency_key: Optional[str] = Header(None),
    caller: AuthenticatedIdentity = Depends(get_verified_caller),
    db: AsyncSession = Depends(get_async_db)
):
    """
    Verifies Razorpay HMAC signature for the specific tranche milestone.
    Updates PostgreSQL order record with tranche payment progress under strict idempotency.
    """
    uid = caller.user_id or caller.sub or "default_user"
    payload_hash = hashlib.sha256(
        f"{uid}:{req.parent_order_id}:{req.tranche_index}:{req.razorpay_payment_id}".encode()
    ).hexdigest()

    if x_idempotency_key:
        idem_res = await idempotency_engine.check_and_set_async(x_idempotency_key, payload_hash)
        if idem_res.get("status") == "cached":
            return idem_res.get("response")
        if idem_res.get("status") == "in_progress":
            raise HTTPException(status_code=409, detail="Tranche verification already in progress")
        if idem_res.get("status") == "mismatch":
            raise HTTPException(status_code=422, detail="Idempotency key reused with mismatched payload")

    is_valid = payment_provider.verify_payment_signature(
        order_id=req.razorpay_order_id,
        payment_id=req.razorpay_payment_id,
        signature=req.razorpay_signature,
        amount_inr=req.amount_inr,
        user_id=uid
    )

    if not is_valid:
        # Nothing has been recorded yet, so there is nothing to compensate; aborting here would let a bad
        # signature tear down an order that already has collected tranches.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cryptographic payment signature verification failed for tranche."
        )

    # 1. Fetch parent order record from PostgreSQL (must exist)
    stmt = select(OrderRecord).where(OrderRecord.order_id == req.parent_order_id)
    res = await db.execute(stmt)
    order = res.scalars().first()
    if not order:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Parent order {req.parent_order_id} does not exist."
        )

    # 2. Record the verified tranche milestone atomically into dedicated OrderTrancheRecord
    tranche_record_id = f"tranche_{req.parent_order_id}_{req.tranche_index}"
    res_tranche = await db.execute(
        select(OrderTrancheRecord).where(
            OrderTrancheRecord.order_id == req.parent_order_id,
            OrderTrancheRecord.tranche_index == req.tranche_index
        )
    )
    existing_tranche = res_tranche.scalars().first()
    if not existing_tranche:
        new_tranche = OrderTrancheRecord(
            id=tranche_record_id,
            order_id=req.parent_order_id,
            tranche_index=req.tranche_index,
            amount_inr=float(req.amount_inr or getattr(order, "amount_inr", 0.0) or RAZORPAY_TEST_MODE_CEILING_INR),
            razorpay_order_id=req.razorpay_order_id,
            razorpay_payment_id=req.razorpay_payment_id,
            status="SETTLED"
        )
        db.add(new_tranche)
        await db.flush()
    elif existing_tranche.status == "FAILED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This milestone lapsed and was reversed; it can no longer be paid.")
    elif existing_tranche.status == "PENDING":
        existing_tranche.razorpay_order_id = req.razorpay_order_id
        existing_tranche.razorpay_payment_id = req.razorpay_payment_id
        existing_tranche.status = "SETTLED"
        existing_tranche.verified_at = datetime.now(timezone.utc)
        await db.flush()

    # Also log to audit_trail for enterprise audit compliance without days_since_delivery overloading
    res_aud = await db.execute(select(AuditRecord).where(AuditRecord.audit_id == tranche_record_id))
    existing_aud = res_aud.scalars().first()
    if not existing_aud:
        now_iso = datetime.now(timezone.utc).isoformat()
        new_aud = AuditRecord(
            audit_id=tranche_record_id,
            order_id=req.parent_order_id,
            user_id=caller.user_id or caller.sub,
            customer_email=caller.email,
            timestamp=now_iso,
            product_id=order.product_id or "prod_checkout",
            claim_type="TRANCHE_PAYMENT",
            claim_reason=f"Verified tranche {req.tranche_index} via Razorpay",
            decision="SETTLED",
            action_executed="TRANCHE_VERIFY",
            financial_amount_inr=float(req.amount_inr or getattr(order, "amount_inr", 0.0) or RAZORPAY_TEST_MODE_CEILING_INR),
            agentic_commerce_reference_id=req.razorpay_payment_id,
            reasoning_summary=f"Tranche {req.tranche_index} verified and committed."
        )
        db.add(new_aud)
        await db.flush()

    # 3. Query distinct verified paid tranches for this order from PostgreSQL OrderTrancheRecord
    tranche_count_stmt = select(func.count(distinct(OrderTrancheRecord.tranche_index))).where(
        OrderTrancheRecord.order_id == req.parent_order_id,
        OrderTrancheRecord.status == "SETTLED"
    )
    count_res = await db.execute(tranche_count_stmt)
    db_paid_count = count_res.scalar() or 0
    paid_tranches = max(db_paid_count, req.tranche_index)

    # 4. Resolve total tranches
    if req.total_tranches and req.total_tranches > 0:
        total_tranches = req.total_tranches
    elif order and (order.total_amount_inr or order.amount_inr):
        amt = float(order.total_amount_inr or order.amount_inr)
        schedule = compute_tranches(amt)
        total_tranches = schedule[0].tranche_total_count if schedule else 1
    else:
        total_tranches = max(1, req.tranche_index)

    # 5. Atomic state machine:
    # 0 < paid_tranches < total_tranches -> PAID_PARTIAL
    # paid_tranches == total_tranches -> SETTLED
    if 0 < paid_tranches < total_tranches:
        order_status = "PAID_PARTIAL"
    elif paid_tranches >= total_tranches:
        order_status = "SETTLED"
    else:
        order_status = "PENDING"

    order.razorpay_payment_id = req.razorpay_payment_id
    order.status = order_status
    if order_status == "SETTLED":
        order.delivery_status = "PROCESSING"

    await db.commit()
    await db.refresh(order)

    log_debug_telemetry("tranche_verified", {
        "parent_order_id": req.parent_order_id,
        "tranche_index": req.tranche_index,
        "paid_tranches": paid_tranches,
        "total_tranches": total_tranches,
        "order_status": order.status,
        "razorpay_payment_id": req.razorpay_payment_id
    })

    result_payload = {
        "status": "TRANCHE_SETTLED",
        "parent_order_id": req.parent_order_id,
        "tranche_index": req.tranche_index,
        "paid_tranches": paid_tranches,
        "total_tranches": total_tranches,
        "order_status": order.status,
        "razorpay_payment_id": req.razorpay_payment_id,
        "message": f"Tranche {req.tranche_index}/{total_tranches} verified. Order status: {order.status}."
    }

    try:
        import asyncio
        from core.memory import memory_coordinator
        asyncio.create_task(memory_coordinator.persist_episodic_interaction(
            user_id=caller.user_id or "default_user",
            session_id=f"tranche_{req.parent_order_id}",
            interaction_type="tranche_settlement",
            content=f"Settled Tranche {req.tranche_index}/{total_tranches} for Order {req.parent_order_id} (Payment: {req.razorpay_payment_id})",
            metadata={
                "parent_order_id": req.parent_order_id,
                "tranche_index": req.tranche_index,
                "total_tranches": total_tranches,
                "payment_id": req.razorpay_payment_id,
                "order_status": order.status
            }
        ))
    except Exception as exc:
        _log.warning("post-settlement side-effect failed: %s", exc)

    if x_idempotency_key:
        await idempotency_engine.commit_async(x_idempotency_key, result_payload)

    return result_payload


class AbortCheckoutRequest(BaseModel):
    order_id: str
    reason: Optional[str] = "USER_ABORTED_CHECKOUT"
    debited_store_credit_inr: Optional[float] = 0.0
    product_id: Optional[str] = None


@router.post("/abort", summary="Abort Checkout and Execute LIFO Compensation")
@router.post("/tranches/abort", summary="Abort Multi-Tranche Checkout and Execute LIFO Compensation")
async def abort_checkout_and_compensate(
    req: AbortCheckoutRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    """
    Executes automated LIFO Saga compensation:
    (1) Releases Redis InventoryLock
    (2) Transitions saga_states to COMPENSATED_ROLLED_BACK
    (3) Recredits debited store credit and reverts 24h spend
    (4) Transitions order to ABORTED_COMPENSATED
    (5) Broadcasts compensation steps live over /stream/a2a
    """
    from services.saga_rollback import SagaTransactionCoordinator
    uid = caller.user_id or caller.sub or "default_user"
    coordinator = SagaTransactionCoordinator(order_id=req.order_id, user_id=uid)
    receipt = await coordinator.execute_lifo_compensation(
        reason=req.reason or "USER_ABORTED_CHECKOUT",
        debited_store_credit_inr=float(req.debited_store_credit_inr or 0.0),
        product_id=req.product_id
    )
    return {
        "status": "COMPENSATED_ROLLED_BACK",
        "order_id": req.order_id,
        "saga_id": coordinator.saga_id,
        "receipt": receipt,
        "message": "LIFO Saga compensation completed successfully. Redis locks released, store credit recredited, and order marked ABORTED_COMPENSATED."
    }
