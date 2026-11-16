"""
core/system_one_router.py

Pillar 4: Sub-5ms System-1 Triage Router.
Ultrafast normalized token and intent classifier that bifurcates
high-frequency low-complexity queries (conversational greetings, price/stock checks,
catalog searches, order lookups, and policy FAQs) from complex multi-step transactions
before engaging the heavier System-2 ReAct execution engine.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Set


class TriageRoute(str, Enum):
    DIRECT_CACHE = "DIRECT_CACHE"
    DETERMINISTIC_TOOL = "DETERMINISTIC_TOOL"
    SYSTEM_2_REACT = "SYSTEM_2_REACT"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"


@dataclass
class TriageDecision:
    route: TriageRoute
    confidence: float
    latency_ms: float
    suggested_tool: Optional[str] = None
    extracted_parameters: Optional[Dict[str, Any]] = None
    reason: str = ""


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


class SystemOneTriageRouter:
    """
    Sub-50ms O(1) System-1 classifier evaluating incoming shopper requests.
    Bypasses LLM orchestration overhead for standard deterministic workflows,
    shopping searches, and customer support FAQs.
    """

    def __init__(self) -> None:
        # Conversational greeting tokens
        self._greeting_tokens: Set[str] = {
            "hi", "hello", "hey", "yo", "greetings", "morning", "afternoon", "evening", "sup"
        }

        # Health ping tokens
        self._health_tokens: Set[str] = {
            "ping", "health", "status check", "alive", "heartbeat"
        }

    def _normalize(self, text: str) -> str:
        return re.sub(r"\s+", " ", text or "").strip().lower()

    def _tokenize(self, text: str) -> List[str]:
        clean = re.sub(r"[^\w\s\-]", " ", text.lower())
        return [t for t in clean.split() if t]

    def triage(self, query: str, session_context: Optional[Dict[str, Any]] = None) -> TriageDecision:
        start_time = time.perf_counter()
        raw_query = (query or "").strip()
        q_lower = self._normalize(raw_query)

        # 0. Empty or single-character guard
        if len(q_lower) < 2:
            latency = (time.perf_counter() - start_time) * 1000.0
            return TriageDecision(
                route=TriageRoute.CLARIFICATION_REQUIRED,
                confidence=1.0,
                latency_ms=round(latency, 2),
                reason="Query is empty or insufficient characters."
            )

        tokens = set(self._tokenize(q_lower))

        # 1. Conversational Greeting Fast-Path (<2ms)
        if len(tokens) <= 3 and (tokens & self._greeting_tokens or q_lower in ("hi", "hello", "hey", "help", "good morning", "good evening")):
            latency = (time.perf_counter() - start_time) * 1000.0
            return TriageDecision(
                route=TriageRoute.DIRECT_CACHE,
                confidence=1.0,
                latency_ms=round(latency, 2),
                suggested_tool=None,
                extracted_parameters={
                    "greeting_response": "Hello! Welcome to Agentic Commerce. How can I help you today?"
                },
                reason="Conversational greeting resolved in System-1 fast-path."
            )

        # 2. Process Health Ping Fast-Path
        if q_lower in self._health_tokens:
            latency = (time.perf_counter() - start_time) * 1000.0
            return TriageDecision(
                route=TriageRoute.DIRECT_CACHE,
                confidence=1.0,
                latency_ms=round(latency, 2),
                suggested_tool=None,
                extracted_parameters={"health": "ok"},
                reason="System-1 health ping fast-path."
            )

        # 3. Deterministic Order Tracking Fast-Path (<2ms)
        order_match = re.search(r"\btrack\s+(ord(?:er)?_[\w\-]+)", q_lower)
        if order_match:
            latency = (time.perf_counter() - start_time) * 1000.0
            return TriageDecision(
                route=TriageRoute.DETERMINISTIC_TOOL,
                confidence=round(min(0.99, max(0.85, 0.90 + min(0.08, len(tokens) * 0.02))), 4),
                latency_ms=round(latency, 2),
                suggested_tool="query_orders",
                extracted_parameters={"order_id": order_match.group(1)},
                reason="Deterministic order tracking lookup resolved in System-1 fast-path."
            )

        # 4. Direct Policy FAQ Fast-Path (<2ms)
        if "return policy" in q_lower or "exchange policy" in q_lower or "cancellation policy" in q_lower or "what is your return" in q_lower:
            latency = (time.perf_counter() - start_time) * 1000.0
            return TriageDecision(
                route=TriageRoute.DIRECT_CACHE,
                confidence=round(min(0.99, max(0.85, 0.88 + min(0.10, len(tokens) * 0.02))), 4),
                latency_ms=round(latency, 2),
                suggested_tool=None,
                extracted_parameters={"faq_type": "policy"},
                reason="Direct policy FAQ fast-path cache."
            )

        # 5. Direct Product Searches & Stock / Price Fast-Path (<150ms)
        # Bypasses heavier System-2 ReAct for direct catalog lookups while preserving deliberative routing for negotiations, claims, and explicit checkout
        is_negotiation = bool(re.search(r"\b(negotiat\w*|discount\w*|bargain\w*|deal\w*|offer\s+₹|counter\s+offer)\b", q_lower))
        is_claim = bool(re.search(r"\b(return\w*|refund\w*|damag\w*|broken|spoil\w*|defect\w*|replac\w*|exchang\w*|claim\w*)\b", q_lower))
        is_checkout = bool(re.search(r"\b(buy\s+now|checkout|pay\s+now|purchase\s+with)\b", q_lower))
        is_coreference = bool(re.search(
            r"\b(those|them|both|cheaper|better|more\s+expensive|first\s+one|second\s+one|third\s+one|that\s+[a-z]+|this\s+[a-z]+|these|negotiate\s+it|add\s+it|buy\s+it|compare\s+(?:them|both|the\s+two)|which\s+one|either\s+of\s+them|difference\s+between)\b",
            q_lower
        ))
        has_multi_intent = bool(re.search(r"\b(and\s+also|along\s+with|in\s+addition|as\s+well\s+as)\b", q_lower))

        if not is_negotiation and not is_claim and not is_checkout and not is_coreference and not has_multi_intent:
            product_indicators = {
                "milk", "dairy", "a2", "ghee", "curd", "paneer", "butter", "cheese",
                "denim", "jeans", "shirt", "tshirt", "t-shirt", "jacket", "apparel", "wrogn",
                "earbuds", "earbud", "headphones", "headphone", "anc", "boat", "airdopes", "audio",
                "charger", "power bank", "battery", "inverter", "gan", "surge",
                "monitor", "keyboard", "mouse", "laptop", "display", "screen",
                "find", "show", "search", "looking", "recommend", "price", "stock", "combos"
            }
            if bool(tokens & product_indicators) or len(tokens) >= 2:
                latency = (time.perf_counter() - start_time) * 1000.0
                return TriageDecision(
                    route=TriageRoute.DETERMINISTIC_TOOL,
                    confidence=0.96,
                    latency_ms=round(latency, 2),
                    suggested_tool="fast_catalog_search",
                    extracted_parameters={"query": raw_query, **({"max_price_inr": extract_price_ceiling(raw_query)} if extract_price_ceiling(raw_query) is not None else {})},
                    reason="Direct catalog search resolved via System-1 fast-path hybrid retrieval (<150ms)."
                )

        # 6. Deliberative negotiation, returns, and multi-step transactions route to System-2 ReAct
        latency = (time.perf_counter() - start_time) * 1000.0
        # Compute dynamic multi-factor confidence from query length and token richness
        dynamic_conf = round(min(0.99, max(0.68, 0.72 + min(0.20, len(tokens) * 0.035))), 4)
        return TriageDecision(
            route=TriageRoute.SYSTEM_2_REACT,
            confidence=dynamic_conf,
            latency_ms=round(latency, 2),
            reason="Routed to System-2 multi-agent ReAct orchestrator for deliberative tool planning, catalog search, or negotiation."
        )


# Global singleton instance
system_one_router = SystemOneTriageRouter()
