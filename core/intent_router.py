"""
core/intent_router.py

LLM-driven intent analysis engine replacing all hardcoded keyword routing.
Uses structured JSON output from the active LLM to classify user intent,
determine tool selection, and plan execution sequences.
"""

from __future__ import annotations

import functools
import json
import logging
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, AliasChoices

from core.llm_provider import llm_provider, parse_llm_json
from core.tool_spec import ToolSpec
from core.telemetry import log_debug_telemetry

logger = logging.getLogger(__name__)


class IntentAnalysis(BaseModel):
    """Structured output from LLM intent classification."""

    primary_intent: str = Field(
        description="Classified intent: product_search | checkout | return_claim | policy_query | "
                    "bundle_recommendation | audit_query | general_assist"
    )
    requires_graph_traversal: bool = Field(
        default=False,
        validation_alias=AliasChoices("requires_graph_traversal", "requires_crosssell_fetch"),
        description="Whether the query involves relational/bundle/cross-sell reasoning",
    )
    requires_gating_check: bool = Field(
        default=False,
        description="Whether a monetary transaction safety check is needed",
    )
    requires_checkout: bool = Field(
        default=False,
        description="Whether the user explicitly wants to complete a purchase",
    )
    retrieval_scope: str = Field(
        default="narrow",
        description="narrow (top 3 results) | broad (top 8 results)",
    )
    extracted_entities: Dict[str, Any] = Field(
        default_factory=dict,
        description="Parsed entities. MUST be a key-value dictionary (e.g., {\"item\": \"fan\", \"issue\": \"broken\"}), NOT a list.",
    )
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    reasoning: str = Field(default="", description="Brief chain-of-thought explanation")
    rewritten_query: str = Field(default="")
    planned_tools: List[str] = Field(
        default_factory=list,
        description="Ordered execution sequence of ecosystem tools needed to fulfill the intent"
    )


@functools.lru_cache(maxsize=1)
def _get_skills_content() -> str:
    try:
        with open("docs/skills.md", "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return "You are an intent classification engine. Analyze the user query."


class IntentRouter:
    """LLM-driven intent analysis replacing hardcoded keyword routing."""

    async def rewrite_query(self, query: str) -> str:
        """
        Lightweight query rewriting / normalization helper.
        Returns cleaned and normalized search query string.
        """
        if not query:
            return ""
        cleaned = " ".join(query.strip().split())
        return cleaned

    async def analyze_intent(
        self,
        query: str,
        available_tools: Optional[List[ToolSpec]] = None,
        custom_api_key: Optional[str] = None
    ) -> IntentAnalysis:
        """
        Fast-path deterministic intent triage (<1ms) followed by LLM-driven query optimization,
        classification, and tool sequence planning when queries are ambiguous or multi-intent.
        Returns structured IntentAnalysis with confidence score and planned tools.
        """
        # 1. Fast deterministic triage (<1ms) via SystemOneTriageRouter & high-confidence patterns
        from core.system_one_router import system_one_router, TriageRoute
        triage_dec = system_one_router.triage(query)
        q_lower = (query or "").lower().strip()

        claim_kw = {"return", "refund", "replace", "exchange", "damaged", "broken", "spoilt", "defective", "leaking", "warranty", "claim", "overheating"}
        disco_kw = {"buy", "purchase", "find", "search", "show", "price", "order", "catalog", "get", "recommend"}
        checkout_kw = {"checkout", "pay now", "buy now", "confirm order", "place order"}
        bundle_kw = {"bundle", "combo", "accessory", "accessories", "frequently bought"}

        is_greeting = triage_dec.route == TriageRoute.DIRECT_CACHE and "greeting_response" in (triage_dec.extracted_parameters or {})
        is_policy = (triage_dec.route == TriageRoute.DIRECT_CACHE and (triage_dec.extracted_parameters or {}).get("faq_type") == "policy") or "policy" in q_lower
        is_claim = any(k in q_lower for k in claim_kw) and not is_policy
        is_checkout = any(k in q_lower for k in checkout_kw)
        is_bundle = any(k in q_lower for k in bundle_kw)
        is_search = (any(k in q_lower for k in disco_kw) or triage_dec.suggested_tool == "fast_catalog_search") and not (is_policy or is_claim or is_checkout)
        is_order_track = triage_dec.suggested_tool == "query_orders"

        multi_intent_indicators = sum([is_claim, is_checkout, is_bundle, is_greeting, is_policy, is_order_track])

        parsed: Optional[Dict[str, Any]] = None

        if multi_intent_indicators <= 1:
            if is_greeting:
                parsed = {
                    "primary_intent": "general_assist",
                    "confidence": 1.0,
                    "extracted_entities": {},
                    "planned_tools": [],
                    "rewritten_query": query
                }
            elif is_policy:
                parsed = {
                    "primary_intent": "policy_query",
                    "confidence": 0.95,
                    "extracted_entities": {},
                    "planned_tools": ["policy_search"],
                    "rewritten_query": query
                }
            elif is_order_track:
                parsed = {
                    "primary_intent": "audit_query",
                    "confidence": 0.95,
                    "extracted_entities": triage_dec.extracted_parameters or {},
                    "planned_tools": ["query_orders"],
                    "rewritten_query": query
                }
            elif is_claim:
                parsed = {
                    "primary_intent": "return_claim",
                    "confidence": 0.95,
                    "extracted_entities": {"issue": "claim_evaluation"},
                    "planned_tools": ["fraud_gating"],
                    "rewritten_query": query
                }
            elif is_checkout:
                parsed = {
                    "primary_intent": "checkout",
                    "confidence": 0.95,
                    "extracted_entities": {},
                    "planned_tools": ["execute_checkout"],
                    "rewritten_query": query
                }
            elif is_bundle:
                parsed = {
                    "primary_intent": "bundle_recommendation",
                    "confidence": 0.92,
                    "extracted_entities": {},
                    "planned_tools": ["rag_search", "graph_traversal"],
                    "requires_graph_traversal": True,
                    "rewritten_query": query
                }
            elif is_search and triage_dec.confidence >= 0.85:
                parsed = {
                    "primary_intent": "product_search",
                    "confidence": triage_dec.confidence,
                    "extracted_entities": {},
                    "planned_tools": ["rag_search"],
                    "rewritten_query": query
                }

        # 2. Deliberative LLM tool sequence planning for ambiguous or multi-intent requests
        if not parsed:
            tools = available_tools or get_ecosystem_tool_specs()
            tool_descriptions = "\n".join(
                f"- {t.name}: {t.description} (category: {t.category}, produces: {t.produces})"
                for t in tools
            )

            import re
            skills_raw = _get_skills_content()
            skills_clean = re.sub(r"If you need to call a tool, you MUST wrap your JSON output inside a `<tool_call>` tag like this:\s*<tool_call>.*?</tool_call>", "", skills_raw, flags=re.DOTALL)
            skills_clean = re.sub(r"<tool_call>.*?</tool_call>", "", skills_clean, flags=re.DOTALL)
            skills_clean = re.sub(r"Do not use `<tool_call>` when providing the final answer\.", "", skills_clean)

            messages = [
                {
                    "role": "system",
                    "content": (
                        f"{skills_clean}\n\n"
                        "You are a single-pass query optimization, intent classification, and tool planning engine.\n"
                        f"Available ecosystem tools:\n{tool_descriptions}\n\n"
                        "CRITICAL INSTRUCTIONS:\n"
                        '1. "rewritten_query": Provide an optimized, information-dense search statement expanding colloquial or vague aspects.\n'
                        '2. "primary_intent": Classify into one of: product_search | checkout | return_claim | policy_query | bundle_recommendation | audit_query | general_assist.\n'
                        '3. "planned_tools": An ordered array of tool names from the available tools required to satisfy data dependencies and fulfill the request (e.g. ["rag_search", "fraud_gating"]).\n'
                        '4. "requires_graph_traversal": Boolean flag (true if query mentions bundles, accessories, cross-sell, or relational links).\n'
                        '5. "extracted_entities": MUST be a key-value dictionary (e.g., {"item": "fan", "issue": "broken"}), NOT a list.'
                    )
                },
                {
                    "role": "user",
                    "content": f"Analyze, optimize, and plan tools for this query: {query}"
                },
            ]

            try:
                response = await llm_provider.generate(
                    messages=messages,
                    response_format={"type": "json_object"},
                    temperature=0.1,
                    max_tokens=1000,
                    custom_api_key=custom_api_key
                )
                parsed = parse_llm_json(response.content)
            except Exception as gen_err:
                log_debug_telemetry("intent_llm_generation_error", {"error": str(gen_err)})

        if not parsed or not isinstance(parsed, dict) or "primary_intent" not in parsed:
            # Deterministic, zero-hallucination semantic classification fallback
            if is_claim:
                parsed = {
                    "primary_intent": "return_claim",
                    "confidence": 0.95,
                    "extracted_entities": {"issue": "claim_evaluation"},
                    "planned_tools": ["fraud_gating"],
                    "rewritten_query": query
                }
            elif is_search:
                parsed = {
                    "primary_intent": "product_search",
                    "confidence": 0.88,
                    "extracted_entities": {},
                    "planned_tools": ["rag_search"],
                    "rewritten_query": query
                }
            else:
                parsed = {
                    "primary_intent": "general_assist",
                    "confidence": 0.70,
                    "extracted_entities": {},
                    "planned_tools": [],
                    "rewritten_query": query
                }

        parsed["requires_graph_traversal"] = bool(parsed.get("requires_graph_traversal") or parsed.get("requires_crosssell_fetch"))
        # Normalize planned_tools mapping legacy alias "inventory_searcher" -> "rag_search"
        raw_tools = parsed.get("planned_tools", [])
        if not isinstance(raw_tools, list):
            raw_tools = []
        parsed["planned_tools"] = [
            ("rag_search" if t == "inventory_searcher" else t)
            for t in raw_tools
            if isinstance(t, str)
        ]

        if not parsed.get("rewritten_query"):
            parsed["rewritten_query"] = query

        intent = IntentAnalysis(**parsed)

        log_debug_telemetry("intent_analysis_completed", {
            "query": query[:80],
            "primary_intent": intent.primary_intent,
            "confidence": intent.confidence,
            "planned_tools": intent.planned_tools,
            "model": llm_provider.active_model_id,
        })

        return intent

    async def plan_tool_sequence(
        self,
        intent: IntentAnalysis,
        available_tools: List[ToolSpec],
        custom_api_key: Optional[str] = None
    ) -> List[str]:
        """
        Validate and return the planned tool execution sequence in O(1) from IntentAnalysis.planned_tools.
        Maps legacy alias 'inventory_searcher' -> 'rag_search' and filters against available_tools.
        Avoids secondary LLM invocation when planned_tools are present.
        """
        valid_names = {t.name for t in available_tools}

        candidate_tools = [
            ("rag_search" if t == "inventory_searcher" else t)
            for t in getattr(intent, "planned_tools", [])
            if isinstance(t, str)
        ]
        tool_names = [name for name in candidate_tools if name in valid_names]

        if not tool_names:
            # Grounded fallback based on detected intent in O(1)
            if intent.primary_intent in ("return_claim", "resolution"):
                matched = [t.name for t in available_tools if "policy" in t.name or "audit" in t.name or "retention" in t.name or "fraud" in t.name]
            elif intent.primary_intent in ("product_search", "product_discovery", "discovery"):
                matched = [t.name for t in available_tools if "search" in t.name or "rag" in t.name]
            else:
                matched = [t.name for t in available_tools]

            tool_names = matched[:2] if matched else ([list(valid_names)[0]] if valid_names else [])

        log_debug_telemetry("tool_plan_generated", {
            "intent": intent.primary_intent,
            "plan": tool_names,
        })

        return tool_names


def get_ecosystem_tool_specs() -> List[ToolSpec]:
    """Declarative specification catalog for the pure Agentic E-Commerce & RAG platform."""
    return [
        ToolSpec(
            name="rag_search",
            description="Searches catalog vectors using dense embeddings for product discovery.",
            category="retrieval",
            produces=["items"]
        ),
        ToolSpec(
            name="crosssell_fetch",
            description="Traverses knowledge graph for frequently bought together bundles and cross-sell affinities.",
            category="retrieval",
            produces=["bundles"]
        ),
        ToolSpec(
            name="fraud_gating",
            description="Validates monetary safety bounds, velocity fraud scores, and policy compliance.",
            category="audit",
            produces=["gate_decision"]
        ),
        ToolSpec(
            name="agentic_checkout",
            description="Constructs cryptographically verified Agentic Commerce orders with idempotency.",
            category="payment",
            produces=["order"]
        ),
    ]


# Module-level singleton
intent_router = IntentRouter()
