"""Commerce API: negotiation."""
import asyncio
import time
from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Response, status
from core.config import settings
from core.telemetry import log_debug_telemetry
from core.ttl_cache import TTLCache
from services.negotiation_guardrails import tranche_offer
from core.security import (
    get_verified_caller,
    require_signing_secret,
    AuthenticatedIdentity,
)
from retrieval.chroma_store import chroma_catalog_store

from .schemas import NegotiateRequest

router = APIRouter()


_PRODUCT_CACHE: Dict[str, dict] = {}


MAX_NEGOTIATION_ATTEMPTS_PER_HOUR = 12  # per user per item; blocks floor-extraction by repeated offers


_FLOOR_REVEALING_KEYS = frozenset({
    "reservation_price", "reservation_price_inr", "statutory_floor", "statutory_floor_inr", "target_floor",
    "target_floor_inr", "unit_cogs_inr", "cogs_ratio", "recommended_price", "max_discount_pct", "hold_reason",
    "deal_overrides", "deal_failure", "wording_retry_after_s",
})


def _public_swarm_trace(caller: AuthenticatedIdentity, margin_res: Dict[str, Any], critic_res: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """Floor/cost figures are confidential: only merchant admins receive the full swarm trace."""
    if getattr(caller, "role", "") == "merchant_admin":
        return {"margin_optimizer": margin_res, "adaptive_critic": critic_res, "negotiator": result}
    return {"negotiator": {"source": result.get("deal_source")}}


def _public_negotiation_result(result: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in result.items() if k not in _FLOOR_REVEALING_KEYS}


MAX_NEGOTIATION_ROUND = 5


async def _enforce_negotiation_attempt_cap(caller: AuthenticatedIdentity, product_id: str) -> int:
    """Distributed per-user/per-item attempt cap (atomic INCR+EXPIRE). Redis outage => 503 outside tests.
    Returns this request's attempt number in the current window (1 in the test environment)."""
    if settings.environment == "test":
        return 1  # tests must not share an hourly counter through a live Redis
    from core.redis_client import get_async_redis_client
    uid = caller.user_id or caller.sub or "anonymous"
    key = f"neg_attempts:{uid}:{product_id}"
    try:
        aredis = await get_async_redis_client()
        if aredis is None:
            raise ConnectionError("redis unavailable")
        pipe = aredis.pipeline()
        pipe.incr(key)
        pipe.expire(key, 3600)
        attempts = int((await pipe.execute())[0])
    except Exception as exc:
        log_debug_telemetry("negotiation_attempt_cap_unavailable", {"error": type(exc).__name__})
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Negotiation is temporarily unavailable. Please try again shortly.",
        )
    if attempts > MAX_NEGOTIATION_ATTEMPTS_PER_HOUR:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Negotiation limit reached for this item. Please review your offers or check out.",
        )
    return attempts


_ALT_SKU_CACHE = TTLCache(ttl_s=120.0)
_PROFILE_CACHE = TTLCache(ttl_s=60.0)


async def _fetch_alternative_skus(product: Dict[str, Any], product_id: str, target_price: float) -> List[Dict[str, Any]]:
    """Real in-stock same-category alternatives nearest the buyer's target price (PostgreSQL)."""
    # Bucket the target so nearby offers share a result.
    cache_key = (product.get("category", "Electronics"), product_id, int(target_price // 250))
    cached = _ALT_SKU_CACHE.get(cache_key)
    if cached is not None:
        return cached
    alts = await _query_alternative_skus(product, product_id, target_price)
    if alts:
        _ALT_SKU_CACHE.put(cache_key, alts)
    return alts


async def _query_alternative_skus(product: Dict[str, Any], product_id: str, target_price: float) -> List[Dict[str, Any]]:
    try:
        from database.models import AsyncSessionLocal
        from sqlalchemy import text
        if AsyncSessionLocal is None:
            return []
        async with AsyncSessionLocal() as db_alt:
            sql_alt = text("""
                SELECT id, sku, title, category, price_inr, metadata
                FROM public.products
                WHERE in_stock = true
                  AND category = :cat
                  AND id != :curr_id
                  AND price_inr BETWEEN :lo AND :hi
                ORDER BY ABS(price_inr - :target_price) ASC
                LIMIT 2
            """)
            alt_res = await db_alt.execute(sql_alt, {
                "cat": product.get("category", "Electronics"),
                "target_price": target_price,
                "lo": target_price * 0.5,
                "hi": target_price * 2.0,
                "curr_id": product_id,
            })
            return [dict(r) for r in alt_res.mappings().all()]
    except Exception as alt_err:
        log_debug_telemetry("alternative_skus_query_note", {"error": type(alt_err).__name__})
        return []


async def _shopper_api_key(caller: AuthenticatedIdentity) -> Optional[str]:
    from api.v1.endpoints.resolution import aget_user_openrouter_api_key
    try:
        return await aget_user_openrouter_api_key(caller)
    except Exception:
        return None


class _StageTimer:
    """Per-stage wall time, exposed as a Server-Timing header so slow stages are visible without log access."""

    def __init__(self) -> None:
        self._last = time.perf_counter()
        self.stages: List[Tuple[str, float]] = []

    def mark(self, name: str) -> None:
        now = time.perf_counter()
        self.stages.append((name, (now - self._last) * 1000.0))
        self._last = now

    def header(self) -> str:
        return ", ".join(f"{n};dur={d:.0f}" for n, d in self.stages)


@router.post("/negotiate", summary="Negotiate Price via 3-Agent Autonomous Swarm")
async def negotiate_price(
    req: NegotiateRequest,
    response: Response,
    caller: AuthenticatedIdentity = Depends(get_verified_caller)
):
    from agents.swarm import DYNAMIC_AGENT_REGISTRY, MarginOptimizerAgent, AdaptiveCriticAgent, NegotiatorAgent
    from core.memory import memory_coordinator
    import time
    import json
    import hmac
    import hashlib
    import uuid
    import math

    timer = _StageTimer()
    response.headers["Timing-Allow-Origin"] = "*"
    uid = caller.user_id if caller and caller.user_id else "usr_shopper"

    product = _PRODUCT_CACHE.get(req.product_id)
    if not product:
        try:
            from database.models import AsyncSessionLocal
            from sqlalchemy import text
            if AsyncSessionLocal is not None:
                async with AsyncSessionLocal() as db:
                    sql = text("SELECT id, sku, title, category, price_inr, in_stock, stock_quantity, metadata FROM public.products WHERE id = :pid OR sku = :pid LIMIT 1")
                    res = await db.execute(sql, {"pid": req.product_id})
                    row = res.mappings().first()
                    if row:
                        product = dict(row)
                        _PRODUCT_CACHE[req.product_id] = product
        except Exception:
            pass
    if not product:
        product = chroma_catalog_store.get_product_by_id(req.product_id)
        if product:
            _PRODUCT_CACHE[req.product_id] = product
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    timer.mark("product")

    orig_price = float(product.get("price_inr") or product.get("price") or 0.0)
    if orig_price < 1000.0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Autonomous price negotiation is strictly reserved for items valued at ₹1,000 or above."
        )

    # Validate quantity
    stock_qty = int(product.get("stock_quantity") or 50)
    qty = int(req.quantity or 1)
    if qty < 1 or qty > max(50, stock_qty):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Negotiation quantity must be between 1 and {max(50, stock_qty)}."
        )

    # Validate bounded numeric offer
    if req.unit_offer is not None:
        try:
            numeric_offer = float(req.unit_offer)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unit offer must be a valid numeric amount."
            )

        if numeric_offer <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A positive numeric offer is required for autonomous price negotiation."
            )

        min_allowed = math.ceil(orig_price * 0.5)
        if numeric_offer < min_allowed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Offer of ₹{numeric_offer:,.2f} is below the 50% minimum allowable floor of ₹{min_allowed:,.2f}."
            )

        if numeric_offer >= orig_price:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Offer of ₹{numeric_offer:,.2f} must be lower than the current retail list price of ₹{orig_price:,.2f}."
            )

        offer_payload = f"₹{numeric_offer:,.2f}"
    elif req.offer:
        offer_payload = str(req.offer).strip()
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A positive numeric offer or natural-language offer string is required for autonomous price negotiation."
        ) 

    # The concession curve is keyed on round, so the round must come from the server-side attempt counter:
    # a client-supplied round would let the first request jump straight to the reservation floor.
    attempt_no = await _enforce_negotiation_attempt_cap(caller, req.product_id)
    round_num = max(1, min(int(attempt_no), MAX_NEGOTIATION_ROUND))

    try:
        user_id = caller.user_id or caller.sub
        session_id = req.session_id or f"sess_{hashlib.sha256(str(user_id).encode('utf-8')).hexdigest()[:24]}"
        alt_target = float(req.unit_offer) if req.unit_offer is not None else None
        if alt_target is None and req.offer:
            from agents.swarm import parse_negotiation_offer as _parse_offer
            alt_target = _parse_offer(str(req.offer), orig_price)[0]
        timer.mark("validate")

        # Profile, alternatives and the margin floor read independent stores; run them together.
        margin_agent = DYNAMIC_AGENT_REGISTRY.get("margin_optimizer") or MarginOptimizerAgent()
        async def _timed(label: str, coro):
            t = time.perf_counter()
            try:
                return await coro
            finally:
                timer.stages.append((label, (time.perf_counter() - t) * 1000.0))

        shopper_profile, alt_skus, margin_res = await asyncio.gather(
            _timed("p_profile", _PROFILE_CACHE.get_or_load(
                (uid, req.session_id),
                lambda: memory_coordinator.hydrate_shopper_profile(user_id=uid, session_id=req.session_id),
            )),
            _timed("p_alts", _fetch_alternative_skus(product, req.product_id, alt_target or orig_price)),
            _timed("p_margin", margin_agent.handle_reserve_floor({
                "product_id": req.product_id,
                "price": orig_price,
                "user_id": user_id,
                "category": product.get("category", "Tech Accessories"),
                "in_stock": product.get("in_stock", True),
                "stock_quantity": product.get("stock_quantity", 15)
            })),
        )
        timer.mark("profile_alts_margin")

        calculated_tier = margin_res.get("loyalty_tier") or caller.tier or "STANDARD"

        # Step 2: AdaptiveCriticAgent
        critic_agent = DYNAMIC_AGENT_REGISTRY.get("adaptive_critic") or AdaptiveCriticAgent()
        critic_res = await critic_agent.handle_critique_concession({
            **margin_res,
            "product_id": req.product_id,
            "orig_price": orig_price,
            "user_offer": offer_payload,
            "user_id": user_id,
            "loyalty_tier": calculated_tier
        })

        # Step 3: NegotiatorAgent
        negotiator_agent = DYNAMIC_AGENT_REGISTRY.get("negotiator") or NegotiatorAgent()
        params = {
            "product_id": req.product_id,
            "product_title": product.get("title") or product.get("name"),
            "price": orig_price,
            "user_offer": offer_payload,
            "user_id": user_id,
            "session_id": session_id,
            "loyalty_tier": calculated_tier,
            "category": product.get("category", "Tech Accessories"),
            "margin_eval": margin_res,
            "critic_eval": critic_res,
            "quantity": qty,
            "round": round_num,
            "buyer_message": req.buyer_message or "",
            "shopper_profile": shopper_profile,
            # A shopper's own saved key spends their own free quota instead of the shared one.
            "custom_api_key": await _shopper_api_key(caller),
            "alternatives": [
                {"id": str(a["id"]), "title": str(a["title"]), "price_inr": float(a["price_inr"])}
                for a in alt_skus
            ],
        }
        timer.mark("critic")
        result = await negotiator_agent.handle_propose_price(params)
        timer.mark("negotiator")
        for _name, _ms in (result.pop("_timings_ms", None) or {}).items():
            timer.stages.append((f"nego_{_name}", float(_ms)))
        if result.get("error") == "session_not_owned":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This negotiation session belongs to another account.")

        quantity = int(result.get("quantity") or qty)
        hold_reason = result.get("hold_reason")

        is_perishable = bool(margin_res.get("is_perishable"))
        is_scarce = bool(margin_res.get("is_scarce")) or (stock_qty <= 3)
        buyer_ctx_lower = (req.buyer_message or "").lower()
        is_b2b_bulk = (quantity >= 10) or any(k in buyer_ctx_lower for k in ["b2b", "reseller", "wholesale", "bulk order", "procurement", "gst invoice", "itc"])
        is_startup = any(k in buyer_ctx_lower for k in ["startup", "team", "founder", "office", "provision", "workstation", "runway", "seed"])

        user_num_offer = None
        if req.unit_offer is not None:
            user_num_offer = float(req.unit_offer)
        elif req.offer:
            from agents.swarm import parse_negotiation_offer
            parsed_offer_val, _ = parse_negotiation_offer(str(req.offer), orig_price)
            if parsed_offer_val:
                user_num_offer = parsed_offer_val

        from agents.swarm import clean_customer_reasoning
        if is_perishable or is_scarce:
            accepted = False
            proposed_price = orig_price
            decision_str = "COUNTER_OFFER"
            if is_perishable:
                reasoning = "Fresh food can't be discounted on a one-off purchase. You can save 10% by subscribing to weekly delivery below."
            else:
                reasoning = f"Only {stock_qty} unit(s) are left, so we can't discount this item. You can reserve it by paying in 3 parts."
        elif hold_reason:
            accepted = False
            proposed_price = orig_price
            decision_str = "COUNTER_OFFER"
            reasoning = clean_customer_reasoning(str(result.get("summary") or "This item is priced firmly right now."))
        else:
            proposed_price = round(float(result["proposed_price"]), 2)
            accepted = bool(result.get("accepted", False))
            decision_str = "ACCEPTED" if accepted else "COUNTER_OFFER"
            reasoning = clean_customer_reasoning(str(result.get("summary") or "Counter-offer prepared for you."))

        total_bundle_price = round(proposed_price * quantity, 2)
        total_savings = round((orig_price - proposed_price) * quantity, 2)
        savings_pct = round((orig_price - proposed_price) / orig_price * 100.0, 1) if orig_price > 0 else 0.0

        # Customer-safe ledger: never carries the reservation floor, unit cost or margin figures.
        margin_ledger = {
            "mrp_inr": orig_price,
            "round": round_num,
            "negotiated_unit_price_inr": proposed_price,
            "effective_discount_pct": savings_pct,
            "breakdown_lines": [
                f"Listed price: ₹{orig_price:,.2f}",
                (f"Offer round {round_num} of 5: ₹{proposed_price:,.2f} per unit ({savings_pct:.1f}% off)"
                 if proposed_price < orig_price else "This item is sold at its listed price"),
                f"Quantity: {quantity} · Membership level: {calculated_tier.title()}",
            ],
        }

        # Alternatives were retrieved before negotiation (same-category, in-stock, near the buyer's target).
        target_offer = user_num_offer or proposed_price
        empathetic_assessment = reasoning  # already LLM-crafted and context-aware; no second LLM pass

        offers = result.get("offers") or []
        step_offer = next((o for o in offers if o.get("kind") == "VOLUME_STEP_UP"), None)
        tranche_src = next((o for o in offers if o.get("kind") == "TRANCHE_SPLIT"), None) or tranche_offer(proposed_price, quantity)
        alt_offer = next((o for o in offers if o.get("kind") == "ALTERNATIVE_SKU"), None)

        # Only an item that actually fits the shopper's budget is offered as "within your budget".
        alt_pick = None
        if alt_skus:
            alt_pick = next((a for a in alt_skus if alt_offer and str(a["id"]) == str(alt_offer.get("product_id"))), None)
            if alt_pick is None:
                in_budget = [a for a in alt_skus if 0 < float(a.get("price_inr") or 0.0) <= target_offer]
                alt_pick = max(in_budget, key=lambda a: float(a["price_inr"])) if in_budget else None

        alt_sku_card = None
        if alt_pick:
            alt_meta = alt_pick.get("metadata") or {}
            if isinstance(alt_meta, str):
                try:
                    alt_meta = json.loads(alt_meta)
                except Exception:
                    alt_meta = {}
            alt_sku_card = {
                "type": "IN_BUDGET_ALTERNATIVE",
                "title": f"Within your budget: {alt_pick['title'][:32]}...",
                "badge": f"₹{float(alt_pick['price_inr']):,.2f} within your offer",
                "product_id": str(alt_pick["id"]),
                "product_title": str(alt_pick["title"]),
                "price_inr": float(alt_pick["price_inr"]),
                "category": str(alt_pick["category"]),
                "image_url": alt_meta.get("image_url") or "",
                "description": f"A similar item, {alt_pick['title']}, costs ₹{float(alt_pick['price_inr']):,.2f}, within your ₹{target_offer:,.2f} budget."
            }

        def _tranche_card(title: str, description: str):
            if not tranche_src:
                return None
            sched = tranche_src["tranche_schedule"]
            first = sched[0]["amount_inr"]
            return {
                "type": "TRANCHE_SPLIT",
                "title": title,
                "badge": f"Pay ₹{first:,.2f} Today",
                "pay_today_inr": first,
                "tranche_1_inr": first,
                "tranche_schedule": sched,
                "description": description.format(first=first),
            }

        def _step_card(title: str):
            if not step_offer:
                return None
            return {
                "type": "VOLUME_STEP_UP",
                "title": title.format(qty=step_offer["quantity"]),
                "badge": f"-{step_offer.get('discount_pct', 0.0):.1f}% Per Unit",
                "quantity": step_offer["quantity"],
                "unit_price_inr": step_offer["unit_price_inr"],
                "total_price_inr": step_offer["total_inr"],
                "total_savings_inr": step_offer["total_savings_inr"],
                "description": f"Step up to {step_offer['quantity']} units to unlock a deeper volume price of ₹{step_offer['unit_price_inr']:,.2f} per unit.",
            }

        # Archetype Specific Cards Construction
        gst_rate = float(margin_res.get("gst_rate") or 0.18)
        hsn_code = str(margin_res.get("hsn_code") or "8471")
        itc_amount_inr = round((total_bundle_price * gst_rate) / (1.0 + gst_rate), 2)
        net_itc_cost_inr = round(total_bundle_price - itc_amount_inr, 2)

        if is_perishable:
            sub_price = round(orig_price * 0.90, 2)
            alternative_solutions = [
                {
                    "type": "SUBSCRIPTION_MANDATE",
                    "title": "Weekly subscription, 10% off",
                    "badge": "Save 10%",
                    "unit_price_inr": sub_price,
                    "frequency": "WEEKLY",
                    "description": f"Fresh food can't be discounted on a one-off purchase. Subscribe to weekly delivery at ₹{sub_price:,.2f}/unit to save 10%."
                },
                alt_sku_card,
                _tranche_card("Monthly Pantry Split (0% Interest)", "Split pantry bulk supplies into 3 equal monthly installments with zero interest."),
            ]
        elif is_b2b_bulk:
            alternative_solutions = [
                {
                    "type": "B2B_BULK_MANDATE",
                    "title": f"Business bulk order ({quantity} units)",
                    "badge": f"₹{itc_amount_inr:,.2f} GST credit for businesses",
                    "quantity": quantity,
                    "unit_price_inr": proposed_price,
                    "total_price_inr": total_bundle_price,
                    "gst_itc_savings_inr": itc_amount_inr,
                    "net_effective_cost_inr": net_itc_cost_inr,
                    "hsn_code": hsn_code,
                    "description": f"Bulk price of ₹{proposed_price:,.2f}/unit with a GST invoice, so a registered business can claim back ₹{itc_amount_inr:,.2f}."
                },
                _step_card("Buy more, pay less ({qty} units)"),
                _tranche_card("Pay in 3 parts (no interest)", "Pay only 1/3 (₹{first:,.2f}) today. The rest is due on Day 15 and Day 30."),
            ]
        elif is_startup:
            alternative_solutions = [
                _tranche_card("Startup Provisioning 3-Tranche Escrow (0% Interest)", "Alleviate startup runway constraints by paying only 1/3 (₹{first:,.2f}) today. Day 15 and Day 30 tranches deduct automatically with zero interest."),
                _step_card("Team Bulk Step-Up ({qty} Units)"),
                alt_sku_card,
            ]
        else:
            alternative_solutions = [
                _step_card("Buy more, pay less ({qty} units)"),
                _tranche_card("Pay in 3 parts (no interest)", "Pay only 1/3 (₹{first:,.2f}) today. The rest is due on Day 15 and Day 30."),
                alt_sku_card,
            ]
        alternative_solutions = [card for card in alternative_solutions if card]

        # Cryptographically signed 15-minute lease token (HMAC-SHA256)
        lease_id = f"lease_{uuid.uuid4().hex[:12]}"
        expires_at = time.time() + 900.0  # 15 minutes TTL
        secret = require_signing_secret()
        deal_token = hmac.new(
            secret,
            f"{req.product_id}:{proposed_price:.2f}:{user_id}:DEAL".encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        signature = hmac.new(
            secret,
            f"{lease_id}:{user_id}:{req.product_id}:{proposed_price:.2f}".encode("utf-8"),
            hashlib.sha256
        ).hexdigest()

        # Cache signed lease in Redis with 900s TTL
        lease_payload = {
            "lease_id": lease_id,
            "negotiation_lease_id": lease_id,
            "product_id": req.product_id,
            "proposed_price": proposed_price,
            "agreed_price_inr": proposed_price,
            "unit_counter_offer_inr": proposed_price,
            "quantity": quantity,
            "total_bundle_price_inr": total_bundle_price,
            "total_savings_inr": total_savings,
            "original_price_inr": orig_price,
            "discount_inr": round(orig_price - proposed_price, 2),
            "accepted": accepted,
            "user_id": user_id,
            "buyer_id": user_id,
            "seller_id": "merchant_platform",
            "session_id": session_id,
            "deal_token": deal_token,
            "signature": signature,
            "reasoning": reasoning,
            "expires_at": expires_at,
            "margin_ledger": margin_ledger,
            "decision": decision_str,
            "counter_price_inr": proposed_price,
            "empathetic_assessment": empathetic_assessment,
            "alternative_solutions": alternative_solutions,
            "timestamp": time.time()
        }
        deal_str = json.dumps(lease_payload)
        timer.mark("build_cards")

        from core.redis_client import get_async_redis_client
        aredis = await get_async_redis_client()
        if aredis:
            try:
                pipe = aredis.pipeline()
                pipe.setex(f"neg_lease:{user_id}:{req.product_id}", 900, deal_str)
                pipe.setex(f"neg_lease:{lease_id}", 900, deal_str)
                pipe.setex(f"nego:{user_id}:{req.product_id}", 3600, deal_str)
                asyncio.create_task(pipe.execute())
            except Exception:
                pass

        # Pillar 8: DPO Preference Feedback Flywheel (Background Async Task)
        try:
            from services.dpo_flywheel import dpo_flywheel
            asyncio.create_task(dpo_flywheel.arecord_preference_pair(
                task_type="negotiation",
                prompt=f"Customer offer {req.offer} for product {req.product_id} (original ₹{orig_price:,.2f}, loyalty {calculated_tier})",
                chosen_response=f"Agreed unit price ₹{proposed_price:,.2f} x {quantity} units = ₹{total_bundle_price:,.2f} (accepted={accepted}). Reasoning: {reasoning}",
                rejected_response=f"Flat rejection with zero discount or failure to consider customer LTV tier.",
                user_feedback="accepted_by_swarm" if accepted else "countered_by_swarm"
            ))
        except Exception as dpo_err:
            log_debug_telemetry("dpo_record_skipped", {"error": str(dpo_err)})

        # Pillar 6: L2 Episodic Memory Recording & Cognitive Profile Consolidation
        try:
            from core.memory import memory_coordinator
            asyncio.create_task(memory_coordinator.persist_episodic_interaction(
                user_id=user_id,
                session_id=session_id,
                interaction_type="price_negotiation",
                content=f"Negotiation on product {req.product_id} ({product.get('title')}): customer offered {req.offer}, decided {decision_str} at ₹{proposed_price:,.2f} (qty={quantity})",
                metadata={
                    "lease_id": lease_id,
                    "accepted": accepted,
                    "proposed_price": proposed_price,
                    "quantity": quantity,
                    "total_bundle_price": total_bundle_price,
                    "loyalty_tier": calculated_tier,
                    "archetype": "PERISHABLE_MANDATE" if is_perishable else ("B2B_BULK" if is_b2b_bulk else ("STARTUP_TRANCHE" if is_startup else "STANDARD"))
                }
            ))
        except Exception as ep_err:
            log_debug_telemetry("episodic_record_skipped", {"error": str(ep_err)})

        timer.mark("persist")
        response.headers["Server-Timing"] = timer.header()
        return {
            "status": "success",
            "negotiation_lease_id": lease_id,
            "lease_id": lease_id,
            "agreed_price_inr": proposed_price,
            "proposed_price": proposed_price,
            "counter_price": proposed_price,
            "unit_counter_offer_inr": proposed_price,
            "counter_offer_inr": proposed_price,
            "quantity": quantity,
            "total_bundle_price_inr": total_bundle_price,
            "total_savings_inr": total_savings,
            "accepted": accepted,
            "decision": decision_str,
            "counter_price_inr": proposed_price,
            "empathetic_assessment": empathetic_assessment,
            "alternative_solutions": alternative_solutions,
            "margin_ledger": margin_ledger,
            "reasoning": reasoning,
            "reply": reasoning,
            "message": reasoning,
            "summary": reasoning,
            "deal_token": deal_token,
            "signature": signature,
            "expires_at": expires_at,
            # Who wrote the reply. The price never depends on it: "standard" means the model was busy or slow.
            "reply_by": "ai" if result.get("deal_source") == "LLM" else "standard",
            "ai_model_busy_for_s": (
                max(1, round(float(result["wording_retry_after_s"])))
                if result.get("wording_retry_after_s") is not None else None
            ),
            "price_held": proposed_price >= orig_price - 0.005,
            "swarm_trace": _public_swarm_trace(caller, margin_res, critic_res, result),
            "result": _public_negotiation_result(result)
        }
    except HTTPException:
        raise
    except Exception as e:
        log_debug_telemetry("negotiate_endpoint_error", {"error": type(e).__name__})
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Negotiation is temporarily unavailable. Please try again shortly.",
        )
