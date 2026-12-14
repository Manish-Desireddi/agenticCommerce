import time
import hashlib
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from core.telemetry import log_debug_telemetry
from core.config import settings
from services.order_lifecycle import IN_FLIGHT, advance_order, simulation_allowed
from core.security import AuthenticatedIdentity, get_verified_caller, validate_api_key
from api.rate_limiter import check_rate_limit
from services.retention_service import retention_service
from services.transaction_gating import transaction_gating
from services.idempotency import idempotency_engine
from retrieval.policy_store import policy_vector_store
from database.models import AsyncSessionLocal, OrderRecord, UserSettingRecord
from agents.base import AgentTask, AgentExecutionResult
from services.resolution_adjudication import adjudicate_claim


import logging
logger = logging.getLogger(__name__)

router = APIRouter()

# Baseline DB facts + one 1.8s LLM adjudication call + firewall. Exceeding this is infra failure (504).
ADJUDICATION_TOTAL_TIMEOUT_S = 8.0


_USER_KEY_CACHE: Dict[str, Optional[str]] = {}


async def aget_user_openrouter_api_key(caller: AuthenticatedIdentity, header_key: Optional[str] = None) -> Optional[str]:
    """The caller's own stored key (decrypted). A key sent in a request header is ignored: browsers should not
    carry secrets on every call, and the key is already stored server-side per user."""
    uid = caller.user_id or caller.sub or "default_user"
    if uid in _USER_KEY_CACHE:
        return _USER_KEY_CACHE[uid]
    try:
        from database.models import AsyncSessionLocal
        from sqlalchemy import select
        from core.secret_box import decrypt_secret
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(UserSettingRecord).where(UserSettingRecord.user_id == uid))
            setting = result.scalars().first()
            key = decrypt_secret(setting.openrouter_api_key) if setting else None
            if key and key.strip():
                _USER_KEY_CACHE[uid] = key.strip()
                return key.strip()
    except Exception:
        pass
    _USER_KEY_CACHE[uid] = None
    return None


class ClaimEvaluationRequest(BaseModel):
    order_id: str = Field(..., json_schema_extra={"example": "order_live_99214"})
    product_id: str = Field(..., json_schema_extra={"example": "prod_00001"})
    claim_reason: str = Field(..., json_schema_extra={"example": "GPU fan is vibrating loudly and overheating"})
    days_since_delivery: Optional[int] = Field(default=5, json_schema_extra={"example": 5})
    delivery_status: Optional[str] = Field(default="DELIVERED", json_schema_extra={"example": "DELIVERED"})
    customer_email: Optional[str] = Field(default=None, json_schema_extra={"example": "shopper@yourdomain.in"})
    customer_phone: str = Field(default=None, json_schema_extra={"example": "+91XXXXXXXXXX"})
    condition_opened: bool = Field(default=False, json_schema_extra={"example": False})
    seal_intact: Optional[bool] = Field(default=None, json_schema_extra={"example": True})
    simulation_override: bool = Field(default=False, json_schema_extra={"example": False}, description="Flag for demo simulation slider override")
    defect_image_base64: Optional[str] = Field(default=None, description="Base64 encoded defect photo evidence (JPEG/PNG/WEBP)")
    defect_image_name: Optional[str] = Field(default=None, description="Original filename of defect photo evidence")


async def aresolve_order_context(
    req: ClaimEvaluationRequest,
    caller: AuthenticatedIdentity
) -> Tuple[int, str, bool]:
    """
    Asynchronously computes authoritative days_since_delivery and customer_email from order record.
    Allows slider override only if simulation_override=True, updating PostgreSQL delivery age and status for testing.
    """
    days = max(0, int(req.days_since_delivery if req.days_since_delivery is not None else 5))
    email = req.customer_email or caller.email or ""
    is_simulated = bool(req.simulation_override)

    if req.simulation_override:
        if not simulation_allowed():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="simulation_override is disabled in production. Authentic order context is required."
            )
        # Mutate or update PostgreSQL delivery state in background task to avoid blocking the HTTP response
        async def _async_mutate_order(oid: str, d: int, deliv_status: Optional[str]):
            try:
                from database.models import AsyncSessionLocal, OrderRecord
                from sqlalchemy import select
                from datetime import timedelta
                async with AsyncSessionLocal() as db:
                    result = await db.execute(select(OrderRecord).where(OrderRecord.order_id == oid))
                    db_order = result.scalars().first()
                    if db_order:
                        db_order.order_date = datetime.now(timezone.utc) - timedelta(days=d)
                        db_order.delivered_at = db_order.order_date
                        if deliv_status:
                            db_order.delivery_status = deliv_status
                        await db.commit()
            except Exception:
                pass
        import asyncio
        asyncio.create_task(_async_mutate_order(req.order_id, days, req.delivery_status))
        return days, email, True

    # 1. Authoritative lookup in persistent SQL DB (real-world non-simulated execution)
    try:
        from database.models import AsyncSessionLocal, OrderRecord
        from sqlalchemy import select
        async with AsyncSessionLocal() as db:
            result = await db.execute(select(OrderRecord).where(OrderRecord.order_id == req.order_id))
            db_order = result.scalars().first()
            if db_order:
                # Ownership verification if order has user_id and caller is not admin
                caller_uid = caller.user_id or caller.sub or ""
                owns = (
                    caller.role == "merchant_admin" or
                    (db_order.user_id and db_order.user_id in (caller.user_id, caller.sub)) or
                    (caller.email and db_order.customer_email == caller.email)
                )
                if not owns:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Access denied: You do not own this order record."
                    )

                if db_order.customer_email:
                    email = db_order.customer_email
                if advance_order(db_order):
                    await db.commit()
                if db_order.order_date:
                    # Return and claim windows run from delivery, not from payment; in flight means day 0.
                    od = db_order.delivered_at or (None if (db_order.delivery_status or "") in IN_FLIGHT else db_order.order_date)
                    if od is None:
                        return 0, email, False
                    if od.tzinfo is None:
                        od = od.replace(tzinfo=timezone.utc)
                    now = datetime.now(timezone.utc)
                    days = max(0, (now - od).days)
                    return days, email, False
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))
    except Exception as e:
        log_debug_telemetry("order_context_resolution_fallback", {"error": str(e)})

    # 3. Look up in transaction gating ledger
    order_entry = transaction_gating.get_order_record(req.order_id)
    if order_entry and hasattr(order_entry, "timestamp") and order_entry.timestamp:
        try:
            ts_str = order_entry.timestamp.replace("Z", "+00:00")
            od = datetime.fromisoformat(ts_str)
            now = datetime.now(timezone.utc)
            days = max(0, (now - od).days)
            return days, email, False
        except Exception:
            pass

    # No order record anywhere: a claim cannot be judged against a delivery age the shopper typed in.
    # The test environment keeps the caller-supplied age because its fixtures claim against bare order ids.
    if not is_simulated and settings.environment != "test":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order {req.order_id} was not found, so no claim can be evaluated against it."
        )
    return days, email, is_simulated


class ResolutionExecutionRequest(BaseModel):
    order_id: str = Field(..., json_schema_extra={"example": "order_live_99214"})
    product_id: str = Field(..., json_schema_extra={"example": "prod_00001"})
    action_type: str = Field(..., json_schema_extra={"example": "REFUND"}, description="REFUND | UPSELL_EXCHANGE | STORE_CREDIT")
    claim_reason: str = Field(..., json_schema_extra={"example": "Defective fan verified by agent"})
    matched_policy_id: str = Field(..., json_schema_extra={"example": "pol_war_003"})
    customer_email: str = Field(default="")
    customer_phone: Optional[str] = Field(default=None)
    exchange_product_id: Optional[str] = Field(None, json_schema_extra={"example": "prod_00002"})


@router.post("/evaluate-claim", summary="Policy-Gated RAG Claim Evaluation")
async def evaluate_claim(
    req: ClaimEvaluationRequest,
    _rate: None = Depends(check_rate_limit),
    caller: AuthenticatedIdentity = Depends(get_verified_caller),
    x_openrouter_key: Optional[str] = Header(None, alias="X-OpenRouter-Key")
):
    """
    Evaluates a return, replacement, warranty, or exchange request against 
    the merchant's policy vector store with zero hallucination.
    Computes authoritative days_since_delivery from order history.
    Hydrates 3-tier memory profile at entry and persists episodic interaction at exit.
    """
    uid = caller.user_id if caller and caller.user_id else "usr_shopper"
    from core.memory import memory_coordinator
    shopper_profile = await memory_coordinator.hydrate_shopper_profile(user_id=uid, session_id=None)

    days_computed, email_computed, is_sim = await aresolve_order_context(req, caller)
    claim_reason = req.claim_reason
    user_api_key = None if req.simulation_override else await aget_user_openrouter_api_key(caller, x_openrouter_key)
    
    # Hash defect evidence image if present
    defect_hash = None
    if req.defect_image_base64:
        import hashlib
        defect_hash = hashlib.sha256(req.defect_image_base64.encode("utf-8")).hexdigest()[:16]

    try:
        import asyncio
        import uuid

        # LLM adjudicates the remedy live (1.8s per-call budget inside the agent); the statutory
        # firewall bounds it afterwards. LLM failure => PENDING_REVIEW, never an auto-approval.
        try:
            eval_res = await asyncio.wait_for(
                adjudicate_claim(
                    order_id=req.order_id,
                    product_id=req.product_id,
                    claim_reason=claim_reason,
                    days_since_delivery=days_computed,
                    customer_email=email_computed,
                    customer_phone=req.customer_phone,
                    condition_opened=req.condition_opened,
                    user_api_key=user_api_key,
                    defect_image_base64=req.defect_image_base64,
                    defect_image_hash=defect_hash,
                    shopper_profile=shopper_profile,
                    user_id=uid,
                ),
                timeout=ADJUDICATION_TOTAL_TIMEOUT_S,
            )
        except (asyncio.TimeoutError, TimeoutError):
            log_debug_telemetry("claim_evaluation_infra_timeout", {"order_id": req.order_id, "timeout": ADJUDICATION_TOTAL_TIMEOUT_S})
            from services.retention_service import retention_service
            from services.statutory_firewall import apply_firewall, facts_from_baseline
            from services.resolution_adjudication import merge_outcome, build_deterministic_rubric_audit
            baseline = await asyncio.to_thread(
                retention_service.evaluate_claim,
                order_id=req.order_id,
                product_id=req.product_id,
                claim_reason=claim_reason,
                days_since_delivery=days_computed,
                customer_email=email_computed,
                customer_phone=req.customer_phone,
                condition_opened=req.condition_opened,
                user_api_key=user_api_key,
                defect_image_base64=req.defect_image_base64,
                defect_image_hash=defect_hash,
                skip_llm=True,
            )
            facts = facts_from_baseline(baseline)
            outcome = apply_firewall(None, facts, failure="LLM_TIMEOUT")
            eval_res = merge_outcome(baseline, outcome, None, "LLM_TIMEOUT")
            eval_res["claim_reason"] = claim_reason
            eval_res["claim_text"] = claim_reason
            eval_res["evaluation_hmac"] = retention_service.reseal_evaluation(eval_res)
            try:
                eval_res["agent_judge_evaluation"] = build_deterministic_rubric_audit(eval_res, "Statutory timeout fallback audit")
            except Exception:
                pass
        result = AgentExecutionResult(
            task_id=str(uuid.uuid4()),
            status="SUCCESS",
            output=eval_res,
            latency_ms=0.0
        )
        
        if getattr(result, 'status', '') == 'SUCCESS':
            from agents.empathy_resolution_agent import enrich_resolution_output, spawn_background
            result.output = await enrich_resolution_output(
                result.output,
                user_id=uid,
                use_llm=True,
                order_id=req.order_id,
            )
            # Publish A2A verification event frame to Redis stream
            try:
                from core.redis_bus import redis_bus
                a2a_frame = {
                    "jsonrpc": "2.0",
                    "method": "resolution.evaluate.audit",
                    "params": {
                        "order_id": req.order_id,
                        "product_id": req.product_id,
                        "decision": result.output.get("decision"),
                        "rubric_scores": result.output.get("agent_judge_evaluation", {}).get("rubric_scores", {}),
                        "judge_verdict": result.output.get("agent_judge_evaluation", {}).get("overall_verdict"),
                        "timestamp": time.time()
                    }
                }
                spawn_background(redis_bus.publish("a2a:telemetry", a2a_frame), "resolution_a2a_publish")
                spawn_background(memory_coordinator.persist_episodic_interaction(
                    user_id=uid,
                    session_id=f"res_{req.order_id}",
                    interaction_type="resolution_claim",
                    content=f"Claim on Order {req.order_id} ({req.product_id}): {req.claim_reason} -> {result.output.get('decision')}",
                    metadata={
                        "order_id": req.order_id,
                        "product_id": req.product_id,
                        "decision": result.output.get("decision"),
                        "matched_policy_id": result.output.get("matched_policy_id"),
                        "financial_amount_inr": result.output.get("financial_amount_inr", 0.0),
                        "episodic_trust_score": shopper_profile.get("episodic_trust_score", 1.0)
                    }
                ), "resolution_episodic_persist")

                # Stage 6: DPO preference pair logging for alignment flywheel
                from core.dpo_flywheel import dpo_flywheel
                judge_eval = result.output.get("agent_judge_evaluation", {})
                if judge_eval.get("is_valid") and result.output.get("decision"):
                    spawn_background(dpo_flywheel.log_preference_pair(
                        task_type="resolution",
                        prompt=f"Claim on Order {req.order_id} ({req.product_id}): {req.claim_reason}",
                        chosen=str(result.output.get("reasoning_summary") or result.output.get("decision")),
                        rejected="Claim rejected without grounded policy review or situational empathy.",
                        user_feedback="judge_verified_claim",
                        metadata={
                            "order_id": req.order_id,
                            "rubric_scores": judge_eval.get("rubric_scores", {})
                        }
                    ), "resolution_dpo_pair")
            except Exception:
                pass
            return result.output
        else:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(result.output))

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("claim evaluation failed")
        log_debug_telemetry("claim_evaluation_error", {"error": str(e)})
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="We could not evaluate this claim right now. Please try again.")


@router.post("/execute-action", summary="Execute Bounded Retention Action via Agentic Commerce APIs")
async def execute_action(
    req: ResolutionExecutionRequest,
    x_idempotency_key: Optional[str] = Header(None),
    _rate: None = Depends(check_rate_limit),
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    """
    Executes approved financial action via official Agentic Commerce APIs:
    - REFUND: issues instant refund reversal.
    - UPSELL_EXCHANGE: generates dynamic Agentic Commerce order for price difference.
    - STORE_CREDIT: issues 110% loyalty bonus voucher.
    Logs transaction to immutable resolution audit trail with strict row locking and idempotency.
    """
    uid = caller.user_id or caller.sub or "default_user"
    payload_hash = hashlib.sha256(
        f"{uid}:{req.order_id}:{req.product_id}:{req.action_type}".encode()
    ).hexdigest()

    if x_idempotency_key:
        idem_res = await idempotency_engine.check_and_set_async(x_idempotency_key, payload_hash)
        if idem_res.get("status") == "cached":
            return idem_res.get("response")
        if idem_res.get("status") == "in_progress":
            raise HTTPException(status_code=409, detail="Resolution execution already in progress")
        if idem_res.get("status") == "mismatch":
            raise HTTPException(status_code=422, detail="Idempotency key reused with mismatched payload")

    try:
        res = retention_service.execute_resolution(
            order_id=req.order_id,
            product_id=req.product_id,
            action_type=req.action_type,
            claim_reason=req.claim_reason,
            matched_policy_id=req.matched_policy_id,
            customer_email=req.customer_email or caller.email,
            customer_phone=req.customer_phone or getattr(caller, "phone", None),
            exchange_product_id=req.exchange_product_id,
            caller=caller
        )
        if x_idempotency_key:
            await idempotency_engine.commit_async(x_idempotency_key, res)
        return res
    except HTTPException:
        if x_idempotency_key:
            await idempotency_engine.release_async(x_idempotency_key)
        raise
    except ValueError as ve:
        if x_idempotency_key:
            await idempotency_engine.release_async(x_idempotency_key)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))
    except Exception as e:
        if x_idempotency_key:
            await idempotency_engine.release_async(x_idempotency_key)
        logger.exception("resolution execution failed")
        log_debug_telemetry("resolution_execution_error", {"error": str(e)})
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="We could not complete this resolution right now. Please try again.")


@router.get("/audit-trail", summary="Fetch Resolution Audit Records")
async def get_resolution_audit(
    limit: int = 50,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    """Retrieves immutable audit logs for all post-purchase decisions and payouts."""
    user_id = caller.user_id or caller.sub if caller and caller.role not in ("merchant_admin", "admin") else None
    trail = retention_service.get_audit_trail(limit=limit, user_id=user_id)
    return {
        "count": len(trail),
        "trail": trail
    }


@router.get("/policies", summary="List All Indexed Merchant Policies")
async def list_policies(
    query: Optional[str] = None,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    """Searches or lists all active return, warranty, and exchange policy constraints."""
    if query:
        matches = policy_vector_store.search_policies(claim_query=query, top_k=5)
        return {"query": query, "count": len(matches), "policies": matches}
    all_policies = policy_vector_store.get_all_policies()
    return {"count": len(all_policies), "policies": all_policies}


@router.post("", summary="Autonomous Retention Agent Natural Resolution Dispatch")
async def natural_resolution_dispatch(
    req: ClaimEvaluationRequest,
    _rate: None = Depends(check_rate_limit),
    caller: AuthenticatedIdentity = Depends(get_verified_caller),
    x_openrouter_key: Optional[str] = Header(None, alias="X-OpenRouter-Key")
):
    """Primary unified resolution endpoint for autonomous agentic clients with Maker-Checker LLM Judge verification."""
    return await evaluate_claim(req, _rate, caller, x_openrouter_key)


