import asyncio
import json
import logging
import re
import time
from typing import Any, Callable, Dict, List, Optional
from pydantic import BaseModel
from core.model_rotation import AgentUnavailable

logger = logging.getLogger(__name__)

# Provide standard schema definition
class ToolSchema(BaseModel):
    name: str
    description: str
    parameters: Dict[str, Any]
    required: List[str]

class ToolResponseEnvelope(BaseModel):
    data: Any
    metadata: Dict[str, Any]
    error_state: Dict[str, Any]

class UnifiedToolRegistry:
    def __init__(self):
        self._tools = {}
        self._schemas = []

    def register(self, name: str, description: str, func: Callable, parameters: Dict[str, Any], required: List[str]):
        # Wrap the function to strictly return a ToolResponseEnvelope dict
        async def wrapper(**kwargs):
            start_time = time.time()
            error_state = {"has_error": False, "code": None, "recovery_hint": None, "message": None}
            data = None
            try:
                # Schema boundary check
                for req in required:
                    if req not in kwargs:
                        raise ValueError(f"Missing required parameter: {req}")
                        
                data = await func(**kwargs)
            except ValueError as ve:
                error_state = {
                    "has_error": True,
                    "code": "SCHEMA_VALIDATION_ERROR",
                    "recovery_hint": f"Your request was missing required fields or had invalid enum values. Review schema keys: {list(parameters.keys())}",
                    "message": str(ve)
            }
            except Exception as e:
                # Dynamic Tool Error Boundaries
                error_state = {
                    "has_error": True,
                    "code": "TOOL_EXECUTION_FAILURE",
                    "recovery_hint": f"The tool {name} crashed. Diagnostic hint: Verify that parameters {list(kwargs.keys())} matched the expected schema bounds.",
                    "message": str(e)
            }
            
            return ToolResponseEnvelope(
                data=data,
                metadata={"execution_time_ms": int((time.time() - start_time) * 1000), "tool": name},
                error_state=error_state
        ).model_dump()
            
        self._tools[name] = wrapper
        self._schemas.append(ToolSchema(
            name=name,
            description=description,
            parameters=parameters,
            required=required
    ))

    def get_tool(self, name: str) -> Callable:
        return self._tools.get(name)

    def get_all_schemas(self) -> List[Dict[str, Any]]:
        return [s.model_dump() for s in self._schemas]

    def list_tools(self) -> List[ToolSchema]:
        return list(self._schemas)
        
    def get_all_tools(self) -> Dict[str, Callable]:
        return self._tools

unified_tool_registry = UnifiedToolRegistry()

# ==========================================
# Tools the shopping agent can use
# ==========================================
# Each tool reads or prepares; none of them places an order, moves money or settles a return. Those need the shopper's
# own confirmation on the page the agent points to. `caller_context` is injected by the MCP server, never by the model.

MAX_RESULTS = 8


def _user_id(kwargs: Dict[str, Any]) -> str:
    ctx = kwargs.get("caller_context") or {}
    uid = ctx.get("user_id") or ctx.get("sub")
    if not uid:
        raise PermissionError("Sign-in is required for this.")
    return str(uid)


def _identity(kwargs: Dict[str, Any]):
    from core.security import AuthenticatedIdentity
    ctx = kwargs.get("caller_context") or {}
    uid = _user_id(kwargs)
    return AuthenticatedIdentity(
        user_id=uid, sub=str(ctx.get("customer_id") or ctx.get("sub") or uid), email=str(ctx.get("email") or ""),
        phone=ctx.get("phone"), tier=str(ctx.get("customer_tier") or "standard"), role=str(ctx.get("role") or "shopper"),
    )


def _product_view(p: Dict[str, Any], full: bool = False) -> Dict[str, Any]:
    meta = p.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except json.JSONDecodeError:
            meta = {}
    view = {
        "id": str(p.get("id")),
        "title": p.get("title"),
        "brand": p.get("brand") or meta.get("brand"),
        "category": p.get("category"),
        "price_inr": float(p.get("price_inr") or 0.0),
        "in_stock": bool(p.get("in_stock", True)),
        "stock_quantity": p.get("stock_quantity"),
        "description": str(p.get("description") or "")[: 600 if full else 140],
        "specs": p.get("specs") or meta.get("specs") or {},
    }
    for key in ("similarity_score", "is_cross_sell"):
        if p.get(key):
            view[key] = p[key]
    return view


def _number(value: Any) -> Optional[float]:
    if value in (None, "", "null"):
        return None
    found = re.sub(r"[^\d.]", "", str(value))
    return float(found) if found else None


async def search_products_tool(query: str = "", max_price_inr: Any = None, min_price_inr: Any = None, limit: Any = 6, **_):
    from api.v1.endpoints.commerce.facet_retrieval import execute_facet_hybrid_retrieval
    ceiling, floor = _number(max_price_inr), _number(min_price_inr)
    text = str(query).strip()
    if not text:
        raise ValueError("query must name a kind of product, e.g. 'sweat resistant earbuds'")
    bounded = text + (f" under {ceiling:.0f}" if ceiling else "") + (f" above {floor:.0f}" if floor else "")
    count = max(1, min(int(_number(limit) or 6), MAX_RESULTS))
    found, facets, _refused = await execute_facet_hybrid_retrieval(bounded, limit=count)
    items = [_product_view(p) for p in found]
    if ceiling:
        items = [i for i in items if i["price_inr"] <= ceiling]
    if floor:
        items = [i for i in items if i["price_inr"] >= floor]
    result: Dict[str, Any] = {"items": items, "count": len(items)}
    if not items:
        unknown = facets.get("out_of_catalog_terms") or []
        result["note"] = (f"No product mentions {', '.join(unknown)}. Try the product type itself." if unknown
                          else "Nothing matched. Try other words or a different budget.")
        if unknown:
            result["unknown_words"] = unknown
        if facets.get("lowest_exact_price"):
            result["cheapest_match_inr"] = facets["lowest_exact_price"]
    return result


async def _load_products(ids: List[str]) -> List[Dict[str, Any]]:
    from database.models import AsyncSessionLocal, ProductRecord
    from sqlalchemy import or_, select
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(ProductRecord).where(or_(ProductRecord.id.in_(ids), ProductRecord.sku.in_(ids))))).scalars().all()
        return [{
            "id": r.id, "title": r.title, "category": r.category, "price_inr": r.price_inr, "description": r.description,
            "in_stock": r.in_stock, "stock_quantity": r.stock_quantity,
            "metadata": getattr(r, "metadata_json", None) or getattr(r, "meta", None) or {},
        } for r in rows]


async def get_products_tool(product_ids: Any = None, **_):
    ids = [str(i).strip() for i in (product_ids if isinstance(product_ids, list) else str(product_ids or "").split(",")) if str(i).strip()][:MAX_RESULTS]
    if not ids:
        raise ValueError("product_ids is required")
    items = [_product_view(p, full=True) for p in await _load_products(ids)]
    found = {i["id"] for i in items}
    return {"items": items, "not_found": [i for i in ids if i not in found]}


async def goes_well_with_tool(product_id: str = "", **_):
    from api.v1.endpoints.commerce.facet_retrieval import execute_facet_hybrid_retrieval
    base = await _load_products([str(product_id)])
    if not base:
        raise ValueError(f"No product has the id {product_id}")
    found, _facets, _refused = await execute_facet_hybrid_retrieval(f"{base[0]['title']} combos", limit=6)
    return {"for": str(product_id), "items": [_product_view(p) for p in found if p.get("is_cross_sell")]}


async def plan_bundle_tool(parts: Any = None, budget_inr: Any = None, **_):
    from retrieval.bundle_planner import plan_set, read_parts
    from retrieval.knowledge_graph import knowledge_graph
    wanted = read_parts(parts, _number)

    async def search(text: str, cap: Optional[float]) -> Dict[str, Any]:
        found = await search_products_tool(text, max_price_inr=cap, limit=MAX_RESULTS)
        for item in found["items"]:
            item["description"] = item["description"][:80]
        return found

    return await plan_set(wanted, _number(budget_inr), search=search, check=knowledge_graph.validate_bundle_compatibility)


def _order_view(o: Any) -> Dict[str, Any]:
    return {
        "order_id": o.order_id,
        "product_id": o.product_id,
        "quantity": o.quantity or 1,
        "amount_inr": float(o.total_amount_inr or o.amount_inr or 0.0),
        "payment_status": o.status,
        "delivery_status": o.delivery_status,
        "ordered_at": o.order_date.isoformat() if o.order_date else None,
        "delivered_at": o.delivered_at.isoformat() if o.delivered_at else None,
        "return_status": None if o.resolution_status in (None, "DELIVERED", "PENDING") else o.resolution_status,
    }


async def my_orders_tool(order_id: Any = None, **kwargs):
    from database.models import AsyncSessionLocal, OrderRecord
    from sqlalchemy import func, select
    uid = _user_id(kwargs)
    stmt = select(OrderRecord).where(OrderRecord.user_id == uid)
    if order_id:
        stmt = stmt.where(func.lower(OrderRecord.order_id) == str(order_id).strip().lower())
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(stmt.order_by(OrderRecord.order_date.desc()).limit(10))).scalars().all()
    orders = [_order_view(o) for o in rows]
    titles = {p["id"]: p["title"] for p in await _load_products(sorted({o["product_id"] for o in orders if o["product_id"]}))} if orders else {}
    for o in orders:
        o["product_title"] = titles.get(o["product_id"])
    result: Dict[str, Any] = {"orders": orders}
    if not orders:
        result["note"] = "This shopper has no order with that id." if order_id else "This shopper has no orders yet."
    return result


async def search_policies_tool(question: str = "", product_category: Any = None, **_):
    from retrieval.policy_store import policy_vector_store
    found = await asyncio.to_thread(policy_vector_store.search_policies, str(question), 3, 0.20, str(product_category) if product_category else None)
    return {"policies": [{
        "policy_id": p.get("id"), "title": p.get("title"), "category": p.get("category"),
        "rule": p.get("rule_summary"), "conditions": p.get("conditions"), "outcome": p.get("outcome"),
        "window_days": p.get("max_return_window_days"), "restocking_fee_pct": p.get("restocking_fee_pct"),
    } for p in found]}


async def check_return_tool(order_id: str = "", problem: str = "", item_opened: Any = False, **kwargs):
    """Runs the returns agent on the shopper's own order. The outcome is a proposal; the shopper confirms it on Returns."""
    from api.v1.endpoints.resolution import ClaimEvaluationRequest, evaluate_claim
    from fastapi import HTTPException
    orders = (await my_orders_tool(order_id=order_id, **kwargs))["orders"]
    if not orders:
        raise ValueError("This shopper has no order with that id. Use my_orders to find it.")
    req = ClaimEvaluationRequest(order_id=orders[0]["order_id"], product_id=orders[0]["product_id"], claim_reason=str(problem),
                                 condition_opened=str(item_opened).lower() in ("true", "1", "yes"))
    try:
        res = await evaluate_claim(req, _rate=None, caller=_identity(kwargs), x_openrouter_key=None)
    except HTTPException as exc:
        raise ValueError(str(exc.detail)) from exc
    except AgentUnavailable as exc:
        raise ValueError(f"The return can't be assessed right now and nothing was decided. {exc.customer_message}") from exc
    out = res.output if hasattr(res, "output") else (res.get("output") or res)
    return {
        "order_id": req.order_id, "decision": out.get("decision"), "remedy": out.get("remedy") or (out.get("adjudication") or {}).get("remedy"),
        "refund_amount_inr": out.get("refund_amount_inr"), "store_credit_amount_inr": out.get("store_credit_amount_inr"),
        "explanation": out.get("empathic_response"), "next_step": f"The shopper confirms on /resolution?order_id={req.order_id}",
    }


async def negotiate_price_tool(product_id: str = "", unit_offer_inr: Any = None, quantity: Any = 1, shopper_message: str = "", **kwargs):
    """Puts the shopper's offer to the negotiation agent and returns its answer with a reserved price."""
    from api.v1.endpoints.commerce.negotiation import negotiate_price
    from api.v1.endpoints.commerce.schemas import NegotiateRequest
    from fastapi import HTTPException, Response
    offer = _number(unit_offer_inr)
    if not offer:
        raise ValueError("unit_offer_inr is required: ask the shopper what they want to pay per unit.")
    try:
        res = await negotiate_price(
            NegotiateRequest(product_id=str(product_id), unit_offer=offer, quantity=int(_number(quantity) or 1), buyer_message=str(shopper_message)[:500] or None),
            Response(), _identity(kwargs))
    except HTTPException as exc:
        raise ValueError(str(exc.detail)) from exc
    except AgentUnavailable as exc:
        raise ValueError(f"The negotiator can't answer right now, so no price was agreed. {exc.customer_message}") from exc
    return {
        "product_id": str(product_id), "accepted": res["accepted"], "unit_price_inr": res["counter_offer_inr"],
        "quantity": res["quantity"], "total_inr": res["total_bundle_price_inr"], "reply": res["empathetic_assessment"],
        "round": (res.get("margin_ledger") or {}).get("round"), "list_price_inr": (res.get("margin_ledger") or {}).get("mrp_inr"),
    }


async def prepare_checkout_tool(product_id: str = "", quantity: Any = 1, **kwargs):
    """A checkout summary for the shopper to confirm. No order exists until they pay on the checkout screen."""
    from core.redis_client import get_async_redis_client
    uid, qty = _user_id(kwargs), max(1, int(_number(quantity) or 1))
    products = await _load_products([str(product_id)])
    if not products:
        raise ValueError(f"No product has the id {product_id}")
    p = products[0]
    if not p["in_stock"] or int(p["stock_quantity"] or 0) < qty:
        raise ValueError(f"Only {int(p['stock_quantity'] or 0)} in stock.")
    unit, lease_id = float(p["price_inr"]), None
    redis = await get_async_redis_client()
    raw = await redis.get(f"nego:{uid}:{p['id']}") if redis else None
    deal = json.loads(raw) if raw else {}
    if deal.get("accepted") and int(deal.get("quantity") or 1) == qty and float(deal.get("expires_at") or 0) > time.time():
        unit, lease_id = float(deal["agreed_price_inr"]), deal.get("lease_id")
    return {"checkout_preview": {
        "product_id": p["id"], "title": p["title"], "quantity": qty, "unit_price_inr": unit, "amount_inr": round(unit * qty, 2),
        "negotiation_lease_id": lease_id, "needs_confirmation": True,
    }}


def _params(**props: Any) -> Dict[str, Any]:
    return {"type": "object", "properties": {k: ({"type": v} if isinstance(v, str) else v) for k, v in props.items()}}


_num = {"type": "number", "minimum": 0}
for _name, _about, _func, _schema, _required in (
    ("search_products", "Search the catalog by meaning and keywords. Use short product words. Returns ids, prices, stock and specs.",
     search_products_tool, _params(query="string", max_price_inr=_num, min_price_inr=_num, limit="integer"), ["query"]),
    ("get_products", "Full details of up to 8 products by id. Use it to compare items or follow up on ones already shown.",
     get_products_tool, _params(product_ids={"type": "array", "items": {"type": "string"}}), ["product_ids"]),
    ("goes_well_with", "Items that pair well with a product (accessories, same-brand pieces).",
     goes_well_with_tool, _params(product_id="string"), ["product_id"]),
    ("bundle_planner", "Find every part of a setup, kit or outfit in one call, within a total budget. You name 2 to 6 parts, each with a "
     "short search phrase and its share of the budget. Returns a suggested set with its total, other options and missing parts.",
     plan_bundle_tool, _params(budget_inr=_num, parts={"type": "array", "items": _params(part="string", search="string", max_price_inr=_num)}), ["parts"]),
    ("my_orders", "This shopper's own orders, newest first, or one order by id: payment, delivery and return status.",
     my_orders_tool, _params(order_id="string"), []),
    ("search_policies", "Store rules on returns, refunds, exchanges, warranty and damage. Pass the product category; rules differ.",
     search_policies_tool, _params(question="string", product_category="string"), ["question"]),
    ("check_return", "Assess a return or refund for one of the shopper's orders. Gives a proposed outcome; nothing is refunded yet.",
     check_return_tool, _params(order_id="string", problem="string", item_opened="boolean"), ["order_id", "problem"]),
    ("negotiate_price", "Put the shopper's price offer to the negotiator. Items from ₹1,000 only.",
     negotiate_price_tool, _params(product_id="string", unit_offer_inr=_num, quantity="integer", shopper_message="string"), ["product_id", "unit_offer_inr"]),
    ("prepare_checkout", "Prepare a checkout for the shopper to confirm and pay. Does not place an order.",
     prepare_checkout_tool, _params(product_id="string", quantity="integer"), ["product_id"]),
):
    unified_tool_registry.register(_name, _about, _func, _schema, _required)

tool_registry = unified_tool_registry
