"""Commerce API: audit."""
import json
import datetime
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from core.telemetry import log_debug_telemetry
from services.payment_provider import payment_provider
from services.transaction_gating import transaction_gating
from services.inventory_lock import inventory_lock_manager
from core.security import (
    get_optional_identity,
    require_merchant_admin,
    AuthenticatedIdentity,
)

from .schemas import GatedTransactionAction

router = APIRouter()


@router.get("/audit-trail", summary="Fetch Unified Explainable Transaction Audit Logs")
async def get_audit_trail(
    limit: int = 50,
    tab: str = "all",  # all, gating, saga, resolutions
    order_id: Optional[str] = None,
    identity: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)
):
    limit = max(1, min(limit, 200))
    user_id = None
    if identity and identity.role not in ("merchant_admin", "admin"):
        user_id = identity.user_id or identity.sub

    from database.models import AsyncSessionLocal, AuditRecord, SagaStateRecord, StoreCreditLedgerRecord
    from sqlalchemy import select

    try:
        async with AsyncSessionLocal() as db:
            gating_items = []
            saga_items = []
            resolution_items = []

            # 1. Gating & Checkout Audits
            if tab in ("all", "gating"):
                stmt1 = select(AuditRecord)
                if user_id:
                    stmt1 = stmt1.filter((AuditRecord.user_id == user_id) | (AuditRecord.user_id == "all"))
                if order_id:
                    stmt1 = stmt1.filter(AuditRecord.order_id == order_id)
                if tab == "gating":
                    stmt1 = stmt1.filter(~AuditRecord.action.in_([
                        "saga_rollback", "transaction_reversed", "refund_processed", "claim_evaluated"
                    ]))
                res1 = await db.execute(stmt1.order_by(AuditRecord.timestamp.desc()).limit(limit))
                records = res1.scalars().all()
                for r in records:
                    checks = {}
                    if r.policy_checks:
                        try:
                            checks = json.loads(r.policy_checks) if str(r.policy_checks).startswith("{") else {}
                        except Exception:
                            checks = {}
                    amt = float(r.amount_inr if r.amount_inr is not None else (r.financial_amount_inr or 0.0))
                    gating_items.append({
                        "audit_id": r.audit_id,
                        "category": "gating",
                        "timestamp": r.timestamp or (datetime.datetime.now(datetime.timezone.utc).isoformat() + "Z"),
                        "action": r.action or "checkout_intent_evaluation",
                        "status": r.decision or "completed",
                        "gate_decision": r.gate_decision or r.decision or "APPROVED",
                        "amount_inr": amt,
                        "amount": amt,
                        "order_id": r.order_id,
                        "product_id": r.product_id,
                        "customer_email": r.customer_email or "",
                        "user_intent": r.reasoning_summary or "",
                        "reasoning": r.reasoning_summary or "",
                        "policy_checks": checks
                    })

            # 2. Saga Rollback Receipts
            if tab in ("all", "saga"):
                stmt2 = select(SagaStateRecord)
                if user_id:
                    stmt2 = stmt2.filter(SagaStateRecord.user_id == user_id)
                if order_id:
                    stmt2 = stmt2.filter(SagaStateRecord.order_id == order_id)
                res2 = await db.execute(stmt2.order_by(SagaStateRecord.created_at.desc()).limit(limit))
                sagas = res2.scalars().all()
                for s in sagas:
                    receipt = {}
                    if s.receipt_json:
                        try:
                            receipt = json.loads(s.receipt_json) if str(s.receipt_json).startswith("{") else {}
                        except Exception:
                            receipt = {}
                    ts = s.created_at.isoformat() if hasattr(s.created_at, "isoformat") else str(s.created_at or "")
                    saga_items.append({
                        "audit_id": f"saga_{s.saga_id}",
                        "saga_id": s.saga_id,
                        "category": "saga",
                        "timestamp": ts,
                        "action": "saga_rollback" if s.status in ("ROLLED_BACK", "COMPENSATING") else "saga_execution",
                        "status": s.status,
                        "gate_decision": "ROLLED_BACK" if s.status == "ROLLED_BACK" else s.status,
                        "amount_inr": 0.0,
                        "amount": 0.0,
                        "order_id": s.order_id,
                        "product_id": None,
                        "customer_email": "saga_coordinator@platform.internal",
                        "user_intent": f"Saga transaction status: {s.status}. Halted at {s.current_step or 'Step 2'}. Error: {s.error or 'Compensating actions executed'}.",
                        "reasoning": s.error or f"Saga {s.status} with compensating actions: {receipt.get('compensating_actions', ['Inventory released'])}",
                        "policy_checks": {"saga_rollback_verified": True}
                    })

            # 3. Post-Purchase Resolutions & Store Credit Ledger
            if tab in ("all", "resolutions"):
                stmt3 = select(StoreCreditLedgerRecord)
                if user_id:
                    stmt3 = stmt3.filter(StoreCreditLedgerRecord.user_id == user_id)
                res3 = await db.execute(stmt3.order_by(StoreCreditLedgerRecord.created_at.desc()).limit(limit))
                credits = res3.scalars().all()
                for c in credits:
                    ts = c.created_at.isoformat() if hasattr(c.created_at, "isoformat") else str(c.created_at or "")
                    resolution_items.append({
                        "audit_id": f"sc_{c.id}",
                        "category": "resolutions",
                        "timestamp": ts,
                        "action": f"store_credit_{c.transaction_type.lower()}",
                        "status": "SETTLED",
                        "gate_decision": "APPROVED",
                        "amount_inr": float(c.amount_inr),
                        "amount": float(c.amount_inr),
                        "order_id": c.reference_id,
                        "product_id": None,
                        "customer_email": "wallet_ledger@platform.internal",
                        "user_intent": f"Store Credit {c.transaction_type}: ₹{c.amount_inr:,.2f} for {c.reference_id or 'Resolution'}. Notes: {c.notes or 'Settled'}.",
                        "reasoning": c.notes or f"Store credit ledger adjustment {c.transaction_type}",
                        "policy_checks": {"store_credit_ledger_verified": True}
                    })

                stmt3_aud = select(AuditRecord).filter(
                    AuditRecord.action.in_(["evaluate_claim", "claim_evaluated", "refund_processed", "store_credit_issued", "trade_in_upgrade"])
                )
                if user_id:
                    stmt3_aud = stmt3_aud.filter((AuditRecord.user_id == user_id) | (AuditRecord.user_id == "all"))
                if order_id:
                    stmt3_aud = stmt3_aud.filter(AuditRecord.order_id == order_id)
                res3_aud = await db.execute(stmt3_aud.order_by(AuditRecord.timestamp.desc()).limit(limit))
                claim_auds = res3_aud.scalars().all()
                for r in claim_auds:
                    amt = float(r.amount_inr if r.amount_inr is not None else (r.financial_amount_inr or 0.0))
                    resolution_items.append({
                        "audit_id": r.audit_id,
                        "category": "resolutions",
                        "timestamp": r.timestamp or (datetime.datetime.now(datetime.timezone.utc).isoformat() + "Z"),
                        "action": r.action or "claim_evaluated",
                        "status": r.decision or "RESOLVED",
                        "gate_decision": r.gate_decision or r.decision or "APPROVED",
                        "amount_inr": amt,
                        "amount": amt,
                        "order_id": r.order_id,
                        "product_id": r.product_id,
                        "customer_email": r.customer_email or "",
                        "user_intent": r.reasoning_summary or "",
                        "reasoning": r.reasoning_summary or "",
                        "policy_checks": {"claim_resolved": True}
                    })

            if tab == "gating":
                combined = gating_items
            elif tab == "saga":
                combined = saga_items
            elif tab == "resolutions":
                combined = resolution_items
            else:
                combined = gating_items + saga_items + resolution_items
                combined.sort(key=lambda x: str(x.get("timestamp", "")), reverse=True)

            return {
                "count": len(combined[:limit]),
                "total": len(combined),
                "tab": tab,
                "trail": combined[:limit],
                "tabs": {
                    "gating_count": len(gating_items),
                    "saga_count": len(saga_items),
                    "resolutions_count": len(resolution_items)
                }
            }
    except Exception as e:
        log_debug_telemetry("unified_audit_trail_error", {"error": str(e)})
        records = transaction_gating.get_audit_trail(limit=limit, user_id=user_id)
        return {
            "count": len(records),
            "total": len(records),
            "tab": tab,
            "trail": records,
            "tabs": {
                "gating_count": len(records),
                "saga_count": 0,
                "resolutions_count": 0
            }
        }


@router.get("/audit/gated", summary="List Gated Transactions")
async def list_gated_transactions(
    admin: AuthenticatedIdentity = Depends(require_merchant_admin)
):
    trail = transaction_gating.get_audit_trail(limit=500)
    gated_records = []
    seen_ids = set()

    for t in trail:
        st = str(t.get("status", "")).upper()
        gd = str(t.get("gate_decision", "")).upper()
        act = str(t.get("action", "")).lower()
        if st in ("PENDING", "GATED", "REJECTED") or gd in ("REJECTED", "GATED", "PENDING", "REQUIRES_OVERRIDE") or "gated" in act:
            gid = t.get("order_id") or t.get("audit_id") or t.get("transaction_id") or f"tx_{abs(hash(str(t))) % 1000000}"
            if gid not in seen_ids:
                seen_ids.add(gid)
                normalized = {
                    "id": gid,
                    "customer_email": t.get("customer_email") or t.get("email") or "",
                    "amount_inr": float(t.get("amount_inr") or t.get("amount", 0.0)),
                    "reason": t.get("reasoning") or t.get("reason") or "Velocity anomaly or spend limit exceeded.",
                    "status": st if st in ("PENDING", "GATED", "REJECTED") else ("REJECTED" if gd == "REJECTED" else "GATED"),
                    "timestamp": t.get("timestamp") or "",
                    "product_id": t.get("product_id") or ""
                }
                gated_records.append(normalized)

    # Persisted PostgreSQL gated records
    try:
        from database.models import AsyncSessionLocal, AuditRecord
        from sqlalchemy import select
        async with AsyncSessionLocal() as db:
            res_db = await db.execute(
                select(AuditRecord).filter(
                    (AuditRecord.gate_decision.in_(["GATED", "REQUIRES_OVERRIDE", "REJECTED"])) |
                    (AuditRecord.action.ilike("%gated%"))
                ).order_by(AuditRecord.timestamp.desc()).limit(100)
            )
            db_records = res_db.scalars().all()
            for r in db_records:
                gid = r.order_id or r.audit_id
                if gid not in seen_ids:
                    seen_ids.add(gid)
                    gated_records.append({
                        "id": gid,
                        "customer_email": r.customer_email or "",
                        "amount_inr": float(r.amount_inr or r.financial_amount_inr or 0.0),
                        "reason": r.reasoning_summary or "Autonomous Policy Bound Exceeded.",
                        "status": "GATED" if r.gate_decision != "REJECTED" else "REJECTED",
                        "timestamp": r.timestamp or "",
                        "product_id": r.product_id or ""
                    })
    except Exception as e:
        from core.telemetry import log_debug_telemetry
        log_debug_telemetry("db_gated_query_warning", {"error": str(e)})

    return {
        "status": "success",
        "transactions": gated_records,
        "gated_transactions": gated_records
    }


@router.post("/audit/gated/action", summary="Approve or Reject Gated Transactions")
async def action_gated_transaction(
    req: GatedTransactionAction,
    admin: AuthenticatedIdentity = Depends(require_merchant_admin)
):
    record = transaction_gating.get_order_record(req.transaction_id)
    
    if req.action.upper() == "APPROVE":
        if record and hasattr(record, 'product_id') and record.product_id:
            lock_id = getattr(record, "lock_id", None)
            if not lock_id or lock_id == "unknown_lock":
                raise HTTPException(status_code=400, detail="Missing required inventory lock ID.")
            await inventory_lock_manager.release_lock(record.product_id, lock_id)
        
        if record and hasattr(record, 'amount_inr') and record.amount_inr:
            try:
                await payment_provider.capture_payment_async(getattr(record, "payment_id", None), float(record.amount_inr))
            except Exception as e:
                import logging
                logging.error(f"Payment capture failed for {req.transaction_id}: {e}")
                transaction_gating.record_completed_transaction(req.transaction_id, status="CAPTURE_FAILED")
                raise HTTPException(status_code=500, detail="Payment capture failed")
                
        transaction_gating.record_completed_transaction(req.transaction_id, status="APPROVED")
        return {
            "status": "success",
            "message": f"Transaction {req.transaction_id} approved, locks released, payment captured.",
            "transaction_id": req.transaction_id,
            "action": req.action,
            "reason": req.reason
        }
    elif req.action.upper() == "REJECT":
        if record and hasattr(record, 'product_id') and record.product_id:
            lock_id = getattr(record, "lock_id", None)
            if not lock_id or lock_id == "unknown_lock":
                raise HTTPException(status_code=400, detail="Missing required inventory lock ID.")
            await inventory_lock_manager.release_lock(record.product_id, lock_id)
        transaction_gating.record_completed_transaction(req.transaction_id, status="REJECTED")
        return {
            "status": "success",
            "message": f"Transaction {req.transaction_id} rejected.",
            "transaction_id": req.transaction_id,
            "action": req.action,
            "reason": req.reason
        }
    
    return {"status": "error", "message": "Unknown action"}
