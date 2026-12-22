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
                "to": "negotiator",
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



class NegotiatorAgent(BaseAgent):
    def __init__(self):
        super().__init__("Negotiator")
        
    async def handle_propose_price(self, params: Dict[str, Any]):
        """The AI model decides the deal inside limits derived from real unit cost.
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
                    "model": deal.model_profile,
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
            "deal_overrides": deal.overrides,
            "model_profile": deal.model_profile,
            "hold_reason": floor.hold_reason,
            "_timings_ms": {"state": round(state_ms), "craft": round((time.perf_counter() - t_craft) * 1000.0), "llm": round(deal.latency_ms), **{f"llm_{k}": round(v) for k, v in deal.stage_ms.items()}},
            "prompt_version_tag": nego_version_tag
        }
