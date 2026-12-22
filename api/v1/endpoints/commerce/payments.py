"""Commerce API: payments."""
import hashlib
import json
import datetime
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Header, status
from core.config import settings
from core.telemetry import log_debug_telemetry
from services.payment_provider import payment_provider
from services.transaction_gating import transaction_gating
from services.idempotency import idempotency_engine
from services.inventory_lock import inventory_lock_manager
from services.refund_service import refund_service
from services.tax_engine import tax_engine
from api.rate_limiter import check_rate_limit
from core.security import (
    get_verified_caller,
    require_merchant_admin,
    require_signing_secret,
    AuthenticatedIdentity,
)
from retrieval.chroma_store import chroma_catalog_store

from .schemas import CreateOrderRequest, DirectCheckoutRequest, PaymentVerifyRequest, RefundRequest

router = APIRouter()


def select_product_id(product_id: str):
    from database.models import ProductRecord
    from sqlalchemy import select
    return select(ProductRecord.id).where(ProductRecord.id == product_id)


def _policy_signature(order_id: str, net_inr: float, credit_inr: float, gateway_order_id: Optional[str],
                      product_id: Optional[str], quantity: int, user_id: str) -> str:
    """HMAC over every field settlement later trusts, so verify-payment never has to believe the client."""
    import hmac
    msg = "|".join([
        order_id, f"{net_inr:.2f}", f"{credit_inr:.2f}", gateway_order_id or "", product_id or "",
        str(int(quantity)), user_id, "APPROVED",
    ]).encode("utf-8")
    return hmac.new(require_signing_secret(), msg, hashlib.sha256).hexdigest()


async def _live_stock(product_id: str) -> Optional[int]:
    """Stock from the products table, the source of truth that settlement decrements; None if the SKU has no row."""
    from database.models import AsyncSessionLocal, ProductRecord
    from sqlalchemy import select
    if AsyncSessionLocal is None:
        return None
    try:
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(ProductRecord.stock_quantity, ProductRecord.in_stock).where(ProductRecord.id == product_id))).first()
    except Exception:
        return None
    if row is None:
        return None
    return int(row[0] or 0) if row[1] is not False else 0


async def _lease_unit_price(aredis, lease_id: Optional[str], user_id: str, product_id: str, quantity: int) -> Optional[float]:
    """Unit price of a live, accepted negotiation lease issued to this user for this product and quantity.

    A lease is priced for the quantity that was negotiated; reusing it for a different quantity would let a
    one-unit bargain discount a bulk order."""
    import time
    if not (aredis and lease_id):
        return None
    try:
        raw = await aredis.get(f"neg_lease:{lease_id}")
        if not raw:
            return None
        lease = json.loads(raw)
    except Exception:
        return None
    if (
        lease.get("lease_id") == lease_id
        and lease.get("user_id") == user_id
        and lease.get("product_id") == product_id
        and lease.get("accepted") is True
        and float(lease.get("expires_at", 0)) > time.time()
        and int(lease.get("quantity", 1)) == int(quantity)
    ):
        return float(lease["agreed_price_inr"])
    return None


@router.post("/checkout", summary="Execute Bounded Checkout with Enterprise Gating & Idempotency")
async def trigger_checkout(
    req: DirectCheckoutRequest,
    x_idempotency_key: Optional[str] = Header(None),
    _rate: None = Depends(check_rate_limit),
    identity: AuthenticatedIdentity = Depends(get_verified_caller)
):
    from core.react_loop import react_loop, ReActUnavailableError
    from agents.base import AgentTask
    from core.memory import memory_coordinator
    import hashlib
    import json

    uid = identity.user_id if identity and identity.user_id else "usr_shopper"
    shopper_profile = await memory_coordinator.hydrate_shopper_profile(user_id=uid, session_id=None)
    
    idem_key = x_idempotency_key or req.idempotency_key
    if not idem_key:
        raise HTTPException(status_code=400, detail="Idempotency key missing")
    payload_hash = hashlib.sha256(json.dumps(req.model_dump(), sort_keys=True).encode()).hexdigest()
    
    idem_status = idempotency_engine.check_and_set(idem_key, payload_hash)
    if idem_status["status"] == "cached":
        return idem_status["response"]
    elif idem_status["status"] == "mismatch":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=idem_status["message"])
        
    try:
        task = AgentTask(
            task_id=f"checkout_{abs(hash(req.product_id)) % 1000000}",
            instruction=req.user_intent,
            parameters={
                "action": "checkout",
                "product_id": req.product_id,
                "email": identity.email,
                "phone": identity.phone,
                "customer_id": identity.sub,
                "customer_tier": identity.tier,
                "claims": identity.to_context(),
                "idempotency_key": idem_key,
            }
        )
        
        result = await react_loop.execute(task)

        # Parse the result
        # The unified loop returns output with "agent_result", "agent_explanation"
        agent_result = result.output.get("agent_result", {})
        metadata = agent_result.get("metadata", {})
        
        # We assume the tool returns a checkout_res payload, which we pass through
        # The unified loop returns the final trace or recommendations.
        # If ReAct is used, result.output contains "react_trace".
        checkout_res = metadata.get("checkout_res", {})
        if not checkout_res and "checkout" in result.output:
             checkout_res = result.output["checkout"]
             
        if not checkout_res:
             checkout_res = {
                "status": "failed",
                "checkout_status": "FAILED",
                "error": "Agentic checkout failed to yield a valid order payload.",
                "details": result.output
             }
        elif isinstance(checkout_res, dict) and "status" not in checkout_res:
             checkout_res["status"] = result.status.lower() if hasattr(result, "status") and isinstance(result.status, str) else "success"

        # Persist order record if approved so it immediately surfaces on /orders and /resolution
        if isinstance(checkout_res, dict) and checkout_res.get("checkout_status") == "APPROVED_AND_READY":
            try:
                from database.models import AsyncSessionLocal, OrderRecord
                from sqlalchemy import select
                import datetime
                import uuid
                async with AsyncSessionLocal() as db:
                    order_id = checkout_res.get("order_id") or f"order_{uuid.uuid4().hex[:12]}"
                    checkout_res["order_id"] = order_id
                    res = await db.execute(select(OrderRecord).filter_by(order_id=order_id))
                    existing = res.scalars().first()
                    if not existing:
                        amt = float(checkout_res.get("amount_inr") or 0.0)
                        prod = chroma_catalog_store.get_product_by_id(req.product_id)
                        unit_price = float(prod.get("price_inr", amt)) if prod else amt
                        qty = getattr(req, "quantity", 1) or 1
                        list_price = round(unit_price * qty, 2)
                        if amt <= 0.0:
                            amt = list_price
                        disc_src = "NONE"
                        if amt < list_price:
                            disc_src = "NEGOTIATION_LEASE" if getattr(req, "negotiation_lease_id", None) else "DISCOUNTED"
                        new_order = OrderRecord(
                            order_id=order_id,
                            user_id=identity.sub,
                            customer_email=identity.email,
                            product_id=req.product_id,
                            amount_inr=amt,
                            total_amount_inr=amt,
                            list_price_inr=list_price,
                            discount_source=disc_src,
                            quantity=qty,
                            order_date=datetime.datetime.now(datetime.timezone.utc),
                            delivery_status="PROCESSING"
                        )
                        db.add(new_order)
                        await db.commit()
            except Exception as order_persist_err:
                from core.telemetry import log_debug_telemetry
                log_debug_telemetry("trigger_checkout_order_persist_warning", {"error": str(order_persist_err)})

        # Commit Idempotency only on success; release on failure to allow safe retries
        if isinstance(checkout_res, dict) and (
            checkout_res.get("status") in ("failed", "circuit_break", "error")
            or checkout_res.get("checkout_status") in ("FAILED", "CIRCUIT_BREAK")
        ):
            idempotency_engine.release(idem_key)
        else:
            idempotency_engine.commit(idem_key, checkout_res)
            try:
                import asyncio
                asyncio.create_task(memory_coordinator.persist_episodic_interaction(
                    user_id=uid,
                    session_id=f"chk_{req.product_id}",
                    interaction_type="checkout_gate",
                    content=f"Checkout Product: {req.product_id} | Qty: {req.quantity} | Intent: {req.user_intent}",
                    metadata={"product_id": req.product_id, "quantity": req.quantity, "status": "APPROVED"}
                ))
            except Exception:
                pass
        return checkout_res

    except ReActUnavailableError as exc:
        idempotency_engine.release(idem_key)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Checkout is temporarily unavailable. You were not charged. Please try again shortly.",
            headers={"X-Error-Code": exc.error_code},
        )
    except Exception as e:
        idempotency_engine.release(idem_key)
        log_debug_telemetry("checkout_processing_error", {"error": type(e).__name__})
        return {
            "status": "failed",
            "error": "CHECKOUT_PROCESSING_ERROR",
            "detail": "Checkout processing encountered an error. You were not charged. Please try again."
        }


@router.post("/create-order", summary="Initiate Autonomous Order Settlement with Cryptographic Policy Gating")
async def create_order(
    req: CreateOrderRequest,
    x_idempotency_key: Optional[str] = Header(None),
    _rate: None = Depends(check_rate_limit),
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
) -> Dict[str, Any]:
    """
    Evaluates dynamic policy bounds for caller, creates order payload,
    and signs an HMAC-SHA256 gating signature to prevent client-side tampering,
    strictly guarded by distributed idempotency deduplication.
    """
    import hmac
    import hashlib
    import uuid
    import time

    user_id = caller.user_id or caller.sub
    quantity = int(req.quantity)

    target_product_id = req.product_id or ""
    if req.items and len(req.items) > 0:
        target_product_id = req.product_id or req.items[0].get("product_id") or "prod_cart_bundle"

    if x_idempotency_key:
        payload_hash = hashlib.sha256(
            f"{user_id}:{target_product_id}:{req.amount_inr}:{quantity}".encode()
        ).hexdigest()
        idem_res = await idempotency_engine.check_and_set_async(x_idempotency_key, payload_hash)
        if idem_res.get("status") == "cached":
            return idem_res.get("response")
        if idem_res.get("status") == "in_progress":
            raise HTTPException(status_code=409, detail="Order creation already in progress")
        if idem_res.get("status") == "mismatch":
            raise HTTPException(status_code=422, detail="Idempotency key reused with mismatched payload")

    from core.redis_client import get_async_redis_client
    aredis = await get_async_redis_client()

    # Step-up evidence is the server-issued token alone; evaluate_checkout_intent validates it against the user.
    resolved_step_up_verified = False

    # 1. Authoritative price resolution (Support multi-item cart or single product)
    authoritative_unit_price = None
    target_product_id = req.product_id or ""

    if req.items and len(req.items) > 0:
        total_multi_amt = 0.0
        target_product_id = req.product_id or req.items[0].get("product_id") or "prod_cart_bundle"
        for line_item in req.items:
            itm_id = line_item.get("product_id") or line_item.get("id")
            itm_qty = int(line_item.get("quantity", 1))
            itm_price = None
            if itm_id:
                p_cat = chroma_catalog_store.get_product_by_id(itm_id)
                if p_cat:
                    itm_price = float(p_cat.get("price_inr", 0.0))
                else:
                    from database.models import AsyncSessionLocal, ProductRecord
                    from sqlalchemy import select
                    if AsyncSessionLocal is not None:
                        async with AsyncSessionLocal() as db_p:
                            res_p = await db_p.execute(select(ProductRecord).filter(ProductRecord.id == itm_id))
                            db_prod_item = res_p.scalars().first()
                            if db_prod_item:
                                if not db_prod_item.in_stock or int(db_prod_item.stock_quantity or 0) < itm_qty:
                                    raise HTTPException(status_code=400, detail=f"Product {itm_id} is out of stock")
                                itm_price = float(db_prod_item.price_inr)
            if itm_price is None or itm_price <= 0:
                raise HTTPException(status_code=404, detail=f"Product {itm_id} not found in catalog")
            leased = await _lease_unit_price(aredis, line_item.get("negotiation_lease_id"), user_id, str(itm_id), itm_qty)
            if leased is not None:
                itm_price = min(itm_price, leased)
            if itm_qty < 1 or itm_qty > 100:
                raise HTTPException(status_code=400, detail=f"Invalid quantity for product {itm_id}")
            live = await _live_stock(str(itm_id))
            if live is not None:
                if live < itm_qty:
                    raise HTTPException(status_code=400, detail=f"Product {itm_id} is out of stock")
            elif p_cat is not None:
                stock = p_cat.get("stock_quantity")
                if p_cat.get("in_stock") is False or (stock is not None and int(stock) < itm_qty):
                    raise HTTPException(status_code=400, detail=f"Product {itm_id} is out of stock")
            total_multi_amt += round(itm_price * itm_qty, 2)
        amount = round(total_multi_amt, 2)
    else:
        if not target_product_id:
            raise HTTPException(status_code=400, detail="Missing required product_id or items payload")

        authoritative_unit_price = await _lease_unit_price(aredis, req.negotiation_lease_id, user_id, target_product_id, quantity)

        if authoritative_unit_price is None:
            prod = chroma_catalog_store.get_product_by_id(target_product_id)
            if prod:
                authoritative_unit_price = float(prod.get("price_inr", 0.0))
                if not prod.get("in_stock", True):
                    raise HTTPException(status_code=400, detail=f"Product {target_product_id} is out of stock")
            else:
                from database.models import AsyncSessionLocal, ProductRecord
                from sqlalchemy import select
                async with AsyncSessionLocal() as db:
                    res = await db.execute(select(ProductRecord).filter(ProductRecord.id == target_product_id))
                    db_prod = res.scalars().first()
                    if db_prod:
                        authoritative_unit_price = float(db_prod.price_inr)
                        if not db_prod.in_stock:
                            raise HTTPException(status_code=400, detail=f"Product {target_product_id} is out of stock")

            if authoritative_unit_price is None or authoritative_unit_price <= 0:
                raise HTTPException(status_code=404, detail=f"Product {target_product_id} not found in catalog")

        live = await _live_stock(target_product_id)
        if live is not None and live < quantity:
            raise HTTPException(status_code=400, detail=f"Product {target_product_id} has only {live} unit(s) in stock")

        amount = round(authoritative_unit_price * quantity, 2)

    # 2. Fetch user-specific dynamic single limit from Redis or settings
    single_limit = settings.transaction_single_limit_inr
    daily_cap = settings.transaction_daily_cap_inr
    if aredis:
        try:
            cached_conf = await aredis.get(f"config:{user_id}")
            if cached_conf:
                parsed_conf = json.loads(cached_conf)
                if "single_limit_inr" in parsed_conf:
                    single_limit = float(parsed_conf["single_limit_inr"])
                if "daily_cap_inr" in parsed_conf:
                    daily_cap = float(parsed_conf["daily_cap_inr"])
        except Exception:
            pass

    # 3. Evaluate Policy
    gating_eval = transaction_gating.evaluate_checkout_intent(
        amount_inr=amount,
        product_id=target_product_id,
        user_intent=req.user_intent or "Autonomous Instant Purchase",
        user_id=user_id,
        step_up_verified=resolved_step_up_verified,
        hitl_confirmed=False,
        step_up_pin=None,
        step_up_token=req.step_up_token
    )

    if gating_eval.get("gate_decision") == "STEP_UP_REQUIRED":
        return {
            "status": "STEP_UP_REQUIRED",
            "challenge_type": "INLINE_HITL_PIN",
            "amount_inr": amount,
            "product_id": req.product_id,
            "quantity": quantity,
            "detail": gating_eval.get("reason") or f"Transaction ₹{amount:,.2f} exceeds ₹1,00,000 INR threshold. Inline Step-Up HITL PIN authorization required."
        }

    if not gating_eval.get("approved"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=gating_eval.get("reason") or f"Transaction ₹{amount:,.2f} exceeds policy limit bound. Step-up authorization required."
        )

    # 3. Store Credit Deductions (if requested)
    credit_applied = 0.0
    if req.apply_store_credit:
        from database.models import AsyncSessionLocal, UserSettingRecord
        from sqlalchemy import select
        if AsyncSessionLocal is not None:
            try:
                async with AsyncSessionLocal() as db_usr:
                    res = await db_usr.execute(select(UserSettingRecord).filter_by(user_id=user_id))
                    usr_rec = res.scalars().first()
                    if usr_rec and usr_rec.store_credit_balance_inr:
                        credit_applied = min(float(usr_rec.store_credit_balance_inr), amount)
            except Exception as sc_err:
                log_debug_telemetry("store_credit_fetch_error", {"error": str(sc_err)})

    net_payable_amount = round(max(0.0, amount - credit_applied), 2)

    # 4. Gateway order first: the policy signature binds its id, so a payment made against any other
    # gateway order cannot settle this one. No gateway means no payable order, never a fabricated one.
    order_id = f"ORD-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    razorpay_order_id = None
    payment_id = None
    if net_payable_amount > 0:
        rz_order = payment_provider.create_order(
            amount_inr=net_payable_amount,
            receipt_id=order_id,
            # Gateway notes are set server-side and echoed on every payment/refund event, so the webhook
            # can find the local order and release the right hold without trusting anything client-sent.
            notes={"product_id": target_product_id, "user_id": user_id, "audit_id": gating_eval["audit_id"],
                   "order_id": order_id, "quantity": str(quantity), "credit_inr": f"{credit_applied:.2f}"}
        )
        razorpay_order_id = rz_order.get("id")
    else:
        payment_id = f"credit_{uuid.uuid4().hex[:12]}"

    gating_signature = _policy_signature(
        order_id, net_payable_amount, credit_applied, razorpay_order_id, target_product_id, quantity, user_id
    )

    result_payload = {
        "status": "APPROVED",
        "order_id": order_id,
        "payment_id": payment_id,
        "amount_inr": net_payable_amount,
        "gross_amount_inr": amount,
        "credit_applied_inr": credit_applied,
        "amount_paise": int(round(net_payable_amount * 100)),
        "currency": "INR",
        "product_id": target_product_id,
        "quantity": quantity,
        "gating_signature": gating_signature,
        "razorpay_order_id": razorpay_order_id,
        "razorpay_key_id": payment_provider.key_id,
        "audit_id": gating_eval["audit_id"],
        "policy_checks": {
            "single_transaction_bound": True,
            "daily_spend_cap": True,
            "positive_value_check": True,
            "store_credit_applied": credit_applied > 0
        }
    }

    if x_idempotency_key:
        await idempotency_engine.commit_async(x_idempotency_key, result_payload)

    return result_payload


@router.post("/verify-payment", summary="Verify Agentic Commerce Payment Signature and Settle Audit Trail")
async def verify_payment(
    req: PaymentVerifyRequest,
    _rate: None = Depends(check_rate_limit),
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    import hmac
    uid = caller.user_id or caller.sub or "default_user"
    credit_applied = round(max(0.0, float(req.credit_applied_inr or 0.0)), 2)
    qty = int(req.quantity or 1)

    # 1. Policy signature: proves create-order approved exactly this order, amount, credit and gateway order.
    policy_ok = False
    if req.gating_signature:
        for candidate_uid in dict.fromkeys([uid, caller.sub]):
            if not candidate_uid:
                continue
            expected = _policy_signature(
                req.order_id, float(req.amount_inr), credit_applied, req.razorpay_order_id,
                req.product_id, qty, candidate_uid,
            )
            if hmac.compare_digest(expected, req.gating_signature):
                policy_ok = True
                break
    if not policy_ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Agentic Commerce payment signature or HMAC policy tampering detected."
        )

    # 2. Payment proof: a gateway signature for the gateway order the policy signature is bound to.
    # Only an order fully covered by store credit may settle without one.
    if req.amount_inr > 0:
        gateway_ok = bool(
            req.razorpay_order_id
            and str(req.payment_id).startswith("pay_")
            and payment_provider.verify_payment_signature(
                order_id=req.order_id,
                payment_id=req.payment_id,
                signature=req.signature or "",
                gateway_order_id=req.razorpay_order_id,
            )
        )
        if not gateway_ok:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Gateway payment signature missing or invalid; the order is not paid."
            )
    elif credit_applied <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Nothing to settle for a zero-value order.")

    # 3. Replay guard: one approved order settles once.
    from database.models import AsyncSessionLocal as _Session, OrderRecord as _Order
    from sqlalchemy import select as _select
    if _Session is not None:
        async with _Session() as _db:
            if (await _db.execute(_select(_Order.order_id).filter_by(order_id=req.order_id))).first():
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Order already settled.")

    # Distributed Saga Coordinator Execution with Dual-Write State Progression
    from services.saga_rollback import SagaTransactionCoordinator
    saga = SagaTransactionCoordinator(
        transaction_id=f"saga_{req.order_id}",
        order_id=req.order_id,
        user_id=uid
    )

    # Step 1: Inventory Lock Handshake
    async def act_lock(**kwargs):
        if req.product_id and req.lock_id:
            await inventory_lock_manager.release_lock(req.product_id, req.lock_id)
        return {"lock_released": True}

    async def comp_lock(**kwargs):
        if req.product_id:
            await inventory_lock_manager.acquire_lock(req.product_id, uid)

    saga.add_step("inventory_lock_settle", act_lock, comp_lock)

    # Step 1b: Decrement stock before any money is captured; an oversold order fails here, not after payment.
    stock_taken = False

    async def act_stock(**kwargs):
        nonlocal stock_taken
        from database.models import AsyncSessionLocal, ProductRecord
        from sqlalchemy import update
        if AsyncSessionLocal is None or not req.product_id:
            return {"stock_decremented": False}
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                update(ProductRecord)
                .where(ProductRecord.id == req.product_id, ProductRecord.stock_quantity >= qty)
                .values(stock_quantity=ProductRecord.stock_quantity - qty)
            )
            if res.rowcount == 0:
                exists = (await db.execute(select_product_id(req.product_id))).first()
                if exists:
                    raise HTTPException(status_code=409, detail=f"Product {req.product_id} sold out before settlement.")
                # Settling a SKU with no stock row would capture money for inventory nobody can decrement.
                raise HTTPException(status_code=409, detail=f"Product {req.product_id} is not in the catalog.")
            await db.execute(update(ProductRecord).where(ProductRecord.id == req.product_id, ProductRecord.stock_quantity <= 0).values(in_stock=False))
            await db.commit()
        stock_taken = True
        return {"stock_decremented": True}

    async def comp_stock(**kwargs):
        from database.models import AsyncSessionLocal, ProductRecord
        from sqlalchemy import update
        if AsyncSessionLocal is None or not req.product_id or not stock_taken:
            return
        async with AsyncSessionLocal() as db:
            await db.execute(update(ProductRecord).where(ProductRecord.id == req.product_id)
                             .values(stock_quantity=ProductRecord.stock_quantity + qty, in_stock=True))
            await db.commit()

    saga.add_step("stock_reservation", act_stock, comp_stock)

    # Step 2: Settle Audit Trail
    def act_audit(**kwargs):
        transaction_gating.record_completed_transaction(
            audit_id=req.audit_id,
            order_id=req.order_id,
            payment_id=req.payment_id,
            amount_inr=req.amount_inr,
            user_id=uid
        )
        return {"audit_settled": True}

    async def comp_audit(**kwargs):
        try:
            from database.models import AsyncSessionLocal, AuditRecord
            from sqlalchemy import select
            if AsyncSessionLocal is not None:
                async with AsyncSessionLocal() as db:
                    res = await db.execute(select(AuditRecord).filter_by(order_id=req.order_id))
                    rec = res.scalars().first()
                    if rec:
                        rec.gate_decision = "SAGA_ABORTED"
                        rec.decision = "SAGA_ABORTED"
                        await db.commit()
        except Exception:
            pass

    saga.add_step("audit_trail_settle", act_audit, comp_audit)

    # Step 3: Payment Capture
    capture_res = {"status": "captured"}
    async def act_payment(**kwargs):
        nonlocal capture_res
        if req.amount_inr <= 0:
            capture_res = {"status": "not_required", "reason": "fully covered by store credit"}
            return capture_res
        capture_res = await payment_provider.capture_payment_async(payment_id=req.payment_id, amount_inr=req.amount_inr)
        return capture_res

    async def comp_payment(**kwargs):
        if req.amount_inr > 0 and str(req.payment_id).startswith("pay_"):
            await payment_provider.issue_refund_async(
                payment_id=req.payment_id,
                amount_inr=req.amount_inr,
                notes={"reason": "saga_checkout_reversal", "order_id": req.order_id},
            )

    saga.add_step("payment_capture", act_payment, comp_payment)

    # Step 4: Store Credit Ledger Debit (if applied)
    async def act_credit(**kwargs):
        if credit_applied > 0:
            from database.models import AsyncSessionLocal, UserSettingRecord, StoreCreditLedgerRecord
            from sqlalchemy import select
            import uuid, datetime
            if AsyncSessionLocal is not None:
                async with AsyncSessionLocal() as db:
                    res = await db.execute(select(UserSettingRecord).filter_by(user_id=uid).with_for_update())
                    u = res.scalars().first()
                    # The signed credit amount, not the payable remainder: a fully covered order has a
                    # payable amount of 0 and must still draw the balance down.
                    if credit_applied > 0:
                        if u is None or float(u.store_credit_balance_inr or 0.0) + 1e-9 < credit_applied:
                            raise HTTPException(status_code=409, detail="Store credit balance changed; insufficient credit for this order.")
                        debit_val = credit_applied
                        u.store_credit_balance_inr = round(float(u.store_credit_balance_inr) - debit_val, 2)
                        ledger = StoreCreditLedgerRecord(
                            id=f"sc_deb_{uuid.uuid4().hex[:10]}",
                            user_id=uid,
                            amount_inr=debit_val,
                            transaction_type="DEBIT",
                            reference_id=req.order_id,
                            notes="Store credit applied to order checkout",
                            created_at=datetime.datetime.now(datetime.timezone.utc)
                        )
                        db.add(ledger)
                        await db.commit()
        return {"credit_processed": True}

    async def comp_credit(**kwargs):
        # Ledger-derived and idempotent: returns only debits for this order that were not already credited back.
        from database.models import AsyncSessionLocal, UserSettingRecord, StoreCreditLedgerRecord
        from sqlalchemy import select, func
        import uuid, datetime
        if AsyncSessionLocal is None or credit_applied <= 0:
            return
        async with AsyncSessionLocal() as db:
            async def _sum(kind):
                return float((await db.execute(select(func.coalesce(func.sum(StoreCreditLedgerRecord.amount_inr), 0.0)).where(
                    StoreCreditLedgerRecord.user_id == uid,
                    StoreCreditLedgerRecord.reference_id == req.order_id,
                    StoreCreditLedgerRecord.transaction_type == kind,
                ))).scalar() or 0.0)
            owed = round(await _sum("DEBIT") - await _sum("CREDIT"), 2)
            if owed <= 0:
                return
            u = (await db.execute(select(UserSettingRecord).filter_by(user_id=uid).with_for_update())).scalars().first()
            if u is None:
                raise RuntimeError("store credit account missing during compensation")
            u.store_credit_balance_inr = float(u.store_credit_balance_inr or 0.0) + owed
            db.add(StoreCreditLedgerRecord(
                id=f"sc_rev_{uuid.uuid4().hex[:10]}", user_id=uid, amount_inr=owed, transaction_type="CREDIT",
                reference_id=req.order_id, notes="Store credit rollback compensation",
                created_at=datetime.datetime.now(datetime.timezone.utc),
            ))
            await db.commit()

    if credit_applied > 0:
        saga.add_step("store_credit_settle", act_credit, comp_credit)

    # Step 5: Commit Order to SQL Database
    async def act_order(**kwargs):
        from database.models import AsyncSessionLocal, OrderRecord
        from sqlalchemy import select
        import datetime
        if AsyncSessionLocal is not None:
            async with AsyncSessionLocal() as db:
                res = await db.execute(select(OrderRecord).filter_by(order_id=req.order_id))
                existing = res.scalars().first()
                if not existing:
                    prod = chroma_catalog_store.get_product_by_id(req.product_id) if req.product_id else None
                    unit_price = float(prod.get("price_inr", req.amount_inr)) if prod else req.amount_inr
                    qty = getattr(req, "quantity", 1) or 1
                    list_price = round(unit_price * qty, 2)
                    disc_src = "NONE"
                    if req.amount_inr < list_price:
                        if getattr(req, "apply_store_credit", False) and getattr(req, "negotiation_lease_id", None):
                            disc_src = "COMBINED"
                        elif getattr(req, "apply_store_credit", False):
                            disc_src = "STORE_CREDIT"
                        else:
                            disc_src = "NEGOTIATION_LEASE"
                    new_order = OrderRecord(
                        order_id=req.order_id,
                        user_id=uid,
                        customer_email=caller.email or "",
                        product_id=req.product_id or "checkout_item",
                        amount_inr=req.amount_inr,
                        total_amount_inr=req.amount_inr,
                        list_price_inr=list_price,
                        discount_source=disc_src,
                        quantity=qty,
                        order_date=datetime.datetime.now(datetime.timezone.utc),
                        delivery_status="PROCESSING",
                        razorpay_payment_id=req.payment_id if str(req.payment_id or "").startswith("pay_") else None,
                        razorpay_order_id=req.razorpay_order_id,
                    )
                    db.add(new_order)
                    await db.commit()
        return {"order_persisted": True}

    async def comp_order(**kwargs):
        try:
            from database.models import AsyncSessionLocal, OrderRecord
            from sqlalchemy import select
            if AsyncSessionLocal is not None:
                async with AsyncSessionLocal() as db:
                    res = await db.execute(select(OrderRecord).filter_by(order_id=req.order_id))
                    ord_rec = res.scalars().first()
                    if ord_rec:
                        ord_rec.delivery_status = "ROLLED_BACK"
                        await db.commit()
        except Exception:
            pass

    saga.add_step("order_persistence", act_order, comp_order)

    # Execute Saga pipeline with automatic compensation on failure
    saga_result = await saga.execute()
    if saga_result.get("status") in ("rolled_back", "compensation_failed"):
        raise HTTPException(
            status_code=500,
            detail=f"Checkout saga settlement failed at step {saga_result.get('failed_step')}: {saga_result.get('error')}"
        )

    # Delete negotiation lease if one exists
    from core.redis_client import get_async_redis_client
    aredis = await get_async_redis_client()
    if aredis and req.product_id:
        try:
            await aredis.delete(f"neg_lease:{uid}:{req.product_id}")
            if caller.sub and caller.sub != uid:
                await aredis.delete(f"neg_lease:{caller.sub}:{req.product_id}")
        except Exception:
            pass

    # Calculate Statutory GST Tax Invoice Breakdown
    prod = chroma_catalog_store.get_product_by_id(req.product_id) if req.product_id else None
    cat = prod.get("category", "Tech Accessories") if prod else "Tech Accessories"
    invoice_breakdown = tax_engine.calculate_invoice_breakdown(
        total_amount_inr=req.amount_inr,
        tax_inclusive=True,
        category=cat,
        order_id=req.order_id,
        buyer_state="KA",
        seller_state="KA"
    )

    return {
        "status": "payment_verified_and_settled",
        "order_id": req.order_id,
        "payment_id": req.payment_id,
        "capture": capture_res,
        "invoice_breakdown": invoice_breakdown,
        "saga_id": saga.saga_id
    }


@router.post("/refund", summary="Gated Autonomous Instant Refund")
async def process_refund(
    req: RefundRequest,
    _rate: None = Depends(check_rate_limit),
    caller: AuthenticatedIdentity = Depends(require_merchant_admin),
    x_idempotency_key: Optional[str] = Header(None),
):
    """Merchant-authorised refund. Shoppers get refunds only through the claim-resolution flow, where the
    adjudication and statutory firewall decide the amount. Capped by the order's remaining refundable balance;
    an Idempotency-Key replays the stored result instead of refunding again."""
    uid = caller.user_id or caller.sub
    if x_idempotency_key:
        payload_hash = hashlib.sha256(f"{uid}:{req.order_id}:{req.amount_inr:.2f}:{req.reason}".encode("utf-8")).hexdigest()
        idem = await idempotency_engine.check_and_set_async(x_idempotency_key, payload_hash)
        if idem.get("status") == "cached":
            return idem.get("response")
        if idem.get("status") == "in_progress":
            raise HTTPException(status_code=409, detail="Refund already in progress")
        if idem.get("status") == "mismatch":
            raise HTTPException(status_code=422, detail="Idempotency key reused with mismatched payload")
    try:
        result = await refund_service.process_owned_refund(
            order_id=req.order_id,
            amount_inr=req.amount_inr,
            reason=req.reason,
            caller_user_id=uid,
            is_admin=True,
            adjudication_audit_id=req.adjudication_audit_id,
        )
    except Exception:
        if x_idempotency_key:
            await idempotency_engine.release_async(x_idempotency_key)
        raise
    if x_idempotency_key:
        await idempotency_engine.commit_async(x_idempotency_key, result)
    return result
