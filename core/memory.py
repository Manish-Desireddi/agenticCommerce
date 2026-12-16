"""
core/memory.py

Pillar 6 & Autonomous Multi-Agent Cognitive Loop:
Unified 3-Tier Memory Coordinator and Closed-Loop Episodic & Semantic Consolidation.

Tiers:
  - Tier 1 (L1): Working Memory - Volatile Redis-backed session turns with TTL.
  - Tier 2 (L2): Episodic Memory - PostgreSQL episodic_memories capturing completed negotiations,
                 claims, disputes, and order milestones with structured metadata.
  - Tier 3 (L3): Semantic Memory - PostgreSQL semantic_memories with 384-d pgvector embeddings
                 capturing persistent customer profile facts, price elasticity, brand preferences,
                 loyalty tier, and episodic trust scores.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from core.telemetry import log_debug_telemetry
from database.models import (
    AsyncSessionLocal,
    SessionLocal,
    EpisodicMemoryRecord,
    SemanticMemoryRecord,
    OrderRecord,
    AuditRecord,
    UserSettingRecord,
)
from retrieval.three_tier_memory import three_tier_memory, ThreeTierMemoryEngine
from retrieval.embeddings import embedding_engine
from sqlalchemy import select, func, text

_HYDRATE_SECTION_TIMEOUT_S = 2.5

logger = logging.getLogger(__name__)


class MemoryCoordinator:
    """
    Coordinates multi-tier memory hydration, episodic event persistence,
    and closed-loop semantic profile consolidation for the 6-agent swarm.
    """

    def __init__(self, engine: Optional[ThreeTierMemoryEngine] = None) -> None:
        self.engine = engine or three_tier_memory

    # ─────────────────────────────────────────────────────────────────────────
    # Stage 1: Multi-Signal Perception & Shopper Profile Hydration
    # ─────────────────────────────────────────────────────────────────────────

    async def hydrate_shopper_profile(
        self,
        user_id: str,
        session_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Hydrates complete 3-tier memory profile for an authenticated user:
          - L1 Working Memory: recent session conversational turns
          - L2 Episodic History: past negotiations, claim evaluations, orders, and settlements
          - L3 Semantic Facts: persistent preferences, elasticity, loyalty, and episodic trust score
        """
        user_id_clean = user_id or "default_user"
        profile: Dict[str, Any] = {
            "user_id": user_id_clean,
            "session_id": session_id,
            "working_turns": [],
            "episodic_history": [],
            "past_orders_count": 0,
            "settled_ltv": 0.0,
            "return_ratio": 0.0,
            "episodic_trust_score": 1.0,
            "loyalty_tier": "BRONZE",
            "tier_concession": 0.0,
            "price_elasticity": "moderate",
            "preferred_brands": [],
            "store_credit_balance_inr": 0.0,
            "semantic_facts": []
        }

        async def _load_working_memory() -> None:
            if session_id:
                try:
                    profile["working_turns"] = await self.engine.aget_working_memory(
                        user_id=user_id_clean,
                        session_id=session_id,
                        limit=10
                    )
                except Exception as e:
                    log_debug_telemetry("memory_l1_hydrate_error", {"error": str(e)})

        async def _load_order_history() -> None:
            try:
                async with AsyncSessionLocal() as db:
                    # User Settings & Store Credit Balance
                    settings_res = await db.execute(
                        select(UserSettingRecord).where(UserSettingRecord.user_id == user_id_clean)
                    )
                    setting_rec = settings_res.scalars().first()
                    if setting_rec:
                        profile["store_credit_balance_inr"] = float(setting_rec.store_credit_balance_inr or 0.0)

                    # Orders & LTV (Unified aggregation: settled, paid, or delivered)
                    from sqlalchemy import or_
                    order_res = await db.execute(
                        select(
                            func.count(OrderRecord.order_id),
                            func.coalesce(func.sum(OrderRecord.amount_inr), 0.0)
                        ).where(
                            OrderRecord.user_id == user_id_clean,
                            or_(
                                OrderRecord.status.in_(["SETTLED", "PAID", "PAID_PARTIAL"]),
                                OrderRecord.delivery_status == "DELIVERED"
                            )
                        )
                    )
                    order_row = order_res.first()
                    if order_row:
                        profile["past_orders_count"] = int(order_row[0] or 0)
                        profile["settled_ltv"] = float(order_row[1] or 0.0)

                    # Claims / Disputes from AuditRecord
                    audit_res = await db.execute(
                        select(func.count(AuditRecord.audit_id))
                        .where(
                            AuditRecord.order_id.in_(
                                select(OrderRecord.order_id).where(OrderRecord.user_id == user_id_clean)
                            )
                        )
                    )
                    disputes_count = int(audit_res.scalar() or 0)
                    if profile["past_orders_count"] > 0:
                        profile["return_ratio"] = round(disputes_count / profile["past_orders_count"], 3)

                    # Compute Loyalty Tier based on LTV and order volume
                    ltv = profile["settled_ltv"]
                    cnt = profile["past_orders_count"]
                    if ltv >= 50000.0 or cnt >= 10:
                        profile["loyalty_tier"] = "PLATINUM"
                        profile["tier_concession"] = 0.08
                    elif ltv >= 15000.0 or cnt >= 5:
                        profile["loyalty_tier"] = "GOLD"
                        profile["tier_concession"] = 0.05
                    elif ltv >= 5000.0 or cnt >= 2:
                        profile["loyalty_tier"] = "SILVER"
                        profile["tier_concession"] = 0.03
                    else:
                        profile["loyalty_tier"] = "BRONZE"
                        profile["tier_concession"] = 0.0

                    # Compute Episodic Trust Score: starts at 1.0, penalizes high return ratios or scam records
                    base_trust = 1.0
                    if profile["loyalty_tier"] in ("PLATINUM", "GOLD"):
                        base_trust = 1.0
                    elif profile["loyalty_tier"] == "SILVER":
                        base_trust = 0.95
                    else:
                        base_trust = 0.85

                    if profile["return_ratio"] > 0.4:
                        base_trust = max(0.2, base_trust - 0.5)
                    elif profile["return_ratio"] > 0.2:
                        base_trust = max(0.5, base_trust - 0.2)

                    profile["episodic_trust_score"] = round(base_trust, 2)

            except Exception as db_err:
                log_debug_telemetry("memory_db_hydrate_error", {"error": str(db_err)})

        async def _load_episodic() -> None:
            try:
                profile["episodic_history"] = await self.engine.aget_episodic_memories(
                    user_id=user_id_clean,
                    limit=6
                )
            except Exception as ep_err:
                log_debug_telemetry("memory_l2_hydrate_error", {"error": str(ep_err)})

        async def _load_semantic() -> None:
            try:
                profile["semantic_facts"] = await self.engine.asearch_semantic_facts(
                    user_id=user_id_clean,
                    query="customer preferences brand price elasticity loyalty",
                    top_k=5
                )
                for f in profile["semantic_facts"]:
                    concept = str(f.get("concept", "")).lower()
                    fact = str(f.get("fact", ""))
                    if "elasticity" in concept:
                        profile["price_elasticity"] = fact
                    elif "brand" in concept:
                        profile["preferred_brands"].append(fact)
            except Exception as sem_err:
                log_debug_telemetry("memory_l3_hydrate_error", {"error": str(sem_err)})

        # Sections are independent and previously ran serially (~10s+ on Render). Each gets its own
        # time budget so one slow store degrades to profile defaults instead of stalling the request.
        async def _bounded(name: str, coro) -> None:
            try:
                await asyncio.wait_for(coro, timeout=_HYDRATE_SECTION_TIMEOUT_S)
            except asyncio.TimeoutError:
                log_debug_telemetry("memory_hydrate_timeout", {"section": name})

        await asyncio.gather(
            _bounded("l1", _load_working_memory()),
            _bounded("orders", _load_order_history()),
            _bounded("l2", _load_episodic()),
            _bounded("l3", _load_semantic()),
        )

        return profile

    # ─────────────────────────────────────────────────────────────────────────
    # Stage 6: Persistence & Consolidation
    # ─────────────────────────────────────────────────────────────────────────

    async def persist_episodic_interaction(
        self,
        user_id: str,
        session_id: str,
        interaction_type: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Asynchronously persists a completed interaction episode (e.g. negotiation, claim, checkout).
        """
        try:
            return await self.engine.arecord_episodic_memory(
                user_id=user_id or "default_user",
                interaction_type=interaction_type,
                content=content,
                session_id=session_id,
                metadata=metadata or {}
            )
        except Exception as e:
            log_debug_telemetry("memory_persist_episodic_error", {"error": str(e)})
            return ""

    async def update_semantic_profile(
        self,
        user_id: str,
        concept: str,
        fact: str,
        confidence: float = 1.0,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Asynchronously upserts a long-term semantic knowledge fact about a customer with vector embedding.
        """
        try:
            return await self.engine.aupsert_semantic_fact(
                user_id=user_id or "default_user",
                concept=concept,
                fact=fact,
                confidence=confidence
            )
        except Exception as e:
            log_debug_telemetry("memory_update_semantic_error", {"error": str(e)})
            return ""


# Global singleton instance
memory_coordinator = MemoryCoordinator()
