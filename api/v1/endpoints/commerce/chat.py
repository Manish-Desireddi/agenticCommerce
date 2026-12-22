"""Commerce API: chat. Every message goes to the shopping agent; this module only carries its results to the UI."""
import asyncio
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends

from agents.base import AgentTask
from api.rate_limiter import check_rate_limit
from api.v1.endpoints.resolution import aget_user_openrouter_api_key
from core.security import AuthenticatedIdentity, get_verified_caller
from core.telemetry import log_debug_telemetry

from .schemas import CommerceChatRequest

router = APIRouter()

_TOOL_LABELS = {
    "search_products": "Searched the catalog",
    "get_products": "Checked product details",
    "goes_well_with": "Looked for matching items",
    "bundle_planner": "Planned a set",
    "my_orders": "Looked up your orders",
    "search_policies": "Read the store policy",
    "check_return": "Assessed the return",
    "negotiate_price": "Negotiated the price",
    "prepare_checkout": "Prepared checkout",
}


def _steps(output: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What the agent really did, one entry per tool it ran."""
    return [{
        "agent_id": f"step_{i}_{s['tool']}",
        "role": _TOOL_LABELS.get(s["tool"], s["tool"]),
        "tool_invoked": s["tool"],
        "action_taken": s.get("why") or _TOOL_LABELS.get(s["tool"], s["tool"]),
        "status": "SUCCESS" if s["ok"] else "error",
        "output_summary": "",
        "latency_ms": s["latency_ms"],
    } for i, s in enumerate(output.get("agent_steps") or [], start=1)]


def _order_card(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    orders = result.get("orders") or []
    if len(orders) != 1:
        return None
    o = orders[0]
    return {"order_id": o["order_id"], "status": o["delivery_status"] or o["payment_status"], "amount_inr": o["amount_inr"],
            "items_count": o["quantity"], "created_at": o["ordered_at"], "tax_invoice_available": o["payment_status"] in ("PAID", "SETTLED")}


def _policy_card(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    top = next(iter(result.get("policies") or []), None)
    if not top:
        return None
    return {"policy_id": top["policy_id"], "category": top["category"], "duration_days": top["window_days"], "rules": top["rule"]}


def _negotiation_card(result: Dict[str, Any], products: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not result.get("product_id"):
        return None
    product = next((p for p in products if str(p.get("id")) == result["product_id"]), {})
    return {"target_sku": result["product_id"], "product_title": product.get("title") or result["product_id"],
            "quantity": result["quantity"], "base_price_inr": result.get("list_price_inr") or product.get("price_inr"),
            "agreed_price_inr": result["unit_price_inr"], "accepted": result["accepted"]}


@router.post("/chat", summary="Ask the shopping agent")
async def commerce_chat(
    req: CommerceChatRequest,
    _rate: None = Depends(check_rate_limit),
    identity: AuthenticatedIdentity = Depends(get_verified_caller),
):
    from core.memory import memory_coordinator
    from core.react_loop import react_loop
    from retrieval.knowledge_graph import build_live_workbench_subgraph

    claims = identity.to_context()
    # AgentUnavailable is left to the app-wide handler: the shopper is told, never shown a stand-in answer.
    result = await react_loop.execute(AgentTask(
        # Unique per request: an id derived from the text would resume another shopper's run of the same question.
        task_id=f"comm_{uuid.uuid4().hex}",
        instruction=req.query,
        parameters={
            "session_id": req.session_id,
            "seen_product_ids": (req.seen_product_ids or [])[-12:] or None,
            "conversation_history": req.conversation_history or req.prior_turns,
            "customer_tier": identity.tier,
            "claims": claims,
            # A shopper's own saved key spends their own free quota instead of the shared one.
            "openrouter_api_key": await aget_user_openrouter_api_key(identity),
        },
    ))

    out = result.output
    tools: Dict[str, Any] = out.pop("tool_results", {})
    out.pop("memory", None)
    products = out["recommendations"]
    out["subagents_spawned"] = _steps(out)
    out["order_telemetry"] = _order_card(tools.get("my_orders") or {})
    out["policy_card"] = _policy_card(tools.get("search_policies") or {})
    out["negotiation_mount"] = _negotiation_card(tools.get("negotiate_price") or {}, products)
    out["checkout_preview"] = (tools.get("prepare_checkout") or {}).get("checkout_preview")
    out["return_assessment"] = tools.get("check_return")
    if products:
        out["graph"] = out["knowledge_graph"] = build_live_workbench_subgraph(
            query=req.query,
            products=[p for p in products if not p.get("is_cross_sell")],
            cross_sells=[p for p in products if p.get("is_cross_sell")],
        )

    task = asyncio.create_task(memory_coordinator.persist_episodic_interaction(
        user_id=identity.user_id, session_id=req.session_id or f"sess_{identity.user_id}", interaction_type="commerce_chat",
        content=f"Query: {req.query}", metadata={"query": req.query, "tools": [s["tool_invoked"] for s in out["subagents_spawned"]], "items_count": len(products)},
    ))
    task.add_done_callback(lambda t: t.cancelled() or (t.exception() and log_debug_telemetry("chat_memory_note", {"error": type(t.exception()).__name__})))

    return {
        "task_id": result.task_id,
        "status": result.status,
        "output": out,
        "execution_time_ms": result.latency_ms,
        "citations": out.get("citations") or [],
    }
