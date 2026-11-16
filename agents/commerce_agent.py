import re
import time
from typing import Any, Dict, List, Optional
from agents.base import BaseAgent, AgentExecutionResult, AgentTask
from agents.checkout_tools import checkout_tool
from core.react_loop import react_loop, ReActUnavailableError
from core.telemetry import ExecutionTimer, log_debug_telemetry


def strip_command_meta_words(query: str) -> str:
    """Strips command, action, and budget meta-words so downstream retrieval targets authentic product keywords."""
    if not query:
        return ""
    q = str(query)
    q = re.sub(r'(?:₹|inr|rs\.?)\s*\d+(?:\.\d+)?\s*(?:k|thousand)?', ' ', q, flags=re.IGNORECASE)
    q = re.sub(r'\b\d+(?:\.\d+)?\s*(?:k|thousand)\b', ' ', q, flags=re.IGNORECASE)
    q = re.sub(r'\b\d{4,6}\b', ' ', q)
    q = re.sub(
        r'\b(autonomous|checkout|under|below|for|top[- ]rated|in[- ]stock|products?|items?|buy|order|purchase|instant|verified)\b',
        ' ',
        q,
        flags=re.IGNORECASE
    )
    q = re.sub(r'[^\w\s]', ' ', q)
    return " ".join(q.split()).strip()


def extract_price_ceiling(query: str) -> Optional[float]:
    """Extracts budget / price ceiling from natural queries (e.g. 'under ₹5k', 'below 5000', '<= 5000', 'less than 5k')."""
    if not query:
        return None
    q = str(query).lower().replace(",", "")
    patterns = [
        r'(?:under|below|less than|within|sub-?|<=|<|budget(?: of|:)?|max(?:imum)?)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\b',
        r'(?:₹|inr|rs\.?)\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\s*(?:or less|budget|max|ceiling|limit)\b',
        r'(?:price|cost)\s*(?:<=|<|under|below|max)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\b',
    ]
    for pat in patterns:
        m = re.search(pat, q)
        if m:
            val = float(m.group(1))
            unit = m.group(2)
            if unit in ("k", "thousand") or (val <= 100 and ("k" in m.group(0) or "thousand" in m.group(0))):
                val *= 1000.0
            return val
    return None


class CommerceAgent(BaseAgent):
    """Agentic Commerce Alpha Master Autonomous Commerce Agent driven by dynamic ReAct tool-calling swarms."""

    def __init__(self) -> None:
        super().__init__(name="agentic_commerce-alpha-commerce-agent", role="Self-Evolving Multi-Agent Orchestrator")

    async def execute(self, task: AgentTask) -> AgentExecutionResult:
        with ExecutionTimer(f"alpha_commerce_task_{task.task_id}"):
            start = time.perf_counter()
            instruction = task.instruction
            action_type = task.parameters.get("action", "assist")
            claims = task.parameters.get("claims") if isinstance(task.parameters.get("claims"), dict) else {}
            customer_email = claims.get("email") or task.parameters.get("email") or task.parameters.get("caller_email") or ""
            customer_phone = claims.get("phone") or task.parameters.get("phone") or ""
            
            # Step 1: Unified MCP-backed ReAct loop. If the model path is unavailable the deterministic
            # hybrid retrieval below (true computed scores) serves the request; nothing is fabricated.
            try:
                loop_res = await react_loop.execute(AgentTask(
                    task_id=task.task_id,
                    instruction=instruction,
                    parameters={**(task.parameters or {}), "action": action_type},
                ))
                swarm_res = loop_res.output if isinstance(loop_res.output, dict) else {}
            except ReActUnavailableError as unavailable:
                log_debug_telemetry("commerce_agent_react_unavailable", {"error_code": unavailable.error_code})
                swarm_res = {"recommendations": [], "agent_explanation": "", "subagents_spawned": []}
            recs = swarm_res.get("recommendations", [])
            checkout_data = swarm_res.get("checkout")

            # Hard budget bounds filter: strictly enforce <= price ceiling and >= min price prior to checkout & rendering
            from retrieval.chroma_store import extract_price_bounds
            min_bound, max_bound = extract_price_bounds(instruction)
            eff_max = max_bound or extract_price_ceiling(instruction) or task.parameters.get("max_price_inr")
            eff_min = min_bound or task.parameters.get("min_price_inr")
            if eff_max is not None:
                recs = [r for r in recs if float(r.get("price_inr", 0) or r.get("price", 0) or 0.0) <= float(eff_max)]
            if eff_min is not None:
                recs = [r for r in recs if float(r.get("price_inr", 0) or r.get("price", 0) or 0.0) >= float(eff_min)]

            # Step 1.2: Multi-Item Setup / Bundle Intent Decomposition & 4-Hop Compatibility Gating
            bundle_meta = None
            bundle_explanation = None
            from retrieval.bundle_planner import looks_like_multi_item_goal
            is_bundle_intent = action_type == "bundle" or looks_like_multi_item_goal(instruction)
            if is_bundle_intent:
                try:
                    from retrieval.knowledge_graph import knowledge_graph
                    bundle_data = await knowledge_graph.adecompose_bundle_intent(
                        instruction,
                        eff_max,
                        user_id=task.parameters.get("user_id"),
                        custom_api_key=task.parameters.get("openrouter_api_key"),
                    )
                    if bundle_data and bundle_data.get("items"):
                        bundle_meta = bundle_data
                        recs = bundle_data["items"]
                        savings = float(bundle_data.get("bundle_savings_inr") or 0.0)
                        compat = bundle_data.get("compatibility_summary")
                        bundle_explanation = (
                            f"{len(recs)}-item {bundle_data.get('bundle_name') or 'bundle'} "
                            f"for ₹{bundle_data.get('bundle_total_inr', 0):,.2f}"
                            + (f" (savings: ₹{savings:,.2f})" if savings > 0 else "")
                            + (f". Compatibility: {compat}." if compat else ".")
                        )
                except Exception as b_err:
                    log_debug_telemetry("commerce_agent_bundle_decompose_err", {"error": type(b_err).__name__})

            # Step 1.5: Facet-aware hybrid retrieval enrichment when recommendations are empty
            if not recs:
                try:
                    from api.v1.endpoints.commerce import execute_facet_hybrid_retrieval
                    session_id = task.parameters.get("session_id")
                    hybrid_recs, _, _ = await execute_facet_hybrid_retrieval(instruction, session_id=session_id, limit=6)
                    if hybrid_recs:
                        recs = hybrid_recs
                except Exception as pg_e:
                    log_debug_telemetry("commerce_agent_hybrid_retrieval_err", {"error": str(pg_e)})
            
            # Step 2: Strict Verified Checkout with Explicit User Confirmation & Zero Blind Auto-Exec
            confirmed_product_id = task.parameters.get("product_id") or task.parameters.get("confirmed_product_id")
            has_checkout_error = False
            checkout_error_msg: Optional[str] = None

            is_checkout_intent = action_type == "checkout" or any(w in instruction.lower() for w in ["checkout", "buy now", "purchase"])
            if is_checkout_intent:
                target_id = confirmed_product_id or (recs[0].get("id") if recs else None)
                if target_id and not customer_email:
                    has_checkout_error = True
                    checkout_error_msg = "Please sign in to complete checkout."
                    checkout_data = {
                        "status": "error",
                        "checkout_status": "FAILED",
                        "error": "Sign-in required",
                        "explanation": checkout_error_msg,
                        "gating_status": "AUTHENTICATION_REQUIRED"
                    }
                elif target_id:
                    try:
                        checkout_data = checkout_tool.execute_bounded_checkout(
                            product_id=target_id,
                            user_intent=instruction,
                            customer_email=customer_email,
                            customer_phone=customer_phone,
                            user_id=claims.get("user_id") or task.parameters.get("user_id")
                        )
                        if checkout_data.get("checkout_status") == "APPROVED_AND_READY":
                            checkout_data["gating_status"] = "APPROVED"
                    except Exception as e:
                        has_checkout_error = True
                        err_str = str(e).lower()
                        status_code = getattr(e, "status_code", None)
                        if status_code == 409 or any(k in err_str for k in ("stock", "out of stock", "inventory", "held by another", "reserved")):
                            checkout_error_msg = "This item is currently out of stock or reserved by another active checkout. Please try again shortly or select an available alternative."
                            err_title = "Item Out of Stock or Reserved"
                            gating_status = "OUT_OF_STOCK"
                        elif any(k in err_str for k in ("mandate", "limit", "cap", "gating", "step_up", "spend limit", "daily cap")):
                            checkout_error_msg = "This order exceeds your spend limit. Please approve step-up verification or adjust your spend mandate in your profile."
                            err_title = "Spend Limit Exceeded"
                            gating_status = "MANDATE_CAP_EXCEEDED"
                        else:
                            checkout_error_msg = "We encountered a temporary service issue while preparing your checkout. Please check your orders before retrying."
                            err_title = "Temporary Checkout Service Issue"
                            gating_status = "SERVICE_UNAVAILABLE"

                        checkout_data = {
                            "status": "error",
                            "checkout_status": "FAILED",
                            "error": err_title,
                            "explanation": checkout_error_msg,
                            "gating_status": gating_status
                        }

                    if checkout_data and checkout_data.get("status") == "blocked":
                        has_checkout_error = True
                        reason = checkout_data.get("reason", "")
                        if any(k in reason.lower() for k in ("mandate", "limit", "cap", "gating", "step_up")):
                            checkout_error_msg = "This order exceeds your spend limit. Please approve step-up verification or adjust your spend mandate in your profile."
                        else:
                            checkout_error_msg = f"Checkout blocked by policy: {reason}"
                        checkout_data["explanation"] = checkout_error_msg
                        checkout_data["checkout_status"] = "BLOCKED"
                        checkout_data["gating_status"] = "BLOCKED"
                else:
                    checkout_data = {
                        "status": "confirmation_required",
                        "requires_confirmation": True,
                        "prompt": "Please select and confirm your desired product to proceed with secure checkout.",
                        "candidate_products": [
                            {
                                "id": r.get("id"),
                                "title": r.get("title"),
                                "price_inr": r.get("price_inr") or r.get("price"),
                                "action": "CONFIRM_AND_PAY"
                            }
                            for r in recs[:3]
                        ],
                        "gating_status": "AWAITING_USER_CONFIRMATION"
                    }
            
            duration = (time.perf_counter() - start) * 1000.0
            
            output_payload = {
                "recommendations": recs,
                "agent_explanation": bundle_explanation or swarm_res.get("agent_explanation", ""),
                "model_profile": swarm_res.get("model_profile", ""),
                "subagents_spawned": swarm_res.get("subagents_spawned", []),
                "subagent_count": swarm_res.get("subagent_count", 0),
                "routing_strategy": "Multi-Hop Bundle Architect" if bundle_meta else swarm_res.get("routing_strategy", "Deterministic Hybrid Retrieval"),
                "gating_status": swarm_res.get("gating_status", "NOT_GATED"),
                "checkout": checkout_data,
                "action_executed": action_type,
                "bundle_composition": bundle_meta
            }

            execution_status = "error" if (has_checkout_error or (checkout_data and checkout_data.get("status") in ("circuit_break", "error"))) else "success"
            
            return AgentExecutionResult(
                task_id=task.task_id,
                status=execution_status,
                output=output_payload,
                latency_ms=round(duration, 2),
                telemetry={
                    "matches_found": len(recs),
                    "subagents_active": swarm_res.get("subagent_count", 0),
                    "execution_engine": "UnifiedMCPReActLoop",
                    "checkout_error": checkout_error_msg
                }
            )


commerce_agent = CommerceAgent()
