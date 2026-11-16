import os
import sys
import time
import json
import uuid
import logging
import asyncio
import tempfile
from typing import Callable, Dict, Any, List
from pydantic import BaseModel
from core.config import settings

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
# Tool Implementations
# ==========================================

from retrieval.chroma_store import chroma_catalog_store
from retrieval.knowledge_graph import knowledge_graph
from retrieval.pipeline import advanced_rag_pipeline
from services.transaction_gating import transaction_gating
from agents.checkout_tools import checkout_tool


async def call_mcp_tool(tool_name: str, arguments: dict):
    """Direct in-process execution boundary replacing subprocess-based MCP transport for zero-memory overhead."""
    if tool_name == "search_catalog":
        query = arguments.get("query", "")
        top_k = arguments.get("top_k", 6)
        return await advanced_rag_pipeline.execute_advanced_retrieval(original_query=query, top_k=top_k)

    elif tool_name in ("crosssell_fetch", "graph_traversal"):
        product_id = arguments.get("product_id", "")
        rels = knowledge_graph.find_frequently_bought_together(product_id, top_k=3)
        bundles = []
        for r in rels:
            pid = r.get("id") if isinstance(r, dict) else r
            if pid:
                p = chroma_catalog_store.get_product_by_id(pid)
                if p:
                    bundles.append(p)
        return bundles

    elif tool_name == "fraud_gating":
        amount_inr = float(arguments.get("amount_inr", 0.0))
        product_id = arguments.get("product_id", "unknown")
        query = arguments.get("query", "")
        gate_result = transaction_gating.evaluate_checkout_intent(
            amount_inr=amount_inr,
            product_id=product_id,
            user_intent=query
        )
        return {
            "gate_decision": "APPROVED" if gate_result.get("approved") else "REJECTED",
            "summary": f"Transaction gating evaluated: {gate_result.get('reason', 'Approved')}"
        }

    elif tool_name == "agentic_checkout":
        caller_ctx = arguments.get("caller_context") or {}
        user_id = caller_ctx.get("user_id") or caller_ctx.get("sub") or arguments.get("user_id")
        email = caller_ctx.get("email") or arguments.get("email")
        phone = caller_ctx.get("phone") or arguments.get("phone")
        if not user_id or not email:
            raise PermissionError("Unauthenticated: Verified caller identity (user_id, email) is required for agentic checkout.")

        product_id = arguments.get("product_id", "")
        query = arguments.get("query", "Autonomous purchase")
        session_id = arguments.get("session_id")
        res = checkout_tool.execute_bounded_checkout(
            product_id=product_id,
            user_intent=query,
            customer_email=email,
            customer_phone=phone,
            session_id=session_id,
            user_id=user_id,
        )
        return {
            "order": res,
            "summary": f"Checkout executed with status: {res.get('status', res.get('checkout_status', 'Unknown'))}"
        }

    return None


async def rag_search_tool(**kwargs):
    query = kwargs.get("query", "")
    return await call_mcp_tool("search_catalog", {"query": query, "top_k": 6})

async def crosssell_fetch_tool(**kwargs):
    product_id = kwargs.get("product_id", "")
    return await call_mcp_tool("crosssell_fetch", {"product_id": product_id})

async def fraud_gating_tool(**kwargs):
    amount_inr = kwargs.get("amount_inr", 0.0)
    query = kwargs.get("query", "")
    product_id = kwargs.get("product_id", "unknown")
    return await call_mcp_tool("fraud_gating", {"amount_inr": amount_inr, "product_id": product_id, "query": query})

async def agentic_checkout_tool(**kwargs):
    caller_ctx = kwargs.get("caller_context") or kwargs.get("claims") or kwargs.get("authenticated_claims") or {}
    user_id = caller_ctx.get("user_id") or caller_ctx.get("sub")
    email = caller_ctx.get("email")
    phone = caller_ctx.get("phone")
    if not user_id or not email:
        raise PermissionError("Unauthenticated: Verified caller identity (user_id, email) is required for agentic checkout.")

    product_id = kwargs.get("product_id")
    query = kwargs.get("query", "Autonomous purchase")
    session_id = kwargs.get("session_id")
    return await call_mcp_tool("agentic_checkout", {
        "product_id": product_id,
        "query": query,
        "session_id": session_id,
        "caller_context": caller_ctx,
        "user_id": user_id,
        "email": email,
        "phone": phone,
    })


async def bundle_planner_tool(**kwargs):
    """LLM-planned, retrieval-grounded, compatibility-verified multi-slot bundle (or an explicit no-bundle result)."""
    query = kwargs.get("query")
    budget = kwargs.get("budget_inr")
    bundle = await knowledge_graph.adecompose_bundle_intent(
        query,
        float(budget) if budget else None,
        user_id=kwargs.get("user_id"),
    )
    return bundle or {"status": "no_verified_bundle", "reason": "No in-budget, compatible bundle was found for this goal."}


# Register tools
unified_tool_registry.register(
    "rag_search",
    "Searches the product catalog using dense vector embeddings via MCP.",
    rag_search_tool,
    {"type": "object", "properties": {"query": {"type": "string"}}},
    ["query"]
)
unified_tool_registry.register(
    "vector_search",
    "Searches the product catalog using dense vector embeddings via MCP.",
    rag_search_tool,
    {"type": "object", "properties": {"query": {"type": "string"}}},
    ["query"]
)
unified_tool_registry.register(
    "crosssell_fetch",
    "Queries the knowledge graph for frequently bought together bundles via MCP.",
    crosssell_fetch_tool,
    {"type": "object", "properties": {"product_id": {"type": "string"}}},
    ["product_id"]
)
unified_tool_registry.register(
    "graph_traversal",
    "Queries the knowledge graph for multi-hop graph relationships and frequently bought together bundles via MCP.",
    crosssell_fetch_tool,
    {"type": "object", "properties": {"product_id": {"type": "string"}, "query": {"type": "string"}}},
    []
)
unified_tool_registry.register(
    "fraud_gating",
    "Evaluates a transaction for fraud velocity and policy violations.",
    fraud_gating_tool,
    {"type": "object", "properties": {"amount_inr": {"type": "number", "minimum": 0}, "query": {"type": "string"}, "product_id": {"type": "string"}}},
    ["amount_inr", "product_id"]
)
unified_tool_registry.register(
    "agentic_checkout",
    "Executes an autonomous bounded checkout if gating permits.",
    agentic_checkout_tool,
    {
        "type": "object", 
        "properties": {
            "product_id": {"type": "string", "description": "Target product SKU or ID to purchase"}, 
            "query": {"type": "string", "description": "Customer purchase intent"}
        }
    },
    ["product_id"]
)
# Backwards compatibility alias
tool_registry = unified_tool_registry

async def execute_python_tool(code: str = "") -> Dict[str, Any]:
    """Permanently disabled for production security and RCE eradication."""
    return {"status": "failed", "error": "execute_python_tool is permanently disabled in production for security."}

from core.tool_spec import ToolSpec

def get_registered_tool_specs() -> List[ToolSpec]:
    """Exposes all registered tools as declarative ToolSpec instances for agent planning."""
    from core.intent_router import get_ecosystem_tool_specs
    return get_ecosystem_tool_specs()
unified_tool_registry.register(
    "bundle_planner",
    "Builds a compatible multi-item bundle for a setup goal (e.g. a desk, studio or kit) within an optional INR budget.",
    bundle_planner_tool,
    {"type": "object", "properties": {"query": {"type": "string", "description": "The setup goal"}, "budget_inr": {"type": "number", "minimum": 0}}},
    ["query"]
)
