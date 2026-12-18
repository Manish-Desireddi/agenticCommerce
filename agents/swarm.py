import logging
from typing import Any, Dict, List, Optional, Tuple
import asyncio
import json
from collections import OrderedDict
import re
import traceback
import uuid
import time
from core.llm_provider import llm_provider, DecodingProfile
from core.prompt_registry import prompt_registry
from core.a2a import aget_negotiation_state, asave_negotiation_state, JsonRpcRequest
from core.redis_bus import redis_bus
from core.telemetry import log_debug_telemetry, logger as _log
from core.ttl_cache import TTLCache
from services.fraud_detector import fraud_scorer

logger = logging.getLogger(__name__)

class BaseAgent:
    def __init__(self, name: str):
        self.name = name

    async def process_rpc(self, req: JsonRpcRequest) -> Dict[str, Any]:
        logger.info(f"{self.name} processing {req.method}")
        import inspect
        handler = getattr(self, f"handle_{req.method}", self.default_handler)
        res = handler(req.params)
        if inspect.isawaitable(res):
            return await res
        return res
        
    def default_handler(self, params: Dict[str, Any]) -> Dict[str, Any]:
        return {"error": "Method not found"}

class GatingAgent(BaseAgent):
    def __init__(self):
        super().__init__("Gating")
        
    def handle_verify_auth(self, params: Dict[str, Any]):
        from services.transaction_gating import transaction_gating
        user_id = params.get("user_id") or "guest"
        amount = float(params.get("amount", 0.0))
        product_id = params.get("product_id", "")
        intent = params.get("intent", "purchase")

        eval_result = transaction_gating.evaluate_checkout_intent(
            amount_inr=amount,
            product_id=product_id,
            user_intent=intent,
            user_id=user_id
        )

        return {
            "status": "authenticated" if user_id != "guest" else "guest",
            "approved": eval_result.get("approved", False),
            "hitl_required": not eval_result.get("approved", False),
            "audit_id": eval_result.get("audit_id"),
            "reason": eval_result.get("reason")
        }

class ContextAgent(BaseAgent):
    def __init__(self):
        super().__init__("Context")
        
    def handle_enrich(self, params: Dict[str, Any]):
        from retrieval.chroma_store import chroma_catalog_store
        query = params.get("query", "")
        if query:
            results = chroma_catalog_store.query_inventory(query)
            return {"context": "Hydrated from chroma", "results": results}
        return {"context": "Hydrated"}

class CriticAgent(BaseAgent):
    def __init__(self):
        super().__init__("Critic")
        
    def handle_evaluate_proposal(self, params: Dict[str, Any]):
        price = float(params.get("price", 0.0))
        base_price = float(params.get("base_price", price))
        if base_price == 0:
            score = 0
        else:
            score = max(0, 100 - abs(price - base_price) / base_price * 100)
        approved = score > 80
        return {"approved": approved, "score": score}

_LOYALTY_CACHE_MAX = 256
_LOYALTY_TTL_S = 300.0
_LOYALTY_CACHE: "OrderedDict[str, Tuple[float, Tuple[str, float, float, int]]]" = OrderedDict()
# Orders that never collected money must not inflate a buyer's tier (and therefore their discount).
_LOYALTY_EXCLUDED_STATUSES = ("ROLLED_BACK", "ABORTED_COMPENSATED", "PENDING_PAYMENT", "PENDING", "FAILED", "CANCELLED")


def _loyalty_tier(user_ltv: float, order_count: int) -> Tuple[str, float, float, int]:
    """PLATINUM >= 50k or 10 orders (+8%); GOLD >= 15k or 5 (+5%); SILVER >= 5k or 2 (+3%); else BRONZE (0%)."""
    if user_ltv >= 50000.0 or order_count >= 10:
        return "PLATINUM", 0.08, user_ltv, order_count
    if user_ltv >= 15000.0 or order_count >= 5:
        return "GOLD", 0.05, user_ltv, order_count
    if user_ltv >= 5000.0 or order_count >= 2:
        return "SILVER", 0.03, user_ltv, order_count
    return "BRONZE", 0.0, user_ltv, order_count


def _loyalty_cache_get(user_id: str) -> Optional[Tuple[str, float, float, int]]:
    entry = _LOYALTY_CACHE.get(user_id)
    if entry is None:
        return None
    if time.monotonic() - entry[0] > _LOYALTY_TTL_S:
        _LOYALTY_CACHE.pop(user_id, None)
        return None
    _LOYALTY_CACHE.move_to_end(user_id)
    return entry[1]


def _loyalty_cache_put(user_id: str, value: Tuple[str, float, float, int]) -> None:
    _LOYALTY_CACHE[user_id] = (time.monotonic(), value)
    _LOYALTY_CACHE.move_to_end(user_id)
    while len(_LOYALTY_CACHE) > _LOYALTY_CACHE_MAX:
        _LOYALTY_CACHE.popitem(last=False)


def invalidate_user_loyalty(user_id: str) -> None:
    _LOYALTY_CACHE.pop(user_id, None)


def _loyalty_stmt(user_id: str):
    from database.models import OrderRecord
    from sqlalchemy import select, func
    return select(func.count(OrderRecord.order_id), func.coalesce(func.sum(OrderRecord.amount_inr), 0.0)).where(
        OrderRecord.user_id == user_id,
        func.coalesce(OrderRecord.status, "PAID").notin_(_LOYALTY_EXCLUDED_STATUSES),
        func.coalesce(OrderRecord.delivery_status, "").notin_(("ROLLED_BACK", "ABORTED")),
    )


def compute_user_loyalty(user_id: str) -> Tuple[str, float, float, int]:
    """Synchronous loyalty lookup for sync-only callers (transaction gating, retention). Async code must use
    `acompute_user_loyalty`. Shares the bounded 300s cache. A lookup failure returns the no-concession BRONZE tier
    (the safe direction for pricing), is logged, and is never cached."""
    if not user_id:
        return _loyalty_tier(0.0, 0)
    cached = _loyalty_cache_get(user_id)
    if cached:
        return cached
    try:
        from database.models import SessionLocal
        if SessionLocal is None:
            return _loyalty_tier(0.0, 0)
        with SessionLocal() as db:
            count, total = db.execute(_loyalty_stmt(user_id)).one()
    except Exception as exc:
        log_debug_telemetry("loyalty_lookup_failed", {"error": type(exc).__name__, "user_id": user_id})
        return _loyalty_tier(0.0, 0)
    res = _loyalty_tier(float(total or 0.0), int(count or 0))
    _loyalty_cache_put(user_id, res)
    return res


async def acompute_user_loyalty(user_id: str) -> Tuple[str, float, float, int]:
    """Async loyalty lookup (settled orders only, SQL aggregate, bounded 300s cache; failures are not cached)."""
    if not user_id:
        return _loyalty_tier(0.0, 0)
    cached = _loyalty_cache_get(user_id)
    if cached:
        return cached
    try:
        from database.models import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            count, total = (await db.execute(_loyalty_stmt(user_id))).one()
    except Exception as exc:
        log_debug_telemetry("loyalty_lookup_failed", {"error": type(exc).__name__, "user_id": user_id})
        return _loyalty_tier(0.0, 0)
    res = _loyalty_tier(float(total or 0.0), int(count or 0))
    _loyalty_cache_put(user_id, res)
    return res


def clean_customer_reasoning(text: str) -> str:
    """Strips confidential margin floor references and internal policy ceilings from customer-facing text."""
    import re
    if not text:
        return ""
    cleaned = re.sub(r"\(floor\s*₹?[\d,]+(\.\d+)?\)", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"statutory\s*floor\s*₹?[\d,]+(\.\d+)?", "statutory policy guidelines", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"target\s*margin\s*floor\s*₹?[\d,]+(\.\d+)?", "minimum margin rules", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"target\s*floor\s*₹?[\d,]+(\.\d+)?", "minimum margin rules", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"margin\s*floor\s*₹?[\d,]+(\.\d+)?", "standard baseline pricing", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"floor\s*₹?[\d,]+(\.\d+)?", "standard baseline pricing", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_negotiation_offer(raw_text: str, list_price: float) -> tuple[float, int]:
    """
    Two-stage O(L) parser extracting explicit quantity Q and unit offer from natural language or numeric inputs.
    Handles inputs like:
      - "₹4000 per unit for 20 units" -> (4000.0, 20)
      - "For 20 units I can pay 80000" -> (4000.0, 20)
      - "4000" -> (4000.0, 1)
      - "Can you do ₹4,500?" -> (4500.0, 1)
      - "qty: 5, ₹3800 each" -> (3800.0, 5)
    """
    import re
    text = str(raw_text or "").strip()
    if not text:
        return (round(list_price * 0.95, 2), 1)

    qty = 1
    # Stage 1: Extract explicit quantity markers
    qty_match = re.search(r"\b(\d+)\s*(?:units?|pcs|pieces|items|packs|boxes|nos)\b", text, re.IGNORECASE)
    if qty_match:
        try:
            qty = max(1, min(500, int(qty_match.group(1))))
            text = text[:qty_match.start()] + " " + text[qty_match.end():]
        except Exception:
            pass
    else:
        qty_match_b = re.search(r"\b(?:qty|quantity)\s*[:=-]?\s*(\d+)\b", text, re.IGNORECASE)
        if qty_match_b:
            try:
                qty = max(1, min(500, int(qty_match_b.group(1))))
                text = text[:qty_match_b.start()] + " " + text[qty_match_b.end():]
            except Exception:
                pass

    # Stage 2: Extract monetary price offer
    price_matches = re.findall(r"(?:(?:₹|rs\.?|inr)\s*)?([\d,]+(?:\.\d+)?)\s*(?:rupees?|bucks?)?", text, re.IGNORECASE)
    numeric_offer = None
    for pm in price_matches:
        clean_num = pm.replace(",", "").strip()
        if clean_num:
            try:
                val = float(clean_num)
                if val > 0:
                    numeric_offer = val
                    break
            except Exception:
                continue

    if numeric_offer is None:
        numeric_offer = round(list_price * 0.95, 2)

    # If the user quoted total outlay for multiple units, divide by quantity
    if qty > 1 and numeric_offer > (list_price * 1.5):
        numeric_offer = round(numeric_offer / qty, 2)

    return (numeric_offer, qty)


_CATALOG_ROW_CACHE = TTLCache(ttl_s=30.0)


class MarginOptimizerAgent(BaseAgent):
    """
    Subagent 1 in the 3-Agent Negotiation Swarm.
    Computes strict statutory GST floors, payment gateway MDR (2.36%),
    stock depth, and buyer historical LTV to reserve the absolute floor price.
    """
    def __init__(self):
        super().__init__("MarginOptimizer")

    async def handle_reserve_floor(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Deterministic reservation floor from REAL per-SKU unit cost (public.product_costs).
        No cost row => floor unavailable and the list price is held (fail-closed). Perishables and
        scarce stock (<= 3 units) always hold list price. Nothing here is caller-suppliable cost."""
        from services.tax_engine import get_gst_rate, get_hsn_code
        from services.product_cost_repo import get_unit_cost
        from services.negotiation_guardrails import derive_reservation

        product_id = params.get("product_id", "")
        orig_price = float(params.get("price") or params.get("price_inr") or 0.0)
        user_id = params.get("user_id") or "default_user"
        category = params.get("category", "Tech Accessories")

        # 1. Catalog stock & details (live per-SKU metadata from PostgreSQL)
        cat = category
        in_stock = params.get("in_stock", True)
        stock_depth = int(params.get("stock_quantity") or 0)

        async def _load_catalog_row() -> Optional[Any]:
            from database.models import AsyncSessionLocal
            from sqlalchemy import text
            if AsyncSessionLocal is None or not product_id:
                return None

            async def _query() -> Optional[Any]:
                async with AsyncSessionLocal() as db:
                    res = await db.execute(
                        text("SELECT category, in_stock, stock_quantity, price_inr FROM public.products WHERE id = :pid"),
                        {"pid": product_id}
                    )
                    row = res.first()
                    return tuple(row) if row else None

            # 30s window keeps price/stock effectively live while sparing a cross-region read on repeat rounds.
            return await _CATALOG_ROW_CACHE.get_or_load(product_id, _query)

        async def _load_demand_signals() -> Tuple[int, str]:
            from core.redis_client import get_async_redis_client
            aredis = await get_async_redis_client()
            if not (aredis and product_id):
                return 0, "normal"
            try:
                pipe = aredis.pipeline()
                pipe.keys(f"lock:inv:{product_id}*")
                pipe.get(f"views:{product_id}")
                pipe_res = await pipe.execute()
                locks = len(pipe_res[0] or [])
                views = pipe_res[1]
                return locks, ("high" if (views and int(views) > 15) or locks > 0 else "normal")
            except Exception as exc:
                _log.warning("swarm telemetry/redis side-effect failed: %s", exc)
                return 0, "normal"

        # The four reads are independent; they previously ran back to back (one network round trip each).
        row_res, unit_cost, demand_res, loyalty_res = await asyncio.gather(
            _load_catalog_row(),
            get_unit_cost(product_id),
            _load_demand_signals(),
            acompute_user_loyalty(user_id),
            return_exceptions=True,
        )
        if isinstance(unit_cost, BaseException):
            raise unit_cost
        if isinstance(loyalty_res, BaseException):
            raise loyalty_res
        if isinstance(row_res, BaseException):
            log_debug_telemetry("swarm_sku_query_fallback", {"error": str(row_res)})
        elif row_res:
            cat = row_res[0] or category
            in_stock = bool(row_res[1])
            stock_depth = int(row_res[2] or 0)
            if row_res[3] and float(row_res[3]) > 0:
                orig_price = float(row_res[3])
        active_locks, velocity = ("0", "normal") if isinstance(demand_res, BaseException) else demand_res
        active_locks = int(active_locks)
        tier, tier_concession, user_ltv, order_count = loyalty_res

        # 4. Statutory GST rate / HSN (O(1) lookups) and the cost-derived reservation floor
        gst_rate = get_gst_rate(cat)
        hsn_code = get_hsn_code(cat)
        mdr_rate = 0.0236
        cat_lower = str(cat).lower()
        is_perishable = any(k in cat_lower for k in ["dairy", "bakery", "perishable", "milk", "bread", "food"])
        is_scarce = stock_depth <= 3

        floor = derive_reservation(
            list_price=orig_price,
            unit_cost=unit_cost,
            velocity=velocity,
            stock_depth=stock_depth,
            tier=tier,
            is_perishable=is_perishable,
        )
        reservation_price = floor.reservation_price_inr
        statutory_floor = reservation_price
        if floor.hold_reason:
            target_floor = orig_price
        else:
            target_discount = 0.05 + tier_concession
            if velocity == "high":
                target_discount = max(0.02, target_discount - 0.03)
            target_floor = round(max(reservation_price, orig_price * (1.0 - target_discount)), 2)

        result = {
            "status": "floor_reserved",
            "orig_price": orig_price,
            "unit_cogs_inr": floor.unit_cost_inr,
            "cogs_ratio": round(floor.unit_cost_inr / orig_price, 2) if (floor.unit_cost_inr and orig_price > 0) else None,
            "floor_available": floor.available,
            "hold_reason": floor.hold_reason,
            "reservation_price": reservation_price,
            "reservation_price_inr": reservation_price,
            "statutory_floor_inr": statutory_floor,
            "target_floor_inr": target_floor,
            "max_discount_pct": floor.max_discount_pct,
            "gst_rate": gst_rate,
            "hsn_code": hsn_code,
            "mdr_rate": mdr_rate,
            "stock_depth": stock_depth,
            "in_stock": in_stock,
            "velocity": velocity,
            "active_locks": active_locks,
            "user_ltv": user_ltv,
            "order_count": order_count,
            "loyalty_tier": tier,
            "tier_concession": tier_concession,
            "is_perishable": is_perishable,
            "is_scarce": is_scarce,
            "category": cat
        }

        # Publish A2A frame (telemetry surfaces only; never customer-visible)
        try:
            asyncio.create_task(redis_bus.publish("a2a:telemetry", {
                "id": str(uuid.uuid4()),
                "from": "margin_optimizer",
                "to": "adaptive_critic",
                "method": "margin.reserve_floor",
                "params": {
                    "product_id": product_id,
                    "statutory_floor": statutory_floor,
                    "target_floor": target_floor,
                    "gst_rate": gst_rate,
                    "velocity": velocity,
                    "floor_available": floor.available
                },
                "status": "success",
                "time": time.time() * 1000
            }))
        except Exception as exc:
            _log.warning("swarm telemetry/redis side-effect failed: %s", exc)

        return result



class AdaptiveCriticAgent(BaseAgent):
    """
    Subagent 2 in the 3-Agent Negotiation Swarm.
    Evaluates buyer's offer against margin floors and loyalty concession brackets.
    Critiques aggressive counter-offers and bounds permissible concessions.
    """
    def __init__(self):
        super().__init__("AdaptiveCritic")

    async def handle_critique_concession(self, params: Dict[str, Any]) -> Dict[str, Any]:
        orig_price = float(params.get("orig_price") or params.get("price") or 0.0)
        user_offer_str = str(params.get("user_offer") or "")
        if orig_price <= 0.0 or not params.get("statutory_floor_inr") or not params.get("target_floor_inr"):
            return {
                "status": "critique_unavailable",
                "critique": "Margin evaluation is missing; concession cannot be assessed.",
                "offer_acceptable": False,
            }
        statutory_floor = float(params["statutory_floor_inr"])
        target_floor = float(params["target_floor_inr"])
        user_id = params.get("user_id") or "default_user"
        tier = params.get("loyalty_tier")
        tier_concession = float(params.get("tier_concession") or 0.0)
        user_ltv = float(params.get("user_ltv") or 0.0)
        order_count = int(params.get("order_count") or 0)
        if not tier:
            tier, tier_concession, user_ltv, order_count = await acompute_user_loyalty(user_id)
        velocity = str(params.get("velocity") or "normal")

        numeric_offer, quantity = parse_negotiation_offer(user_offer_str, orig_price)

        critique = "Balanced offer within policy limits."
        offer_acceptable = True
        if numeric_offer is not None:
            if numeric_offer < statutory_floor:
                critique = f"Offer of ₹{numeric_offer:,.2f} is below statutory margin baseline. Counter at or above baseline."
                offer_acceptable = False
            elif numeric_offer < target_floor:
                critique = f"Offer of ₹{numeric_offer:,.2f} is between baseline and target margin. Approve for {tier} tier."
                offer_acceptable = (tier in ("PLATINUM", "GOLD"))
            else:
                critique = f"Offer of ₹{numeric_offer:,.2f} meets or exceeds target margin requirements."
                offer_acceptable = True

        recommended_discount = 0.04 + tier_concession
        if velocity == "high":
            recommended_discount = max(0.02, recommended_discount - 0.03)

        recommended_price = round(max(statutory_floor, min(orig_price, orig_price * (1.0 - recommended_discount))), 2)

        result = {
            "status": "critique_completed",
            "statutory_floor": statutory_floor,
            "target_floor": target_floor,
            "tier_concession": tier_concession,
            "recommended_price": recommended_price,
            "critique": critique,
            "offer_acceptable": offer_acceptable
        }

        try:
            asyncio.create_task(redis_bus.publish("a2a:telemetry", {
                "id": str(uuid.uuid4()),
                "from": "adaptive_critic",
                "to": "negotiator",
                "method": "critic.critique_concession",
                "params": {
                    "statutory_floor": statutory_floor,
                    "recommended_price": recommended_price,
                    "critique": critique[:80],
                    "offer_acceptable": offer_acceptable
                },
                "status": "success",
                "time": time.time() * 1000
            }))
        except Exception as exc:
            _log.warning("swarm telemetry/redis side-effect failed: %s", exc)

        return result

class NegotiatorAgent(BaseAgent):
    def __init__(self):
        super().__init__("Negotiator")
        
    async def handle_propose_price(self, params: Dict[str, Any]):
        """Code prices the deal from the cost-derived reservation floor; the AI model only writes the reply.
        Floor comes from MarginOptimizerAgent (real unit cost) - never from tool arguments."""
        from agents.deal_negotiator import get_deal_negotiator
        from services.negotiation_guardrails import DealContext, ReservationFloor

        user_id = params.get("user_id") or "default_user"
        sess_id = params.get("session_id")
        t_start = time.perf_counter()
        if sess_id:
            state = await aget_negotiation_state(sess_id)
            if state:
                if state.buyer_id not in (None, "", "buyer", user_id):
                    log_debug_telemetry("nego_session_owner_mismatch", {"session_id": sess_id})
                    return {"error": "session_not_owned", "accepted": False}
                state.history.append({"agent": self.name, "action": "propose", "price": params.get("price")})
                await asave_negotiation_state(state)

        product_id = params.get("product_id", "")
        product_name = params.get("product_title", "the product")
        user_offer = params.get("user_offer", "a discount")
        orig_price = float(params.get("price") or 0.0)

        numeric_offer, parsed_qty = parse_negotiation_offer(str(user_offer), orig_price)
        quantity = parsed_qty if parsed_qty > 1 else max(1, int(params.get("quantity") or 1))

        margin_eval = params.get("margin_eval") or {}
        if "reservation_price_inr" not in margin_eval:
            margin_eval = await MarginOptimizerAgent().handle_reserve_floor({
                "product_id": product_id,
                "price": orig_price,
                "user_id": user_id,
                "category": params.get("category", "Tech Accessories"),
            })

        floor = ReservationFloor(
            available=bool(margin_eval.get("floor_available")),
            reservation_price_inr=float(margin_eval.get("reservation_price_inr") or orig_price),
            unit_cost_inr=margin_eval.get("unit_cogs_inr"),
            max_discount_pct=float(margin_eval.get("max_discount_pct") or 0.0),
            hold_reason=margin_eval.get("hold_reason"),
        )
        stock_depth = int(margin_eval.get("stock_depth") or 0)
        ctx = DealContext(
            list_price_inr=orig_price,
            floor=floor,
            requested_quantity=quantity,
            stock_quantity=stock_depth,
            buyer_offer_inr=numeric_offer,
            alternatives=list(params.get("alternatives") or []),
        )
        tier = str(params.get("loyalty_tier") or margin_eval.get("loyalty_tier") or "BRONZE")

        state_ms = (time.perf_counter() - t_start) * 1000.0
        negotiator = params.get("deal_negotiator") or get_deal_negotiator()
        t_craft = time.perf_counter()
        deal = await negotiator.craft(
            ctx,
            product_title=product_name,
            category=margin_eval.get("category") or params.get("category"),
            buyer_message=str(params.get("buyer_message") or ""),
            shopper_profile=params.get("shopper_profile"),
            loyalty_tier=tier,
            round_no=int(params.get("round") or 1),
            user_id=user_id,
            custom_api_key=params.get("custom_api_key"),
        )
        reasoning = clean_customer_reasoning(deal.message)

        nego_version_tag = prompt_registry.get("negotiator").version_tag
        try:
            asyncio.create_task(redis_bus.publish("a2a:telemetry", {
                "id": str(uuid.uuid4()),
                "from": "negotiator",
                "to": "orchestrator",
                "method": "negotiator.propose_price",
                "params": {
                    "proposed_price": deal.unit_price_inr,
                    "source": deal.source,
                    "failure": deal.failure,
                    "overrides": deal.overrides,
                    "prompt_version_tag": nego_version_tag
                },
                "status": "success",
                "time": time.time() * 1000
            }))
        except Exception as exc:
            _log.warning("swarm telemetry/redis side-effect failed: %s", exc)

        total_bundle_price = round(deal.unit_price_inr * deal.quantity, 2)
        total_savings = round((orig_price - deal.unit_price_inr) * deal.quantity, 2)
        return {
            "proposed_price": deal.unit_price_inr,
            "unit_counter_offer_inr": deal.unit_price_inr,
            "quantity": deal.quantity,
            "total_bundle_price_inr": total_bundle_price,
            "total_savings_inr": total_savings,
            "summary": reasoning,
            "accepted": deal.accepted,
            "offers": deal.offers,
            "deal_source": deal.source,
            "deal_failure": deal.failure,
            "deal_overrides": deal.overrides,
            "wording_retry_after_s": deal.retry_after_s,
            "hold_reason": floor.hold_reason,
            "_timings_ms": {"state": round(state_ms), "craft": round((time.perf_counter() - t_craft) * 1000.0), "llm": round(deal.latency_ms), **{f"llm_{k}": round(v) for k, v in deal.stage_ms.items()}},
            "prompt_version_tag": nego_version_tag
        }


class FraudWatchdogAgent(BaseAgent):
    def __init__(self):
        super().__init__("FraudWatchdog")
        
    def handle_scan(self, params: Dict[str, Any]):
        email = params.get("email", "")
        phone = params.get("phone", "")
        amount = float(params.get("amount_inr", 0.0))
        query = params.get("query", "")
        ip_address = params.get("ip_address") or "unknown"
        delivery_address = params.get("delivery_address") or "unknown"
        res = fraud_scorer.evaluate_risk(email, phone, amount, query)
        risk_score = res.get("risk_score", 0.0)
        passed = risk_score < 0.7

        # If rejected, map directly into ecommerce_knowledge_graph
        fraud_ring_info = []
        if not passed or risk_score >= 0.7:
            from retrieval.knowledge_graph import knowledge_graph
            tx_id = params.get("transaction_id", f"rejected_{uuid.uuid4().hex[:8]}")
            knowledge_graph.map_fraud_node(
                transaction_id=tx_id,
                email=email,
                phone=phone,
                ip_address=ip_address,
                delivery_address=delivery_address,
                risk_score=risk_score,
                reasons=[res.get("recommendation", "High fraud risk")]
            )
            fraud_ring_info = knowledge_graph.traverse_fraud_rings()

        return {
            "fraud_probability": risk_score,
            "passed": passed,
            "recommendation": res.get("recommendation", ""),
            "fraud_rings_detected": fraud_ring_info
        }

class PolicyMatcherAgent(BaseAgent):
    def __init__(self):
        super().__init__("PolicyMatcher")
        
    def handle_check_compliance(self, params: Dict[str, Any]):
        from retrieval.policy_store import policy_vector_store
        action = params.get("action", "")
        matches = policy_vector_store.search_policies(action) if action else []
        return {"compliant": len(matches) > 0, "matches": [m["title"] for m in matches] if matches else []}

class TreasurySettlementAgent(BaseAgent):
    """
    Treasury & Settlement Specialist Agent.
    Validates 3-tranche milestone escrow schedules, verifies statutory GST ITC deductions,
    checks mandate spend ceilings (<= ₹40,000), and computes escrow tranche release dates.
    """
    def __init__(self):
        super().__init__("TreasurySettlement")

    def handle_schedule_tranches(self, params: Dict[str, Any]) -> Dict[str, Any]:
        total_amount = float(params.get("total_amount_inr", 0.0))
        hsn_code = str(params.get("hsn_code", "8471"))
        gst_rate = float(params.get("gst_rate", 0.18))
        
        # Max single mandate / tranche ceiling
        if total_amount > 40000.0:
            return {
                "status": "rejected",
                "reason": "Exceeds autonomous settlement threshold of ₹40,000. Step-up mandate required.",
                "cap_exceeded": True
            }

        # 3-Tranche Milestone Escrow: Day 0, Day 15, Day 30
        t1 = round(total_amount / 3.0, 2)
        t2 = round(total_amount / 3.0, 2)
        t3 = round(total_amount - t1 - t2, 2)
        
        now = time.time()
        now_dt = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
        d15_dt = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 15 * 86400))
        d30_dt = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 30 * 86400))
        
        gst_base = round(total_amount / (1.0 + gst_rate), 2)
        gst_tax = round(total_amount - gst_base, 2)

        return {
            "status": "approved",
            "total_amount_inr": total_amount,
            "hsn_code": hsn_code,
            "gst_rate": gst_rate,
            "tax_breakdown": {
                "taxable_amount": gst_base,
                "gst_amount": gst_tax,
                "itc_eligible": True
            },
            "tranches": [
                {"tranche": 1, "pct": "33.33%", "amount_inr": t1, "release_date": now_dt, "condition": "Immediate dispatch hold"},
                {"tranche": 2, "pct": "33.33%", "amount_inr": t2, "release_date": d15_dt, "condition": "15-day verification milestone"},
                {"tranche": 3, "pct": "33.34%", "amount_inr": t3, "release_date": d30_dt, "condition": "Final delivery sign-off"}
            ]
        }

class RiskGuardrailAgent(BaseAgent):
    """
    Risk & Guardrail Specialist Agent.
    Enforces reservation price floors, assesses user episodic trust,
    and detects abnormal order velocity or fraud ring patterns.
    """
    def __init__(self):
        super().__init__("RiskGuardrail")

    async def handle_evaluate_guardrails(self, params: Dict[str, Any]) -> Dict[str, Any]:
        offer_price = float(params.get("offer_price", 0.0))
        reservation_floor = float(params.get("reservation_floor", 0.0))
        user_id = params.get("user_id", "default_user")
        
        # Check 1: Reservation price floor
        if offer_price < reservation_floor:
            return {
                "guardrail_passed": False,
                "violation": "BELOW_RESERVATION_FLOOR",
                "reason": f"Offer of ₹{offer_price:,.2f} breaches hard margin floor ₹{reservation_floor:,.2f}."
            }

        # Check 2: Episodic Trust Score from 3-tier memory
        try:
            from core.memory import memory_coordinator
            shopper_profile = await memory_coordinator.hydrate_shopper_profile(user_id)
            trust_score = shopper_profile.get("episodic_trust_score", 0.85)
            return_ratio = shopper_profile.get("return_ratio", 0.0)
        except Exception:
            trust_score = 0.85
            return_ratio = 0.0

        if trust_score < 0.30 or return_ratio > 0.40:
            return {
                "guardrail_passed": False,
                "violation": "ELEVATED_EPISODIC_RISK",
                "trust_score": trust_score,
                "return_ratio": return_ratio,
                "reason": "Account flagged for elevated return velocity or low episodic trust."
            }

        return {
            "guardrail_passed": True,
            "trust_score": trust_score,
            "return_ratio": return_ratio,
            "reason": "All economic and behavioral guardrails satisfied."
        }

# Registry for routing
DYNAMIC_AGENT_REGISTRY = {}
A2A_CAPABILITY_CARDS = {}

def register_agent(name: str, agent, capabilities: list = None, cost: float = 0.01, latency_ms: int = 50):
    DYNAMIC_AGENT_REGISTRY[name] = agent
    # Construct an A2A Capability Card
    A2A_CAPABILITY_CARDS[name] = {
        "id": name,
        "interfaces": capabilities or ["default"],
        "cost_per_invocation": cost,
        "expected_latency_ms": latency_ms,
        "protocol": "json-rpc-2.0"
    }

register_agent("gating", GatingAgent(), ["verify_auth"], cost=0.0, latency_ms=10)
register_agent("context", ContextAgent(), ["enrich"], cost=0.05, latency_ms=200)
register_agent("critic", CriticAgent(), ["evaluate_proposal"], cost=0.1, latency_ms=500)
register_agent("margin_optimizer", MarginOptimizerAgent(), ["reserve_floor"], cost=0.05, latency_ms=100)
register_agent("adaptive_critic", AdaptiveCriticAgent(), ["critique_concession"], cost=0.08, latency_ms=150)
register_agent("negotiator", NegotiatorAgent(), ["propose_price", "negotiate_refund"], cost=0.15, latency_ms=800)
register_agent("fraud_watchdog", FraudWatchdogAgent(), ["check_fraud"], cost=0.05, latency_ms=100)
register_agent("policy_matcher", PolicyMatcherAgent(), ["check_policy"], cost=0.01, latency_ms=50)
register_agent("treasury_settlement", TreasurySettlementAgent(), ["schedule_tranches"], cost=0.02, latency_ms=40)
register_agent("risk_guardrail", RiskGuardrailAgent(), ["evaluate_guardrails"], cost=0.03, latency_ms=60)

async def broadcast_agent_capabilities():
    """A2A dynamic capability broadcasting using Capability Cards"""
    try:
        from core.redis_bus import redis_bus
        await redis_bus.connect()
        await redis_bus.publish("a2a:broadcast:capabilities", A2A_CAPABILITY_CARDS)
    except Exception as exc:
        _log.warning("swarm telemetry/redis side-effect failed: %s", exc)

async def discover_agent_for_method(method: str) -> str:
    """Dynamic discovery protocol to find the cheapest/fastest agent for a method."""
    candidates = []
    for agent_name, card in A2A_CAPABILITY_CARDS.items():
        if method in card["interfaces"] or "default" in card["interfaces"]:
            candidates.append(card)
    
    if not candidates:
        return None
        
    # Sort by cost, then latency
    candidates.sort(key=lambda x: (x["cost_per_invocation"], x["expected_latency_ms"]))
    return candidates[0]["id"]

async def route_a2a_message(agent_name: str, method: str, params: dict):
    """Routes a JSON-RPC call to a registered agent. A named agent must exist: an unknown name is an error,
    never silently re-routed to whichever agent is cheapest. Capability discovery applies only when no agent
    is named."""
    if not agent_name:
        agent_name = await discover_agent_for_method(method)
        if not agent_name:
            return {"error": f"No agent advertises method {method}"}
    agent = DYNAMIC_AGENT_REGISTRY.get(agent_name)
    if not agent:
        return {"error": f"Agent {agent_name} not found"}
    card = A2A_CAPABILITY_CARDS.get(agent_name, {})
    if method not in card.get("interfaces", []) and "default" not in card.get("interfaces", []):
        return {"error": f"Agent {agent_name} does not expose method {method}"}

    from core.a2a import create_rpc_request
    req = create_rpc_request(method, params)
    return await agent.process_rpc(req)


async def dispatch_a2a_message(target_agent: str, method: str, params: dict, timeout: int = 15):
    from core.tasks import process_agent_message
    from core.redis_bus import redis_bus
    
    correlation_id = str(uuid.uuid4())
    channel = f"a2a:reply:{correlation_id}"
    
    async def wait_for_reply():
        await redis_bus.connect()
        async with redis_bus.broadcast.subscribe(channel) as subscriber:
            process_agent_message.delay(target_agent, method, params, correlation_id)
            async for event in subscriber:
                data = json.loads(event.message)
                if data.get('status') == 'success':
                    return data.get('result')
                else:
                    raise RuntimeError(data.get('error', 'Unknown A2A error'))
                    
    try:
        return await asyncio.wait_for(wait_for_reply(), timeout=timeout)
    except asyncio.TimeoutError:
        raise TimeoutError(f"A2A dispatch to {target_agent} timed out after {timeout} seconds.")


