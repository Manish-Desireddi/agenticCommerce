"""
core/mcp_server.py

Pillar 3: Standards-Compliant Model Context Protocol (MCP) JSON-RPC 2.0 Server.
Implements tool discovery (tools/list), tool invocation (tools/call),
prompt template discovery (prompts/list, prompts/get), and resource inspection
(resources/list, resources/read).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)

# Standard JSON-RPC 2.0 Error Codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


@dataclass
class ToolSpec:
    """
    Declarative typed specification for specialist agent capabilities in the cognitive loop.
    Enforces contract validation via JSON Schema for inputs, outputs, and preconditions.
    """
    name: str
    description: str
    input_schema: Dict[str, Any]
    output_schema: Dict[str, Any]
    preconditions: List[str] = field(default_factory=list)

    def to_mcp_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "outputSchema": self.output_schema,
            "preconditions": self.preconditions,
        }


CORE_TOOL_SPECS: List[ToolSpec] = [
    ToolSpec(
        name="catalog_discovery",
        description="Dynamic hybrid pgvector + FTS search across verified merchant catalog with spec filtering.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Shopper intent or search keywords"},
                "category": {"type": "string", "description": "Optional category filter"},
                "max_price_inr": {"type": "number", "description": "Upper budget ceiling in INR"},
                "limit": {"type": "integer", "description": "Maximum number of candidate SKUs to return", "default": 10}
            },
            "required": ["query"]
        },
        output_schema={
            "type": "object",
            "properties": {
                "items": {"type": "array", "description": "Ranked product records with similarity scores"},
                "total_matches": {"type": "integer", "description": "Total count of matching products"}
            },
            "required": ["items"]
        },
        preconditions=[
            "query must be a non-empty string",
            "max_price_inr must be positive when provided"
        ]
    ),
    ToolSpec(
        name="reservation_pricing",
        description="Declares the negotiable corridor for a SKU. Reservation floor and unit cost are confidential and are never returned to callers.",
        input_schema={
            "type": "object",
            "properties": {
                "product_id": {"type": "string", "description": "Target product identifier"},
                "mrp_inr": {"type": "number", "description": "Retail MRP in INR"},
                "category": {"type": "string", "description": "Product category"},
                "stock_quantity": {"type": "integer", "description": "Current on-hand inventory count"},
                "loyalty_tier": {"type": "string", "enum": ["PLATINUM", "GOLD", "SILVER", "BRONZE"]},
                "units": {"type": "integer", "description": "Requested purchase quantity", "default": 1}
            },
            "required": ["product_id", "mrp_inr", "category"]
        },
        output_schema={
            "type": "object",
            "properties": {
                "negotiable": {"type": "boolean"},
                "max_discount_pct": {"type": "number"},
                "gst_itc_rate": {"type": "number"},
                "step_up_qty": {"type": "integer"}
            },
            "required": ["negotiable", "max_discount_pct"]
        },
        preconditions=[
            "product_id must exist in verified catalog",
            "mrp_inr must be >= 1000.0 for autonomous negotiation",
            "units must be >= 1"
        ]
    ),
    ToolSpec(
        name="policy_checker",
        description="Query post-purchase resolution and return policies against statutory anchors and episodic trust.",
        input_schema={
            "type": "object",
            "properties": {
                "claim_reason": {"type": "string", "description": "Customer stated claim reason"},
                "item_category": {"type": "string", "description": "Authoritative product category"},
                "days_since_delivery": {"type": "integer", "description": "Days elapsed since verified delivery"},
                "condition_opened": {"type": "boolean", "description": "Whether package seal was opened"},
                "episodic_trust_score": {"type": "number", "description": "User trust score (0.0 - 1.0)", "default": 1.0}
            },
            "required": ["claim_reason", "days_since_delivery"]
        },
        output_schema={
            "type": "object",
            "properties": {
                "matched_policy_id": {"type": "string"},
                "statutory_window_status": {"type": "string"},
                "eligible_remedies": {"type": "array"},
                "is_grace_eligible": {"type": "boolean"}
            },
            "required": ["matched_policy_id", "eligible_remedies"]
        },
        preconditions=[
            "claim_reason must be non-empty",
            "days_since_delivery must be non-negative"
        ]
    ),
    ToolSpec(
        name="tranche_engine",
        description="Formulates 3-tranche milestone escrow split schedule and recurring standing mandate.",
        input_schema={
            "type": "object",
            "properties": {
                "total_amount_inr": {"type": "number", "description": "Total order or bundle value in INR"},
                "installments": {"type": "integer", "description": "Number of milestone tranches", "default": 3}
            },
            "required": ["total_amount_inr"]
        },
        output_schema={
            "type": "object",
            "properties": {
                "downpayment_day0_inr": {"type": "number"},
                "milestone_day15_inr": {"type": "number"},
                "milestone_day30_inr": {"type": "number"},
                "mandate_schedule": {"type": "array"}
            },
            "required": ["downpayment_day0_inr", "milestone_day15_inr", "milestone_day30_inr"]
        },
        preconditions=[
            "total_amount_inr must be >= 1000.0"
        ]
    ),
    ToolSpec(
        name="risk_evaluator",
        description="Assesses transaction velocity, fraud indicators, and domain coherence before committing state.",
        input_schema={
            "type": "object",
            "properties": {
                "amount_inr": {"type": "number"},
                "return_ratio": {"type": "number"},
                "claim_text": {"type": "string"}
            },
            "required": ["amount_inr"]
        },
        output_schema={
            "type": "object",
            "properties": {
                "fraud_score": {"type": "number"},
                "risk_tier": {"type": "string"},
                "step_up_auth_required": {"type": "boolean"},
                "scam_flagged": {"type": "boolean"}
            },
            "required": ["fraud_score", "risk_tier"]
        },
        preconditions=[
            "amount_inr must be >= 0.0"
        ]
    ),
    ToolSpec(
        name="knowledge_graph_lookup",
        description="Traverses 4-hop Knowledge Graph for entity relations, bundles, and technical compatibility.",
        input_schema={
            "type": "object",
            "properties": {
                "entity_name": {"type": "string", "description": "Root query or SKU title"},
                "hops": {"type": "integer", "description": "Graph traversal depth", "default": 3}
            },
            "required": ["entity_name"]
        },
        output_schema={
            "type": "object",
            "properties": {
                "nodes": {"type": "array"},
                "edges": {"type": "array"},
                "compatible_accessories": {"type": "array"}
            },
            "required": ["nodes", "edges"]
        },
        preconditions=[
            "entity_name must be non-empty",
            "hops must be between 1 and 4"
        ]
    )
]


class MCPServer:
    """
    Standard JSON-RPC 2.0 MCP Server exposing Agentic Commerce capabilities.
    """

    def __init__(self):
        self.server_info = {
            "name": "agentic-commerce-mcp",
            "version": "1.0.0",
            "protocolVersion": "2024-11-05"
        }
        self.prompts = {
            "post_purchase_resolution": {
                "name": "post_purchase_resolution",
                "title": "Post-Purchase Resolution & Claim Evaluation",
                "description": "Evaluates customer claim against grounded merchant policies, computes financial depreciation, restocking fees, and bonus store credit.",
                "arguments": [
                    {"name": "order_id", "description": "Target order ID", "required": True},
                    {"name": "claim_reason", "description": "Customer stated claim reason", "required": True},
                    {"name": "days_since_delivery", "description": "Days since delivery", "required": True}
                ]
            },
            "dynamic_price_negotiation": {
                "name": "dynamic_price_negotiation",
                "title": "Dynamic Price Negotiation Prompt",
                "description": "Conducts multi-turn autonomous margin-preserving discount negotiation based on customer loyalty tier and inventory velocity.",
                "arguments": [
                    {"name": "product_id", "description": "Target product SKU or ID", "required": True},
                    {"name": "offered_price_inr", "description": "Customer proposed price", "required": True}
                ]
            },
            "intent_triage": {
                "name": "intent_triage",
                "title": "Sub-20ms System-1 Intent Triage",
                "description": "Classifies incoming shopper utterance into catalog search, checkout, dispute, or negotiation.",
                "arguments": [
                    {"name": "query", "description": "Raw shopper message", "required": True}
                ]
            }
        }
        self.resources = {
            "commerce://catalog": {
                "uri": "commerce://catalog",
                "name": "Product Catalog Registry",
                "mimeType": "application/json",
                "description": "Snapshot of live catalog items, categories, and stock availability."
            },
            "commerce://policies": {
                "uri": "commerce://policies",
                "name": "Merchant Policy Ruleset",
                "mimeType": "application/json",
                "description": "Vector-grounded return, DOA, liquid damage, and warranty policy guidelines."
            }
        }

    # Aliases kept registered for backward compatibility but never advertised to the model.
    _HIDDEN_ALIASES = frozenset({"vector_search", "graph_traversal"})

    @staticmethod
    def _registry_tool_dicts() -> List[Dict[str, Any]]:
        from agents.tools import unified_tool_registry
        out = []
        for sc in unified_tool_registry.get_all_schemas():
            params = dict(sc.get("parameters") or {"type": "object", "properties": {}})
            params.setdefault("type", "object")
            params.setdefault("properties", {})
            params["required"] = list(sc.get("required") or [])
            out.append({
                "name": sc["name"],
                "description": sc.get("description", ""),
                "inputSchema": params,
                "outputSchema": {"type": "object", "properties": {"data": {}, "metadata": {"type": "object"}, "error_state": {"type": "object"}}},
                "preconditions": [],
            })
        return out

    def _get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Declared ToolSpecs merged with every tool registered in the unified registry (real names)."""
        tool_map: Dict[str, Dict[str, Any]] = {}
        for spec in CORE_TOOL_SPECS:
            tool_map[spec.name] = spec.to_mcp_dict()
        try:
            for t in self._registry_tool_dicts():
                tool_map.setdefault(t["name"], t)
        except Exception as e:
            logger.warning(f"Failed to fetch tool schemas from registry: {e}")
        return list(tool_map.values())

    def executable_tool_schemas(self) -> List[Dict[str, Any]]:
        """Only tools that have a registered handler, minus compatibility aliases. This is the tool list
        a model may plan with: declaration-only specs are never advertised as callable."""
        return [t for t in self._registry_tool_dicts() if t["name"] not in self._HIDDEN_ALIASES]

    async def handle_request(self, payload: Dict[str, Any], caller_context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Process incoming raw JSON-RPC 2.0 request with tenant caller context binding."""
        # 1. Validation of JSON-RPC 2.0 Envelope
        if not isinstance(payload, dict):
            return self._error_response(None, PARSE_ERROR, "Invalid JSON payload.")

        req_id = payload.get("id")
        if payload.get("jsonrpc") != "2.0":
            return self._error_response(req_id, INVALID_REQUEST, "Invalid Request: 'jsonrpc' must be '2.0'.")

        method = payload.get("method")
        if not method or not isinstance(method, str):
            return self._error_response(req_id, INVALID_REQUEST, "Invalid Request: 'method' must be a non-empty string.")

        params = payload.get("params", {})
        if not isinstance(params, dict):
            return self._error_response(req_id, INVALID_PARAMS, "Invalid params: must be a JSON object.")

        # 2. Method Dispatching
        try:
            if method == "initialize":
                return self._success_response(req_id, {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "prompts": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False}
                    },
                    "serverInfo": self.server_info
                })

            elif method == "tools/list":
                tools = self._get_tool_schemas()
                return self._success_response(req_id, {"tools": tools})

            elif method == "tools/call":
                return await self._execute_tool(req_id, params, caller_context=caller_context)

            elif method == "prompts/list":
                return self._success_response(req_id, {"prompts": list(self.prompts.values())})

            elif method == "prompts/get":
                prompt_name = params.get("name")
                if not prompt_name or prompt_name not in self.prompts:
                    return self._error_response(req_id, INVALID_PARAMS, f"Prompt '{prompt_name}' not found.")
                return self._success_response(req_id, self.prompts[prompt_name])

            elif method == "resources/list":
                return self._success_response(req_id, {"resources": list(self.resources.values())})

            elif method == "resources/read":
                uri = params.get("uri")
                base_uri = uri.split("?")[0] if uri else ""
                if not base_uri or base_uri not in self.resources:
                    return self._error_response(req_id, INVALID_PARAMS, f"Resource URI '{uri}' not found.")
                content = await self._read_resource(uri, caller_context=caller_context)
                return self._success_response(req_id, {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": self.resources[base_uri]["mimeType"],
                            "text": content
                        }
                    ]
                })

            else:
                return self._error_response(req_id, METHOD_NOT_FOUND, f"Method '{method}' is not supported by MCP server.")

        except Exception as e:
            logger.error(f"Internal error executing MCP method '{method}': {e}", exc_info=True)
            return self._error_response(req_id, INTERNAL_ERROR, "Sanitized operational error during MCP request handling.")

    async def _execute_tool(self, req_id: Any, params: Dict[str, Any], caller_context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Execute a discovered tool through the unified registry bound to caller tenant context."""
        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        if not tool_name:
            return self._error_response(req_id, INVALID_PARAMS, "Missing 'name' parameter for tool execution.")

        try:
            from agents.tools import unified_tool_registry
            tool_func = unified_tool_registry.get_tool(tool_name)
            if not tool_func:
                return self._error_response(req_id, INVALID_PARAMS, f"Tool '{tool_name}' is not registered.")

            if not caller_context or not (caller_context.get("user_id") or caller_context.get("sub")):
                raise PermissionError("Unauthenticated: Verified caller identity is required for tool execution.")

            # Unconditionally overwrite identity fields from authenticated caller_context
            verified_uid = caller_context.get("user_id") or caller_context.get("sub")
            verified_email = caller_context.get("email")
            verified_phone = caller_context.get("phone")

            arguments["caller_context"] = caller_context
            arguments["user_id"] = verified_uid
            arguments["customer_id"] = verified_uid
            arguments["email"] = verified_email
            arguments["customer_email"] = verified_email
            arguments["phone"] = verified_phone
            arguments["customer_phone"] = verified_phone

            import inspect
            if inspect.iscoroutinefunction(tool_func):
                result = await tool_func(**arguments)
            else:
                result = tool_func(**arguments)

            content_text = json.dumps(result, default=str) if isinstance(result, (dict, list)) else str(result)
            return self._success_response(req_id, {
                "content": [
                    {
                        "type": "text",
                        "text": content_text
                    }
                ],
                "isError": False
            })
        except PermissionError as pe:
            logger.warning("MCP tool execution permission denied: %s", pe)
            err_envelope = {
                "error_code": "PERMISSION_DENIED",
                "message": "Sanitized operational error: Verified caller identity required.",
                "retryable": False
            }
            return self._success_response(req_id, {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(err_envelope)
                    }
                ],
                "isError": True
            })
        except Exception as err:
            logger.error("Internal MCP tool execution error: %s", err, exc_info=True)
            err_envelope = {
                "error_code": "TOOL_EXECUTION_ERROR",
                "message": "Sanitized operational error during tool execution.",
                "retryable": False
            }
            return self._success_response(req_id, {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(err_envelope)
                    }
                ],
                "isError": True
            })

    async def _read_resource(self, uri: str, caller_context: Optional[Dict[str, Any]] = None) -> str:
        """Fetch live resource contents with parameter parsing and non-blocking async queries."""
        from urllib.parse import urlparse, parse_qs
        parsed = urlparse(uri)
        base_uri = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        params = parse_qs(parsed.query)

        if base_uri == "commerce://catalog":
            try:
                from database.models import AsyncSessionLocal, ProductRecord
                from sqlalchemy import select, func

                category = params.get("category", [None])[0]
                search_query = params.get("query", [None])[0]
                limit = min(int(params.get("limit", [50])[0]), 200)
                offset = max(int(params.get("offset", [0])[0]), 0)

                async with AsyncSessionLocal() as db:
                    try:
                        from sqlalchemy import text
                        where_clauses = []
                        q_params: Dict[str, Any] = {"limit": limit, "offset": offset}
                        if category:
                            where_clauses.append("lower(category) = lower(:cat)")
                            q_params["cat"] = category.strip()
                        if search_query:
                            where_clauses.append("(search_vector @@ plainto_tsquery('english', :sq) OR title % :sq OR title ILIKE '%' || :sq || '%')")
                            q_params["sq"] = search_query.strip()
                        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
                        cnt_res = await db.execute(text(f"SELECT count(1) FROM public.products {where_sql}"), q_params)
                        total_count = cnt_res.scalar() or 0
                        data_res = await db.execute(text(f"SELECT id, title, category, price_inr, in_stock, stock_quantity FROM public.products {where_sql} ORDER BY in_stock DESC, id ASC LIMIT :limit OFFSET :offset"), q_params)
                        rows = data_res.fetchall()
                        products_data = [
                            {
                                "id": r[0],
                                "title": r[1],
                                "category": r[2],
                                "price_inr": float(r[3]),
                                "in_stock": bool(r[4]),
                                "stock_quantity": int(r[5] if r[5] is not None else 15)
                            }
                            for r in rows
                        ]
                    except Exception:
                        count_stmt = select(func.count(ProductRecord.id))
                        query_stmt = select(ProductRecord)

                        if category:
                            count_stmt = count_stmt.where(ProductRecord.category.ilike(f"%{category}%"))
                            query_stmt = query_stmt.where(ProductRecord.category.ilike(f"%{category}%"))

                        if search_query:
                            count_stmt = count_stmt.where(ProductRecord.title.ilike(f"%{search_query}%"))
                            query_stmt = query_stmt.where(ProductRecord.title.ilike(f"%{search_query}%"))

                        total_count = await db.scalar(count_stmt) or 0
                        query_stmt = query_stmt.order_by(ProductRecord.id).offset(offset).limit(limit)
                        result = await db.execute(query_stmt)
                        products = result.scalars().all()
                        products_data = [
                            {
                                "id": p.id,
                                "title": p.title,
                                "category": p.category,
                                "price_inr": p.price_inr,
                                "in_stock": p.in_stock,
                                "stock_quantity": getattr(p, "stock_quantity", 15)
                            }
                            for p in products
                        ]

                    summary = {
                        "total": int(total_count),
                        "offset": offset,
                        "limit": limit,
                        "products": products_data
                    }
                    return json.dumps(summary, indent=2)
            except Exception as e:
                logger.error(f"Failed to retrieve catalog products asynchronously: {e}")
                return json.dumps({"error": f"Failed to retrieve catalog products from database: {str(e)}"})

        elif base_uri == "commerce://policies":
            try:
                from retrieval.policy_store import policy_vector_store
                return json.dumps(policy_vector_store.get_all_policies(), indent=2)
            except Exception as e:
                return json.dumps({"error": f"Failed to retrieve merchant policies: {str(e)}"})

        return "{}"

    @staticmethod
    def _success_response(req_id: Any, result: Any) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": result
        }

    @staticmethod
    def _error_response(req_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {
                "code": code,
                "message": message
            }
        }


# Global singleton instance
mcp_server = MCPServer()
