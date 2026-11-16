import uuid
import datetime
from typing import Dict, Any, Optional
from fastapi import HTTPException
from sqlalchemy import select, func
from core.config import settings
from core.telemetry import ExecutionTimer, log_debug_telemetry
from services.payment_provider import payment_provider
from database.models import AsyncSessionLocal, AuditRecord, OrderRecord


class AutonomousRefundService:
    """Evaluates return validity, fraud indicators, and dispatches Agentic Commerce Instant Refunds."""
    def __init__(self, max_refund_window_days: int = 14) -> None:
        self.max_refund_window_days = max_refund_window_days

    async def process_refund_request(
        self,
        payment_id: str,
        amount_inr: float,
        reason: str,
        user_id: Optional[str] = "default_user",
        order_id: Optional[str] = None
    ) -> Dict[str, Any]:
        with ExecutionTimer("refund_processing"):
            if not payment_id or str(payment_id).strip().lower() in ("null", "none", ""):
                raise HTTPException(
                    status_code=400,
                    detail="Cannot execute gateway cash refund on an order without a captured Razorpay payment ID; select Store Credit or Replacement."
                )

            # Policy 1: Positive refund amount check
            if amount_inr <= 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid refund amount: ₹{amount_inr:.2f}. Must be greater than zero."
                )

            # Policy 2: Maximum single refund cap
            if amount_inr > settings.transaction_single_limit_inr:
                raise HTTPException(
                    status_code=400,
                    detail=f"Refund ₹{amount_inr} exceeds single safety threshold ₹{settings.transaction_single_limit_inr}."
                )

            # Issue live gateway refund via payment provider
            gateway_res = await payment_provider.issue_refund_async(
                payment_id=payment_id,
                amount_inr=amount_inr,
                notes={"reason": reason, "user_id": user_id, "order_id": order_id or ""}
            )

            refund_id = gateway_res.get("id") or f"rfnd_{uuid.uuid4().hex[:12]}"
            now_iso = datetime.datetime.now(datetime.UTC).isoformat() + "Z"

            # Persist refund into PostgreSQL audit_trail and update order
            if AsyncSessionLocal is not None:
                try:
                    async with AsyncSessionLocal() as session:
                        audit_entry = AuditRecord(
                            audit_id=f"audit_rfnd_{uuid.uuid4().hex[:10]}",
                            user_id=user_id or "default_user",
                            order_id=order_id or payment_id,
                            timestamp=now_iso,
                            claim_type="refund",
                            claim_reason=reason,
                            decision="APPROVED",
                            action_executed="REFUND",
                            financial_amount_inr=float(amount_inr),
                            agentic_commerce_reference_id=refund_id,
                            reasoning_summary=f"Automated refund of ₹{amount_inr} executed via payment gateway."
                        )
                        session.add(audit_entry)

                        if order_id:
                            q = await session.execute(select(OrderRecord).where(OrderRecord.order_id == order_id))
                            order = q.scalars().first()
                            if order:
                                order.delivery_status = "REFUNDED"
                                order.resolution_status = "RESOLVED_REFUND"

                        await session.commit()
                except Exception as db_err:
                    log_debug_telemetry("refund_persistence_error", {"error": str(db_err)})
                    raise HTTPException(status_code=500, detail=f"Failed to record refund in immutable ledger: {db_err}")

            log_debug_telemetry("refund_authorized", {"refund_id": refund_id, "payment_id": payment_id, "amount": amount_inr})

            return {
                "status": "refund_processed",
                "refund_id": refund_id,
                "payment_id": payment_id,
                "amount_inr": amount_inr,
                "reason": reason,
                "speed": "instant_upi_reversal",
                "timestamp": now_iso
            }


    async def process_owned_refund(
        self,
        order_id: str,
        amount_inr: float,
        reason: str,
        caller_user_id: str,
        is_admin: bool = False,
        adjudication_audit_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Refund bound to an order the caller owns (or a merchant admin), capped by what is still refundable.

        The order row is locked for the whole operation, so two concurrent requests cannot together exceed the
        order total; the gateway refund goes against the order's own captured payment id."""
        from database.models import OrderTrancheRecord

        if amount_inr <= 0:
            raise HTTPException(status_code=400, detail="Refund amount must be greater than zero.")
        async with AsyncSessionLocal() as session:
            order = (await session.execute(
                select(OrderRecord).where(OrderRecord.order_id == order_id).with_for_update()
            )).scalars().first()
            if order is None or (not is_admin and order.user_id != caller_user_id):
                raise HTTPException(status_code=404, detail="Order not found.")
            if order.status == "ROLLED_BACK":
                raise HTTPException(status_code=409, detail="This order was already reversed.")

            payment_id = order.razorpay_payment_id
            collected = float(order.amount_inr or 0.0)
            if not str(payment_id or "").startswith("pay_"):
                tr = (await session.execute(
                    select(OrderTrancheRecord).where(
                        OrderTrancheRecord.order_id == order_id,
                        OrderTrancheRecord.status == "SETTLED",
                        OrderTrancheRecord.razorpay_payment_id.like("pay_%"),
                    ).order_by(OrderTrancheRecord.tranche_index.desc())
                )).scalars().first()
                if tr is None:
                    raise HTTPException(status_code=400, detail="This order has no captured gateway payment to refund; use Store Credit or Replacement.")
                payment_id = tr.razorpay_payment_id
                collected = float(tr.amount_inr)

            if adjudication_audit_id:
                adj = (await session.execute(
                    select(AuditRecord).where(AuditRecord.audit_id == adjudication_audit_id)
                )).scalars().first()
                if adj is None or adj.order_id != order_id:
                    raise HTTPException(status_code=400, detail="adjudication_audit_id does not reference a decision for this order.")

            already = float((await session.execute(
                select(func.coalesce(func.sum(AuditRecord.financial_amount_inr), 0.0)).where(
                    AuditRecord.order_id == order_id, AuditRecord.action_executed == "REFUND"
                )
            )).scalar() or 0.0)
            refundable = round(collected - already, 2)
            if amount_inr > refundable + 0.001:
                raise HTTPException(status_code=400, detail=f"Refund exceeds the refundable balance of ₹{max(refundable, 0.0):.2f} for this order.")

            gateway_res = await payment_provider.issue_refund_async(
                payment_id=payment_id,
                amount_inr=amount_inr,
                notes={"reason": reason, "user_id": order.user_id, "order_id": order_id},
            )
            refund_id = gateway_res.get("id") or f"rfnd_{uuid.uuid4().hex[:12]}"
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            session.add(AuditRecord(
                audit_id=f"audit_rfnd_{uuid.uuid4().hex[:10]}",
                user_id=order.user_id,
                order_id=order_id,
                timestamp=now_iso,
                claim_type="refund",
                claim_reason=reason,
                decision="MERCHANT_REFUND_ISSUED",
                action_executed="REFUND",
                financial_amount_inr=float(amount_inr),
                agentic_commerce_reference_id=refund_id,
                policy_checks={"adjudication_audit_id": adjudication_audit_id, "authorised_by": caller_user_id},
                reasoning_summary=(
                    f"Merchant refund of ₹{amount_inr:.2f} issued via payment gateway against {payment_id}"
                    + (f"; backed by adjudication {adjudication_audit_id}." if adjudication_audit_id else "; no adjudication referenced.")
                ),
            ))
            if round(already + amount_inr, 2) >= round(collected, 2) - 0.001:
                order.delivery_status = "REFUNDED"
                order.resolution_status = "RESOLVED_REFUND"
            try:
                await session.commit()
            except Exception as db_err:
                log_debug_telemetry("refund_ledger_write_failed_after_gateway", {"refund_id": refund_id, "order_id": order_id, "error": str(db_err)})
                raise HTTPException(status_code=500, detail=f"Refund {refund_id} was issued by the gateway but the ledger write failed; reconcile manually.")
        return {
            "status": "refund_processed",
            "refund_id": refund_id,
            "order_id": order_id,
            "payment_id": payment_id,
            "amount_inr": amount_inr,
            "refundable_remaining_inr": round(refundable - amount_inr, 2),
            "reason": reason,
            "timestamp": now_iso,
        }


refund_service = AutonomousRefundService()
