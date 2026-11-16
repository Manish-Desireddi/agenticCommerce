import os
import json
import asyncio
from typing import Any, Dict, List, Optional
import numpy as np
from sqlalchemy import text
from core.config import settings
from core.telemetry import ExecutionTimer, log_debug_telemetry
from retrieval.embeddings import embedding_engine
from database.models import AsyncSessionLocal
from retrieval.pinecone_client import (
    get_pinecone_index,
    query_pinecone_namespace,
    upsert_pinecone_namespace,
)


# Authentic Merchant Policies Dataset for Indian Retail & Tech Commerce
DEFAULT_MERCHANT_POLICIES = [
    {
        "id": "pol_ret_001",
        "category": "Standard Return Window",
        "title": "14-Day Return Window for Fashion & Apparel",
        "conditions": "Item must be returned within 14 calendar days of delivery. Must be unworn, unwashed with original brand tags attached in original packaging.",
        "outcome": "ELIGIBLE_FOR_FULL_REFUND_OR_EXCHANGE",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 10.0,
        "base_store_credit_bonus_pct": 15.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.5,
        "depreciation_rate_per_day_pct": 0.5,
        "grace_period_days": 3,
        "max_return_window_days": 14,
        "max_claim_amount_inr": 25000.0,
        "rule_summary": "Fashion items returned within 14 days with tags attached qualify for 100% refund or exchange."
    },
    {
        "id": "pol_ret_002",
        "category": "Electronics Return & Replacement",
        "title": "7-Day Technical Replacement Window for Electronics & GPUs",
        "conditions": "Dead on arrival (DOA) or hardware functional failures reported within 7 days of delivery qualify for immediate replacement or 100% refund.",
        "outcome": "ELIGIBLE_FOR_REPLACEMENT_OR_REFUND",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 10.0,
        "base_store_credit_bonus_pct": 15.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 1.0,
        "depreciation_rate_per_day_pct": 1.0,
        "grace_period_days": 2,
        "min_days": 0,
        "max_days": 7,
        "max_return_window_days": 7,
        "max_claim_amount_inr": 150000.0,
        "rule_summary": "Electronics with functional defects within 7 days get free replacement or refund."
    },
    {
        "id": "pol_ret_003",
        "category": "Extended Hardware Warranty & Depreciated Return",
        "title": "30-Day Extended Hardware Warranty & Depreciated Return Policy",
        "conditions": "Hardware defects, display glitches, panel lines, or internal component malfunctions reported between Day 8 and Day 30 after delivery qualify for 30-day extended hardware protection. Customers may elect an 85% depreciated cash refund (15% depreciation deduction), a 105% Store Credit voucher on full order value, or a same-category Trade-In Upgrade.",
        "outcome": "ELIGIBLE_FOR_CONDITIONAL_OFFER",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 5.0,
        "base_store_credit_bonus_pct": 5.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "depreciation_pct": 15.0,
        "grace_period_days": 7,
        "min_days": 8,
        "max_days": 30,
        "max_return_window_days": 30,
        "max_claim_amount_inr": 300000.0,
        "rule_summary": "Hardware defects reported between Day 8 and 30 qualify for 85% depreciated refund, 105% store credit, or same-category trade-in upgrade."
    },
    {
        "id": "pol_war_003",
        "category": "Hardware Warranty",
        "title": "1-Year Comprehensive Manufacturer Hardware Warranty",
        "conditions": "Covers internal component failures, PCB circuitry defects, fan bearing failures, and firmware bricking occurring during normal usage.",
        "outcome": "ELIGIBLE_FOR_WARRANTY_REPAIR_OR_REPLACEMENT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 15.0,
        "base_store_credit_bonus_pct": 20.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.5,
        "depreciation_rate_per_day_pct": 0.5,
        "grace_period_days": 2,
        "max_return_window_days": 365,
        "max_claim_amount_inr": 200000.0,
        "rule_summary": "1-year warranty covers all internal manufacturing and component defects."
    },
    {
        "id": "pol_exc_004",
        "category": "Warranty Exclusion",
        "title": "Liquid Ingress, Water Damage & Physical Abuse Exclusion",
        "conditions": "Warranty strictly voids if moisture indicators are triggered, or if damage is caused by water spillage, external drops, impact cracks, or unauthorized disassembly.",
        "outcome": "CLAIM_REJECTED_EXCLUSION_APPLIES",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 0,
        "max_return_window_days": 0,
        "max_claim_amount_inr": 0.0,
        "rule_summary": "Water damage, liquid spills, and accidental physical drops are strictly excluded from warranty."
    },
    {
        "id": "pol_fee_005",
        "category": "Opened Box Policy",
        "title": "Open Box & Minor Packaging Damage Restocking Fee",
        "conditions": "If product packaging seal is broken but item is fully functional with no cosmetic damage, return is permitted subject to a 15% restocking fee deduction.",
        "outcome": "ELIGIBLE_FOR_PARTIAL_REFUND_OR_EXCHANGE",
        "restocking_fee_pct": 15.0,
        "store_credit_bonus_pct": 10.0,
        "base_store_credit_bonus_pct": 15.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.5,
        "depreciation_rate_per_day_pct": 0.5,
        "grace_period_days": 3,
        "max_return_window_days": 30,
        "max_claim_amount_inr": 50000.0,
        "rule_summary": "Opened box returns incur a 15% restocking fee or can be converted to 100% store credit."
    },
    {
        "id": "pol_ups_006",
        "category": "Upsell Exchange",
        "title": "Guaranteed Upsell & Trade-In Exchange Value Program",
        "conditions": "Customer may exchange any eligible item within 30 days towards a higher-priced model. 100% of original purchase price is credited, customer pays only the net difference via Agentic Commerce link.",
        "outcome": "ELIGIBLE_FOR_UPSELL_EXCHANGE",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 5.0,
        "base_store_credit_bonus_pct": 10.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.2,
        "depreciation_rate_per_day_pct": 0.3,
        "grace_period_days": 5,
        "max_return_window_days": 30,
        "max_claim_amount_inr": 300000.0,
        "rule_summary": "100% original value applied towards higher-tier model upgrade with dynamic Agentic Commerce payment link."
    },
    {
        "id": "pol_crd_007",
        "category": "Store Credit Loyalty Booster",
        "title": "110% Instant Store Credit Resolution Incentive",
        "conditions": "Opting for instant wallet store credit instead of original payment source refund awards an additional 10% bonus credit (110% total value) issued immediately.",
        "outcome": "ELIGIBLE_FOR_BONUS_STORE_CREDIT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 10.0,
        "base_store_credit_bonus_pct": 20.0,
        "min_store_credit_bonus_pct": 10.0,
        "bonus_decay_rate_per_day": 0.5,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 7,
        "max_return_window_days": 90,
        "max_claim_amount_inr": 100000.0,
        "rule_summary": "Choosing store credit grants 110% payout with instant cryptographic voucher code."
    },
    {
        "id": "pol_dis_008",
        "category": "Wrong Item Dispute Policy",
        "title": "Incorrect Product Received Guarantee",
        "conditions": "If the customer receives an item materially different from the order (wrong product, wrong color, wrong model), they are entitled to a 100% refund or free replacement dispatch within 48 hours without returning the original item if its value is under INR 1000.",
        "outcome": "ELIGIBLE_FOR_FULL_REFUND_OR_REPLACEMENT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 5.0,
        "base_store_credit_bonus_pct": 10.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 7,
        "max_return_window_days": 14,
        "max_order_value_inr": 1000.0,
        "max_claim_amount_inr": 1000.0,
        "rule_summary": "Incorrect product received triggers 100% refund or free replacement without restocking fees for orders under INR 1000."
    },
    {
        "id": "pol_wea_001",
        "category": "Smart Wearables & Augmented Reality",
        "title": "Smart Wearables, AR Displays & Optical Devices Coverage",
        "conditions": "Smart wearable devices, augmented reality displays, smart glasses, and precision optical sensors are covered by a dedicated 14-day defective exchange and 1-year limited hardware warranty against dead pixels, sensor drift, and display anomalies. Claims submitted within 14 days with verified technical issues qualify for instant replacement or 100% store credit with zero restocking fees.",
        "outcome": "ELIGIBLE_FOR_FULL_REFUND_OR_REPLACEMENT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 10.0,
        "base_store_credit_bonus_pct": 15.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.2,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 5,
        "max_return_window_days": 14,
        "max_claim_amount_inr": 150000.0,
        "rule_summary": "Smart wearables & AR devices qualify for 14-day defective replacement or 100% store credit with 0% restocking fee."
    },
    {
        "id": "pol_siz_009",
        "category": "Sizing Exchange Policy",
        "title": "Free Apparel Size Exchange",
        "conditions": "If a fashion or apparel item does not fit (wrong size), the customer is eligible for a single free size exchange. The item must be unworn with tags.",
        "outcome": "ELIGIBLE_FOR_FREE_EXCHANGE",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 3,
        "max_return_window_days": 14,
        "max_claim_amount_inr": 20000.0,
        "rule_summary": "Wrong size claims map to a free exchange for apparel items."
    },
    {
        "id": "pol_mis_010",
        "category": "Missing Parts Policy",
        "title": "Missing Components or Parts Guarantee",
        "conditions": "If a product is delivered with missing components, hardware, or accessories, the merchant will proactively dispatch the missing parts free of charge, or issue a partial refund of 20% if parts are unavailable.",
        "outcome": "ELIGIBLE_FOR_PARTS_DISPATCH_OR_PARTIAL_REFUND",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 5.0,
        "base_store_credit_bonus_pct": 10.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 5,
        "max_return_window_days": 14,
        "max_claim_amount_inr": 100000.0,
        "rule_summary": "Missing parts result in free dispatch of components or a 20% partial refund."
    },
    {
        "id": "pol_dai_011",
        "category": "Dairy & Perishables",
        "title": "24-Hour Freshness Guarantee for Dairy & Perishables",
        "conditions": "Perishable dairy and fresh grocery products (milk, curd, paneer, artisanal bread) are covered by our 24-hour spoilage/leakage freshness guarantee. Claims submitted within 24 hours of delivery are eligible for a 100% instant refund or store credit with zero restocking fees. Perishables are strictly non-returnable after 24 hours and strictly ineligible for trade-in upgrades.",
        "outcome": "ELIGIBLE_FOR_FULL_REFUND_OR_STORE_CREDIT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 10.0,
        "base_store_credit_bonus_pct": 15.0,
        "min_store_credit_bonus_pct": 5.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 1,
        "max_return_window_days": 1,
        "max_claim_amount_inr": 5000.0,
        "rule_summary": "Dairy & perishable freshness claims reported within 24 hours receive 100% instant refund or store credit with 0% restocking fee."
    }
]

_POLICY_SEARCH_CACHE: Dict[str, List[Dict[str, Any]]] = {}


class PolicyVectorStore:
    """
    Production Policy Vector Store.
    Queries Supabase pgvector policy_embeddings table using cosine distance (<=>).
    Maintains authentic in-memory policy representations for instant access.
    """

    def __init__(self) -> None:
        self._policies: List[Dict[str, Any]] = list(DEFAULT_MERCHANT_POLICIES)
        self._policy_by_id: Dict[str, Dict[str, Any]] = {p["id"]: p for p in self._policies}
        self._policy_vectors: Dict[str, List[float]] = {}
        self._initialize_policies()

    def _initialize_policies(self) -> None:
        with ExecutionTimer("policy_vector_loading"):
            texts = [
                f"{p['title']} ({p['category']}): {p['conditions']} Outcome: {p['outcome']}. Rule: {p['rule_summary']}"
                for p in self._policies
            ]
            vecs = embedding_engine.encode(texts)
            for p, v in zip(self._policies, vecs):
                self._policy_vectors[p["id"]] = v.tolist() if hasattr(v, "tolist") else [float(x) for x in v]

            log_debug_telemetry("policy_vectors_initialized", {"count": len(self._policies)})

            # Upsert policies to Pinecone Serverless 'policies' namespace if configured
            try:
                if get_pinecone_index() is not None:
                    pc_vectors = []
                    for p, v in zip(self._policies, vecs):
                        v_list = v.tolist() if hasattr(v, "tolist") else [float(x) for x in v]
                        meta = {
                            "title": p.get("title", ""),
                            "category": p.get("category", ""),
                            "outcome": p.get("outcome", ""),
                            "rule_summary": p.get("rule_summary", ""),
                            "max_return_window_days": int(p.get("max_return_window_days", 0)),
                        }
                        pc_vectors.append({
                            "id": p["id"],
                            "values": v_list,
                            "metadata": meta
                        })
                    upsert_pinecone_namespace(pc_vectors, namespace="policies")
            except Exception as pc_err:
                log_debug_telemetry("pinecone_policy_upsert_fallback", {"error": str(pc_err)})

    async def _query_pgvector_policies(self, query_vector: List[float], top_k: int = 5) -> List[Dict[str, Any]]:
        """Query policy_embeddings table in Supabase via pgvector cosine distance (<=>)."""
        emb_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
        async with AsyncSessionLocal() as session:
            sql = text("""
                SELECT policy_id, title, rule_text, metadata, 1 - (embedding <=> :embedding::vector) as similarity
                FROM policy_embeddings
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> :embedding::vector ASC
                LIMIT :limit;
            """)
            result = await session.execute(sql, {"embedding": emb_str, "limit": top_k})
            rows = result.fetchall()
            results = []
            for r in rows:
                pid = str(r[0])
                sim = round(float(r[4]), 4)
                if pid in self._policy_by_id:
                    item = dict(self._policy_by_id[pid])
                else:
                    item = {
                        "id": pid,
                        "title": str(r[1]),
                        "rule_summary": str(r[2]),
                        "metadata": r[3] if isinstance(r[3], dict) else json.loads(str(r[3])) if r[3] else {}
                    }
                item["confidence_score"] = sim
                results.append(item)
            return results

    def search_policies(
        self,
        claim_query: str,
        top_k: int = 3,
        min_confidence: float = 0.20,
        product_category: Optional[str] = None,
        order_amount_inr: Optional[float] = None,
        days_since_delivery: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Search policy constraints matching a customer's return or warranty claim intent with category and day-window isolation."""
        cache_key = f"{claim_query.strip().lower()}:{top_k}:{min_confidence}:{product_category}:{order_amount_inr}:{days_since_delivery}"
        if cache_key in _POLICY_SEARCH_CACHE:
            return [dict(p) for p in _POLICY_SEARCH_CACHE[cache_key]]

        def _cache_and_return(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            _POLICY_SEARCH_CACHE[cache_key] = [dict(r) for r in results]
            return results

        with ExecutionTimer(f"policy_search_{claim_query[:20]}"):
            lower_q = claim_query.lower()
            cat_lower = (product_category or "").strip().lower()

            if days_since_delivery is None:
                import re
                day_match = re.search(r"\b(?:reported at\s+|at\s+day\s+|day\s+)?(\d+)\s+days?\b", lower_q)
                if day_match:
                    try:
                        days_since_delivery = int(day_match.group(1))
                    except Exception:
                        pass

            def compute_policy_sim(pid: str) -> float:
                q_v = np.array(embedding_engine.encode([claim_query])[0], dtype=np.float32)
                p_v = np.array(self._policy_vectors.get(pid, [0.0] * len(q_v)), dtype=np.float32)
                raw_sim = float(np.dot(q_v, p_v))
                logit = (raw_sim - 0.45) * 6.5
                sig = 1.0 / (1.0 + np.exp(-np.clip(logit, -20.0, 20.0)))
                return round(float(0.6 * max(0.0, min(1.0, raw_sim)) + 0.4 * sig), 4)

            # 1. Statutory Exclusions Priority: Water/liquid damage strictly triggers exclusion policy for electronics/durables
            if any(term in lower_q for term in ["water", "liquid", "spill", "wet", "drop", "moisture", "crack"]) and "dairy" not in cat_lower:
                for p in self._policies:
                    if "Exclusion" in p.get("category", "") or p.get("id") == "pol_exc_004":
                        item = dict(p)
                        item["confidence_score"] = compute_policy_sim(p["id"])
                        return _cache_and_return([item])

            # 2. Category Intent Fast-Track: Perishables / Dairy Isolation
            is_perishable_cat = any(c in cat_lower for c in ["dairy", "perishable", "grocery", "bakery", "beverage"])
            if is_perishable_cat or any(w in lower_q for w in ["milk", "curd", "paneer", "spoil", "sour", "leak", "expiry", "bread", "freshness"]):
                dairy_pol = self.get_policy_by_id("pol_dai_011")
                if dairy_pol:
                    item = dict(dairy_pol)
                    item["confidence_score"] = compute_policy_sim("pol_dai_011")
                    return _cache_and_return([item])

            # Helper to filter candidate policies by authoritative product category and value threshold
            def is_category_compatible(policy_obj: Dict[str, Any]) -> bool:
                p_cat = str(policy_obj.get("category", "")).lower()
                p_id = str(policy_obj.get("id", ""))
                max_order_val = policy_obj.get("max_order_value_inr")
                if order_amount_inr is not None and max_order_val is not None:
                    if float(order_amount_inr) > float(max_order_val):
                        return False

                if order_amount_inr is not None and p_id == "pol_dis_008" and float(order_amount_inr) > 1000.0:
                    return False

                if not cat_lower:
                    return True

                if is_perishable_cat:
                    return p_id == "pol_dai_011"

                # Wearables & AR Displays
                if any(c in cat_lower for c in ["wearable", "wearables", "eyewear", "glasses", "headset", "hud"]):
                    return p_id in ("pol_wea_001", "pol_ret_002", "pol_ret_003", "pol_war_003", "pol_exc_004", "pol_crd_007", "pol_fee_005") or "wearable" in p_cat or "electronics" in p_cat or "hardware" in p_cat

                # Universal general policies
                if p_id in ("pol_crd_007", "pol_mis_010"):
                    return True
                if p_id == "pol_dis_008":
                    return order_amount_inr is None or float(order_amount_inr) <= 1000.0

                if any(c in cat_lower for c in ["apparel", "clothing", "fashion"]):
                    return p_id in ("pol_ret_001", "pol_siz_009", "pol_fee_005") or "apparel" in p_cat

                if any(c in cat_lower for c in ["electronic", "laptop", "power", "computer"]):
                    return p_id in ("pol_ret_002", "pol_ret_003", "pol_war_003", "pol_exc_004", "pol_fee_005", "pol_ups_006") or "electronics" in p_cat or "hardware" in p_cat

                return True

            defect_synonyms = ["broken", "pcie", "card", "gpu", "doa", "dead on arrival", "defect", "damaged", "defective", "malfunction", "faulty", "fried", "bricked", "glitch", "flicker", "screen", "display", "panel", "fan", "hardware"]
            has_defect = any(term in lower_q for term in defect_synonyms)

            def apply_defect_and_time_weights(item_pid: str, current_score: float) -> float:
                score = current_score
                if has_defect:
                    if days_since_delivery is not None:
                        if days_since_delivery <= 7 and item_pid == "pol_ret_002":
                            score = round(min(0.98, max(score, 0.72 + (score * 0.22))), 4)
                        elif 8 <= days_since_delivery <= 30 and item_pid == "pol_ret_003":
                            score = round(min(0.98, max(score, 0.68 + (score * 0.22))), 4)
                        elif 8 <= days_since_delivery <= 30 and item_pid == "pol_ret_002":
                            score = min(score, 0.40)
                        elif days_since_delivery > 30 and item_pid == "pol_war_003":
                            score = round(min(0.98, max(score, 0.68 + (score * 0.22))), 4)
                        elif days_since_delivery > 30 and item_pid in ("pol_ret_002", "pol_ret_003"):
                            score = min(score, 0.35)
                    else:
                        if item_pid == "pol_ret_002":
                            score = round(min(0.98, max(score, 0.70 + (score * 0.22))), 4)
                        elif item_pid == "pol_ret_003":
                            score = round(min(0.98, max(score, 0.66 + (score * 0.22))), 4)
                return score

            # 3. Try Pinecone Serverless 'policies' namespace
            try:
                q_vec = embedding_engine.encode([claim_query])[0]
                q_vec_list = q_vec.tolist() if hasattr(q_vec, "tolist") else [float(x) for x in q_vec]
                pc_matches = query_pinecone_namespace(
                    vector=q_vec_list,
                    namespace="policies",
                    top_k=top_k * 2
                )
                if pc_matches:
                    pc_policies = []
                    for m in pc_matches:
                        pid = str(m.get("id"))
                        score = float(m.get("score", 0.0))
                        if pid in self._policy_by_id:
                            p_item = dict(self._policy_by_id[pid])
                        else:
                            p_item = {"id": pid, **m.get("metadata", {})}
                        if is_category_compatible(p_item):
                            score = apply_defect_and_time_weights(pid, score)
                            if score >= min_confidence:
                                p_item["confidence_score"] = round(score, 4)
                                pc_policies.append(p_item)
                    if pc_policies:
                        pc_policies.sort(key=lambda x: x["confidence_score"], reverse=True)
                        return _cache_and_return(pc_policies[:top_k])
            except Exception as pc_err:
                log_debug_telemetry("pinecone_policy_search_fallback", {"error": str(pc_err)})

            # 4. Dense Cloud Cosine Similarity over authentic in-memory policy embeddings with Category Isolation
            q_vec = np.array(embedding_engine.encode([claim_query])[0], dtype=np.float32)
            matches = []

            for p in self._policies:
                if not is_category_compatible(p):
                    continue
                pid = p["id"]
                p_vec = np.array(self._policy_vectors.get(pid, [0.0] * len(q_vec)), dtype=np.float32)
                score = float(np.dot(q_vec, p_vec))
                score = round(max(0.0, min(1.0, score)), 4)
                score = apply_defect_and_time_weights(pid, score)

                if score >= min_confidence:
                    item = dict(p)
                    item["confidence_score"] = score
                    matches.append(item)

            matches.sort(key=lambda x: x["confidence_score"], reverse=True)

            # 5. Lexical & Domain keyword routing
            if not matches or matches[0].get("confidence_score", 0) < 0.50:
                for p in self._policies:
                    if not is_category_compatible(p):
                        continue
                    pid = p.get("id")
                    if has_defect:
                        if days_since_delivery is not None and 8 <= days_since_delivery <= 30 and pid == "pol_ret_003":
                            item = dict(p)
                            item["confidence_score"] = compute_policy_sim(pid)
                            matches.insert(0, item)
                            break
                        elif (days_since_delivery is None or days_since_delivery <= 7) and pid == "pol_ret_002":
                            item = dict(p)
                            item["confidence_score"] = compute_policy_sim(pid)
                            matches.insert(0, item)
                            break
                        elif days_since_delivery is not None and days_since_delivery > 30 and pid == "pol_war_003":
                            item = dict(p)
                            item["confidence_score"] = compute_policy_sim(pid)
                            matches.insert(0, item)
                            break
                    elif any(term in lower_q for term in ["exchange", "upgrade", "swap"]) and pid == "pol_ups_006":
                        item = dict(p)
                        item["confidence_score"] = compute_policy_sim(pid)
                        matches.insert(0, item)
                        break
                    elif any(term in lower_q for term in ["credit", "wallet", "bonus"]) and pid == "pol_crd_007":
                        item = dict(p)
                        item["confidence_score"] = compute_policy_sim(pid)
                        matches.insert(0, item)
                        break

            return _cache_and_return(matches[:top_k])

    async def asearch_policies(
        self,
        claim_query: str,
        days_since_delivery: Optional[int] = None,
        top_k: int = 5,
        product_category: Optional[str] = None,
        order_amount_inr: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Asynchronous non-blocking policy search offloaded to worker thread."""
        return await asyncio.to_thread(
            self.search_policies,
            claim_query=claim_query,
            days_since_delivery=days_since_delivery,
            top_k=top_k,
            product_category=product_category,
            order_amount_inr=order_amount_inr,
        )

    def get_all_policies(self) -> List[Dict[str, Any]]:
        return list(self._policies)

    def get_policy_by_id(self, policy_id: str) -> Optional[Dict[str, Any]]:
        return self._policy_by_id.get(policy_id)


policy_vector_store = PolicyVectorStore()
