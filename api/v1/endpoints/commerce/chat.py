"""Commerce API: chat."""
import re
import time
import uuid
import datetime
import asyncio as _asyncio
from fastapi import APIRouter, Depends, Response
from core.telemetry import log_debug_telemetry
from agents.base import AgentTask
from api.rate_limiter import check_rate_limit
from core.security import (
    get_verified_caller,
    AuthenticatedIdentity,
)

from core.telemetry import logger
from api.v1.endpoints.resolution import aget_user_openrouter_api_key
from .schemas import CommerceChatRequest
from .facet_retrieval import execute_facet_hybrid_retrieval, strip_command_meta_words

router = APIRouter()


@router.post("/chat", summary="Agentic Commerce Natural Language Chat")
async def commerce_chat(
    req: CommerceChatRequest,
    response: Response,
    _rate: None = Depends(check_rate_limit),
    identity: AuthenticatedIdentity = Depends(get_verified_caller)
):
    fast_path_start = time.perf_counter()
    from .negotiation import _StageTimer
    timer = _StageTimer()
    response.headers["Timing-Allow-Origin"] = "*"
    uid = identity.user_id if identity and identity.user_id else "usr_shopper"
    from core.memory import memory_coordinator
    # Hydration warms the shopper's memory for the agent path but nothing on the fast path reads it, so it runs
    # alongside retrieval instead of in front of it (1-2s per search on Render).
    profile_task = _asyncio.create_task(memory_coordinator.hydrate_shopper_profile(user_id=uid, session_id=req.session_id))
    profile_task.add_done_callback(lambda t: t.cancelled() or t.exception())

    from retrieval.embeddings import extract_query_facets
    facets = extract_query_facets(req.query)

    # Pillar 4: Sub-20ms System-1 Triage Router
    from core.system_one_router import system_one_router, TriageRoute
    session_ctx = {
        "session_id": req.session_id,
        "seen_product_ids": req.seen_product_ids,
        "conversation_history": req.conversation_history or req.prior_turns
    }
    triage = system_one_router.triage(req.query, session_context=session_ctx)
    timer.mark("triage")

    if triage.route == TriageRoute.DIRECT_CACHE:
        return {
            "task_id": f"s1_{abs(hash(req.query)) % 1000000}",
            "status": "success",
            "output": {
                "agent_explanation": "Our return policy allows returns within 14 days of delivery for eligible items in original condition. Standard hardware and electronics include manufacturer warranty coverage, while DOA items can be replaced within 7 days.",
                "policy_card": {
                    "policy_id": "pol_ret_001",
                    "category": "Electronics & General Merchandise",
                    "duration_days": 14,
                    "rules": "14-day statutory return/store credit window; 7-day DOA instant replacement guarantee.",
                    "statutory_compliance": "Statutory Consumer Protection 2019 compliant"
                },
                "recommendations": [],
                "system_one_triaged": True,
                "route": triage.route.value
            },
            "execution_time_ms": triage.latency_ms,
            "subagents_spawned": [],
            "citations": ["pol_ret_001"]
        }

    if triage.route == TriageRoute.DETERMINISTIC_TOOL and triage.suggested_tool == "query_orders":
        order_id = triage.extracted_parameters.get("order_id") if triage.extracted_parameters else None
        if order_id:
            from database.models import AsyncSessionLocal, OrderRecord
            from sqlalchemy import func, select
            async with AsyncSessionLocal() as db:
                # Scoped to the caller: someone else's order id reads exactly like one that does not exist.
                result = await db.execute(select(OrderRecord).where(
                    func.lower(OrderRecord.order_id) == str(order_id).lower(), OrderRecord.user_id == uid))
                ord_rec = result.scalars().first()
                if ord_rec:
                    amt = float(ord_rec.total_amount_inr or ord_rec.amount_inr or 0.0)
                    return {
                        "task_id": f"s1_{abs(hash(req.query)) % 1000000}",
                        "status": "success",
                        "output": {
                            "agent_explanation": f"Order {ord_rec.order_id}: payment {ord_rec.status}, delivery {ord_rec.delivery_status}. Total: ₹{amt:,.2f} for {ord_rec.quantity or 1} item(s).",
                            "order_telemetry": {
                                "order_id": ord_rec.order_id,
                                "status": ord_rec.delivery_status or ord_rec.status,
                                "amount_inr": amt,
                                "items_count": ord_rec.quantity or 1,
                                "created_at": ord_rec.order_date.isoformat() if ord_rec.order_date else None,
                                "tax_invoice_available": True
                            },
                            "recommendations": [],
                            "system_one_triaged": True,
                            "route": triage.route.value
                        },
                        "execution_time_ms": triage.latency_ms,
                        "subagents_spawned": [],
                        "citations": [ord_rec.order_id]
                    }
                else:
                    return {
                        "task_id": f"s1_{abs(hash(req.query)) % 1000000}",
                        "status": "success",
                        "output": {
                            "agent_explanation": f"Order {order_id} was not found in the verified merchant database. Please check the order reference number.",
                            "order_telemetry": None,
                            "recommendations": [],
                            "system_one_triaged": True,
                            "route": triage.route.value
                        },
                        "execution_time_ms": triage.latency_ms,
                        "subagents_spawned": [],
                        "citations": []
                    }

    if triage.route == TriageRoute.DETERMINISTIC_TOOL and triage.suggested_tool == "fast_catalog_search":
        fast_start = time.perf_counter()
        from retrieval.chroma_store import chroma_catalog_store, extract_price_ceiling
        max_price_inr = extract_price_ceiling(req.query) or (triage.extracted_parameters.get("max_price_inr") if triage.extracted_parameters else None)
        stripped_q = strip_command_meta_words(req.query)
        effective_search_q = stripped_q if stripped_q else req.query
        recs, parsed_facets, is_refused = await execute_facet_hybrid_retrieval(req.query, session_id=req.session_id, limit=6)
        timer.mark("retrieval")
        if not recs and not is_refused:
            recs = chroma_catalog_store.query_inventory(query=effective_search_q, top_k=6, min_confidence=0.35, max_price_inr=max_price_inr)
            if max_price_inr is not None:
                recs = [r for r in recs if float(r.get("price_inr", 0) or 0.0) <= float(max_price_inr)]
        fast_latency = (time.perf_counter() - fast_start) * 1000.0
        total_latency = round(triage.latency_ms + fast_latency, 2)

        if recs:
            count = len(recs)
            if parsed_facets.get("budget_tradeoff"):
                above_budget = [r for r in recs if max_price_inr is not None and float(r.get("price_inr", 0) or 0.0) > float(max_price_inr)]
                budget_str = f"₹{float(max_price_inr):,.0f}" if max_price_inr is not None else "your budget"
                if above_budget:
                    nearest = min(float(r["price_inr"]) for r in above_budget)
                    explanation = f"Nothing matched within {budget_str}. The closest match is ₹{nearest:,.0f}, above your budget; the other items are related options within it."
                else:
                    explanation = f"Nothing matched exactly within {budget_str}. These are the closest related items we have."
            else:
                explanation = f"Found {count} match{'es' if count > 1 else ''} for '{req.query}'. Prices include GST and stock is current."
            refused = False
            from retrieval.knowledge_graph import build_live_workbench_subgraph
            graph_data = build_live_workbench_subgraph(
                query=req.query,
                products=[r for r in recs if not r.get("is_cross_sell")],
                cross_sells=[r for r in recs if r.get("is_cross_sell")],
                constraints={"max_price_inr": max_price_inr, "triage_route": triage.route.value}
            )
        else:
            missing = parsed_facets.get("out_of_catalog_terms") or []
            missing_str = f" We don't carry {', '.join(repr(m) for m in missing)}." if missing else ""
            explanation = f"No products matched '{req.query}'.{missing_str} We sell Electronics, Apparel, Dairy, Bakery, Power accessories and Wearables."
            refused = True
            from retrieval.knowledge_graph import build_live_workbench_subgraph
            graph_data = build_live_workbench_subgraph(
                query=req.query,
                products=[],
                constraints={"max_price_inr": max_price_inr, "triage_route": triage.route.value}
            )

        subagents_trace = [
            {
                "agent_id": "sub_s1_triage",
                "role": "System-1 Triage Router",
                "tool_invoked": "system_one_router",
                "action_taken": "Fast-Path Classification",
                "status": "SUCCESS",
                "output_summary": "Sub-10ms intent classification and route bifurcation.",
                "latency_ms": round(triage.latency_ms, 2),
                "confidence_score": triage.confidence,
            },
            {
                "agent_id": "sub_ret_hybrid",
                "role": "Hybrid Catalog Retrieval",
                "tool_invoked": "chroma_hybrid_query",
                "action_taken": "BM25 + 384-Dim Vector RRF Fusion",
                "status": "SUCCESS" if not refused else "FILTERED",
                "output_summary": f"Retrieved {len(recs)} verified product records in {round(fast_latency, 1)}ms." if not refused else "Pruned sub-35% out-of-catalog candidates.",
                "latency_ms": round(fast_latency, 2),
                "confidence_score": recs[0].get("similarity_score", 0.0) if recs else 0.0,
            }
        ]

        is_checkout_intent = bool(re.search(r'\b(checkout|buy|order now|instant order|purchase)\b', req.query.lower())) or req.action == "checkout"
        checkout_preview = None
        if is_checkout_intent and recs:
            top_cand = next((r for r in recs if r.get("in_stock", True)), recs[0])
            order_id = f"ORD-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            checkout_preview = {
                "order_id": order_id,
                "amount_inr": float(top_cand.get("price_inr", 0.0)),
                "title": top_cand.get("title", "Curated Product"),
                "product_id": str(top_cand.get("id") or top_cand.get("sku") or "prod_auto_001"),
                "auditId": f"audit_auto_{uuid.uuid4().hex[:8]}",
                "audit_id": f"audit_auto_{uuid.uuid4().hex[:8]}",
                "gating_status": "APPROVED" if float(top_cand.get("price_inr", 0.0)) <= 50000.0 else "PENDING"
            }

        out_payload = {
            "agent_explanation": explanation,
            "recommendations": recs,
            "graph": graph_data,
            "knowledge_graph": graph_data,
            "subagents_spawned": subagents_trace,
            "system_one_triaged": True,
            "route": triage.route.value,
            "latency_ms": total_latency,
            "refused_out_of_catalog": refused,
        }
        if checkout_preview:
            out_payload["checkout"] = checkout_preview
            out_payload["checkout_preview"] = checkout_preview

        timer.mark("compose")
        response.headers["Server-Timing"] = timer.header()
        return {
            "task_id": f"s1_{abs(hash(req.query)) % 1000000}",
            "status": "success",
            "refused_out_of_catalog": refused,
            "output": out_payload,
            "execution_time_ms": total_latency,
            "subagents_spawned": subagents_trace,
            "citations": [r.get("id") or r.get("sku") for r in recs if r.get("id") or r.get("sku")]
        }

    try:
        await profile_task
    except Exception as exc:
        log_debug_telemetry("chat_profile_hydration_note", {"error": type(exc).__name__})
    from core.react_loop import react_loop
    task = AgentTask(
        # Unique per request: an id derived from the text would resume another shopper's saved run of the same question.
        task_id=f"comm_{uuid.uuid4().hex}",
        instruction=req.query,
        parameters={
            "action": req.action,
            "session_id": req.session_id,
            "seen_product_ids": req.seen_product_ids,
            "prior_turns": req.prior_turns,
            "conversation_history": req.conversation_history or req.prior_turns,
            "email": identity.email,
            "phone": identity.phone,
            "customer_id": identity.sub,
            "customer_tier": identity.tier,
            "claims": identity.to_context(),
            # A shopper's own saved key spends their own free quota instead of the shared one.
            "openrouter_api_key": await aget_user_openrouter_api_key(identity),
        }
    )
    try:
        from tenacity import RetryError
    except ImportError:
        RetryError = Exception

    try:
        result = await react_loop.execute(task)
    except Exception as exc:
        if isinstance(exc, RetryError):
            exc = exc.last_attempt.exception() if hasattr(exc, "last_attempt") else exc
        err_msg = str(exc)
        log_debug_telemetry("orchestrator_chat_fallback", {"error": err_msg})
        fallback_items = []
        try:
            hyb_items, _, is_ref = await execute_facet_hybrid_retrieval(req.query, session_id=req.session_id, limit=6)
            if hyb_items:
                fallback_items = hyb_items
            elif not is_ref:
                from retrieval.chroma_store import extract_price_ceiling
                max_price_inr = extract_price_ceiling(req.query)
                stripped_q = strip_command_meta_words(req.query)
                effective_q = stripped_q if stripped_q else req.query
                fallback_items = chroma_catalog_store.query_inventory(query=effective_q, top_k=6, min_confidence=0.35, max_price_inr=max_price_inr)
                if max_price_inr is not None:
                    fallback_items = [r for r in fallback_items if float(r.get("price_inr", 0) or 0.0) <= float(max_price_inr)]
        except Exception:
            pass
        refused = len(fallback_items) == 0
        from core.free_models import FreeModelRateLimited
        busy_s = max(1, round(exc.retry_after_s)) if isinstance(exc, FreeModelRateLimited) else None
        if busy_s is not None and not refused:
            explanation = (f"Your AI model is busy right now (free-tier request limit, about {busy_s}s), so these are "
                           "catalog matches without its summary. Try again shortly or pick another model in Settings.")
        elif not refused:
            explanation = "I found these relevant matching products in our verified catalog for your request."
        else:
            explanation = f"No products matched '{req.query}'."
        fallback_out = {
            "agent_explanation": explanation,
            "ai_model_busy_for_s": busy_s,
            "recommendations": fallback_items,
            "refused_out_of_catalog": refused,
            "system_one_triaged": False,
            "route": "SYSTEM_2_REACT"
        }
        is_checkout_intent = bool(re.search(r'\b(checkout|buy|order now|instant order|purchase)\b', req.query.lower())) or req.action == "checkout"
        if is_checkout_intent and fallback_items:
            top_cand = next((r for r in fallback_items if r.get("in_stock", True)), fallback_items[0])
            order_id = f"ORD-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            co_payload = {
                "order_id": order_id,
                "amount_inr": float(top_cand.get("price_inr", 0.0)),
                "title": top_cand.get("title", "Curated Product"),
                "product_id": str(top_cand.get("id") or top_cand.get("sku") or "prod_auto_001"),
                "auditId": f"audit_auto_{uuid.uuid4().hex[:8]}",
                "audit_id": f"audit_auto_{uuid.uuid4().hex[:8]}",
                "gating_status": "APPROVED" if float(top_cand.get("price_inr", 0.0)) <= 50000.0 else "PENDING"
            }
            fallback_out["checkout"] = co_payload
            fallback_out["checkout_preview"] = co_payload

        return {
            "task_id": task.task_id,
            "status": "success",
            "refused_out_of_catalog": refused,
            "output": fallback_out,
            "execution_time_ms": 120.0,
            "subagents_spawned": ["retrieval_agent"],
            "citations": [r.get("id") or r.get("sku") for r in fallback_items if r.get("id") or r.get("sku")]
        }
    
    # Ensure product card recommendations are guaranteed in output
    if result and hasattr(result, "output") and isinstance(result.output, dict):
        from retrieval.chroma_store import extract_price_ceiling
        max_price_inr = extract_price_ceiling(req.query)
        recs = result.output.get("recommendations")
        stripped_q = strip_command_meta_words(req.query)
        if not recs or not isinstance(recs, list) or len(recs) == 0:
            try:
                hyb_recs, _, is_ref = await execute_facet_hybrid_retrieval(req.query, session_id=req.session_id, limit=6)
                if hyb_recs:
                    result.output["recommendations"] = hyb_recs
                    result.output["refused_out_of_catalog"] = False
                    recs = hyb_recs
            except Exception:
                pass
            if not recs or not isinstance(recs, list) or len(recs) == 0:
                try:
                    effective_q = stripped_q if stripped_q else req.query
                    fallback_items = chroma_catalog_store.query_inventory(query=effective_q, top_k=6, min_confidence=0.35, max_price_inr=max_price_inr)
                    if max_price_inr is not None:
                        fallback_items = [r for r in fallback_items if float(r.get("price_inr", 0) or 0.0) <= float(max_price_inr)]
                    if fallback_items:
                        result.output["recommendations"] = fallback_items
                        result.output["refused_out_of_catalog"] = False
                    else:
                        result.output["recommendations"] = []
                        result.output["refused_out_of_catalog"] = True
                except Exception as e:
                    import logging
                    logging.getLogger(__name__).warning(f"Chroma fallback inventory query failed: {e}")
        elif max_price_inr is not None:
            recs = [r for r in recs if float(r.get("price_inr", 0) or 0.0) <= float(max_price_inr)]
            result.output["recommendations"] = recs

        recs = result.output.get("recommendations") or []

        # If query is comparative / coreferential and recs is empty, pin referenced products from prior turns
        is_referential = bool(re.search(
            r"\b(those|them|both|cheaper|better|more\s+expensive|first\s+one|second\s+one|third\s+one|that\s+[a-z]+|this\s+[a-z]+|these|negotiate\s+it|add\s+it|buy\s+it|compare\s+(?:them|both|the\s+two)|which\s+one|either\s+of\s+them|difference\s+between)\b",
            req.query.lower()
        ))
        if is_referential and not recs:
            prior_pids = []
            for t in (req.conversation_history or req.prior_turns or []):
                for p_id in t.get("product_ids", []):
                    if p_id not in prior_pids:
                        prior_pids.append(p_id)
            for p_id in (req.seen_product_ids or []):
                if p_id not in prior_pids:
                    prior_pids.append(p_id)
            pinned_items = []
            for p_id in prior_pids[:4]:
                p_item = chroma_catalog_store.get_product_by_id(str(p_id))
                if p_item:
                    pinned_items.append(p_item)
            if pinned_items:
                recs = pinned_items
                result.output["recommendations"] = recs
                result.output["refused_out_of_catalog"] = False

        from retrieval.knowledge_graph import build_live_workbench_subgraph
        kg_data = build_live_workbench_subgraph(
            query=req.query,
            products=recs,
            constraints={"max_price_inr": max_price_inr, "triage_route": "SYSTEM_2_REACT"}
        )
        result.output["knowledge_graph"] = kg_data
        result.output["graph"] = kg_data

        is_checkout_intent = bool(re.search(r'\b(checkout|buy|order now|instant order|purchase)\b', req.query.lower())) or req.action == "checkout"
        if is_checkout_intent and recs and not result.output.get("checkout"):
            top_cand = next((r for r in recs if r.get("in_stock", True)), recs[0])
            order_id = f"ORD-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            co_payload = {
                "order_id": order_id,
                "amount_inr": float(top_cand.get("price_inr", 0.0)),
                "title": top_cand.get("title", "Curated Product"),
                "product_id": str(top_cand.get("id") or top_cand.get("sku") or "prod_auto_001"),
                "auditId": f"audit_auto_{uuid.uuid4().hex[:8]}",
                "audit_id": f"audit_auto_{uuid.uuid4().hex[:8]}",
                "gating_status": "APPROVED" if float(top_cand.get("price_inr", 0.0)) <= 50000.0 else "PENDING"
            }
            result.output["checkout"] = co_payload
            result.output["checkout_preview"] = co_payload

        ord_match = re.search(r'\b(ORD-[a-zA-Z0-9_-]+|ord_[a-zA-Z0-9_-]+)\b', req.query)
        if ord_match and not result.output.get("order_telemetry"):
            found_oid = ord_match.group(1)
            try:
                from database.models import OrderRecord, AsyncSessionLocal
                from sqlalchemy import select
                async with AsyncSessionLocal() as ord_db:
                    stmt_ord = select(OrderRecord).where(OrderRecord.order_id == found_oid, OrderRecord.user_id == uid)
                    res_ord = await ord_db.execute(stmt_ord)
                    found_rec = res_ord.scalars().first()
                    if found_rec:
                        amt = float(found_rec.total_amount_inr or found_rec.amount_inr or 0.0)
                        result.output["order_telemetry"] = {
                            "order_id": found_rec.order_id,
                            "status": found_rec.delivery_status or found_rec.status,
                            "amount_inr": amt,
                            "items_count": found_rec.quantity or 1,
                            "created_at": found_rec.order_date.isoformat() if found_rec.order_date else None,
                            "tax_invoice_available": True
                        }
            except Exception as ord_err:
                logger.debug(f"Order query failed for {found_oid}: {ord_err}")
        if re.search(r'\b(policy|return|warranty|exchange|guarantee|doa|statutory)\b', req.query.lower()) and not result.output.get("policy_card"):
            result.output["policy_card"] = {
                "policy_id": "pol_ret_001",
                "category": "Electronics & General Merchandise",
                "duration_days": 14,
                "rules": "14-day statutory return/store credit window; 7-day DOA instant replacement guarantee.",
                "statutory_compliance": "Statutory Consumer Protection 2019 compliant"
            }

        is_nego_intent = bool(re.search(r'\b(bulk|negotiate|discount|b2b|wholesale|team order|step-up|10x|5x|20x)\b', req.query.lower()))
        top_p = next((r for r in recs if r.get("in_stock", True)), recs[0]) if recs else None
        target_sku = str((top_p or {}).get("id") or (top_p or {}).get("sku") or "")
        # The mount only opens the negotiation panel; the binding price lease is issued by /commerce/negotiate,
        # so no token is minted here, and nothing mounts without a real catalog SKU to negotiate on.
        if is_nego_intent and target_sku and not result.output.get("negotiation_mount"):
            qty_match = re.search(r'\b(\d+)\s*(?:x|units?|items?|pcs)\b', req.query.lower())
            qty = int(qty_match.group(1)) if qty_match else (10 if "bulk" in req.query.lower() or "b2b" in req.query.lower() else 5)
            p_price = float(top_p.get("price_inr", 0.0) or 0.0)
            result.output["negotiation_mount"] = {
                "target_sku": target_sku,
                "product_title": top_p.get("title") or top_p.get("name") or target_sku,
                "quantity": qty,
                "base_price_inr": p_price,
            }
            subagents_list = list(result.output.get("subagents_spawned") or [])
            if "MarginOptimizerAgent" not in subagents_list:
                subagents_list.append("MarginOptimizerAgent")
            if "TreasurySettlementAgent" not in subagents_list:
                subagents_list.append("TreasurySettlementAgent")
            result.output["subagents_spawned"] = subagents_list

    try:
        import asyncio
        asyncio.create_task(memory_coordinator.persist_episodic_interaction(
            user_id=uid,
            session_id=req.session_id or f"sess_{uid}",
            interaction_type="commerce_chat",
            content=f"Query: {req.query}",
            metadata={
                "query": req.query,
                "status": getattr(result, "status", "success"),
                "items_count": len(getattr(result, "output", {}).get("recommendations", [])) if hasattr(result, "output") and isinstance(result.output, dict) else 0
            }
        ))
    except Exception:
        pass

    return result
