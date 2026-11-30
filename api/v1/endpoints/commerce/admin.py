"""Commerce API: admin."""
from typing import Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from services.dlq_retry import dlq_dispatcher
from core.security import (
    get_verified_caller,
    require_merchant_admin,
    AuthenticatedIdentity,
)

from .schemas import ProductCostLoadRequest, SagaRollbackRequest

router = APIRouter()


@router.get("/dlq", summary="Inspect Dead-Letter Queue Records")
async def get_dlq_records(
    admin: AuthenticatedIdentity = Depends(require_merchant_admin)
):
    records = await dlq_dispatcher.get_dead_letters()
    return {"count": len(records), "records": records}


@router.post("/flush-negotiator", summary="Flush Active Pricing Sessions")
async def flush_negotiator_state(
    identity: AuthenticatedIdentity = Depends(get_verified_caller)
):
    """Flushes active negotiation session states cached in Redis."""
    from core.redis_client import get_async_redis_client
    aredis = await get_async_redis_client()
    flushed_count = 0
    if aredis:
        try:
            nego_keys = await aredis.keys("nego:*") or []
            if nego_keys:
                flushed_count = await aredis.delete(*nego_keys)
        except Exception:
            pass
    return {
        "status": "success",
        "message": f"Flushed {flushed_count} active negotiator session keys.",
        "flushed_count": flushed_count
    }


@router.put("/admin/product-costs", summary="Load per-SKU unit costs that feed the negotiation reservation floor")
async def load_product_costs(
    req: ProductCostLoadRequest,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    """Merchant-admin only. Costs are confidential; SKUs without a cost row hold list price (no negotiation)."""
    if caller.role != "merchant_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Merchant admin role required.")
    ids = [c.product_id for c in req.costs]
    if len(set(ids)) != len(ids):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Duplicate product ids in request.")
    from services.product_cost_repo import upsert_unit_costs
    try:
        outcome = await upsert_unit_costs({c.product_id: c.cost_inr for c in req.costs}, updated_by=caller.user_id or caller.sub)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return {"status": "success", "updated": outcome}


@router.post("/saga-rollback", summary="Trigger Saga Rollback")
async def trigger_saga_rollback(
    background_tasks: BackgroundTasks,
    payload: Optional[SagaRollbackRequest] = None,
    admin: AuthenticatedIdentity = Depends(require_merchant_admin)
):
    import uuid
    import time
    from core.redis_bus import redis_bus
    from core.tasks import execute_saga_reversal
    from services.saga_rollback import SagaTransactionCoordinator

    target_id = None
    if payload:
        target_id = payload.saga_id or payload.transaction_id or payload.order_id
    if not target_id:
        target_id = f"saga_{uuid.uuid4().hex[:12]}"

    reason = (payload.reason if payload else None) or "Manual operator intervention via Merchant Governance Console"

    # Check if a tracked saga exists in DB/Redis
    saga_state = SagaTransactionCoordinator.get_saga_state(target_id)
    receipt = None
    if saga_state:
        coord = SagaTransactionCoordinator(
            transaction_id=target_id,
            order_id=saga_state.get("order_id"),
            user_id=saga_state.get("user_id")
        )
        receipt = await coord.rollback(error=reason)
    else:
        # Fallback to durable task reversal
        execute_saga_reversal.delay(target_id)
        receipt = {
            "saga_id": target_id,
            "status": "REVERSAL_ENQUEUED",
            "reason": reason,
            "timestamp": time.time()
        }

    await redis_bus.publish("a2a:telemetry", {
        "id": f"msg_{uuid.uuid4().hex[:8]}",
        "from": "merchant_console",
        "to": "saga_coordinator",
        "method": "saga.reversal.initiate",
        "params": {
            "transaction_id": target_id,
            "reason": reason,
            "receipt": receipt
        },
        "status": "INITIATED",
        "time": time.time(),
        "event": "saga_rollback_initiated"
    })

    return {
        "status": "success",
        "message": "Saga rollback initiated successfully.",
        "transaction_id": target_id,
        "receipt": receipt
    }
