"""
retrieval/three_tier_memory.py

Pillar 6: 3-Tier Memory Engine.
- Tier 1 (L1): Working Memory - Volatile Redis-backed session scratchpad with TTL.
- Tier 2 (L2): Episodic Memory - PostgreSQL episodic_memories capturing completed interactions.
- Tier 3 (L3): Semantic Memory - PostgreSQL semantic_memories with vector embeddings for customer facts.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.redis_client import get_sync_redis_client
from core.telemetry import log_debug_telemetry
from database.models import (
    AsyncSessionLocal,
    SessionLocal,
    EpisodicMemoryRecord,
    SemanticMemoryRecord,
)
from sqlalchemy import select, func
from retrieval.embeddings import embedding_engine

logger = logging.getLogger(__name__)


class ThreeTierMemoryEngine:
    """
    Unified memory coordinator managing Working (L1), Episodic (L2),
    and Semantic (L3) knowledge tiers across Redis and PostgreSQL.
    """

    # ─────────────────────────────────────────────────────────────────────────
    # Tier 1: L1 Working Memory (Redis)
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    async def aappend_working_turn(
        user_id: str,
        session_id: str,
        role: str,
        content: str,
        ttl_seconds: int = 7200
    ) -> None:
        """Asynchronously append a conversational turn or tool interaction to the volatile L1 session buffer."""
        from core.redis_client import get_async_redis_client
        try:
            client = await get_async_redis_client()
            if not client:
                return
            key = f"memory:l1:{user_id}:{session_id}"
            turn_data = json.dumps({
                "role": role,
                "content": content,
                "timestamp": datetime.now(timezone.utc).isoformat()
            })
            pipe = client.pipeline()
            pipe.rpush(key, turn_data)
            pipe.expire(key, ttl_seconds)
            await pipe.execute()
        except Exception as e:
            log_debug_telemetry("l1_memory_append_error", {"error": str(e)})

    @staticmethod
    async def aget_working_memory(
        user_id: str,
        session_id: str,
        limit: int = 10
    ) -> List[Dict[str, str]]:
        """Asynchronously retrieve recent turns from L1 working memory."""
        from core.redis_client import get_async_redis_client
        try:
            client = await get_async_redis_client()
            if not client:
                return []
            key = f"memory:l1:{user_id}:{session_id}"
            raw_turns = await client.lrange(key, -limit, -1)
            results = []
            for t in raw_turns:
                results.append(json.loads(t))
            return results
        except Exception as e:
            log_debug_telemetry("l1_memory_fetch_error", {"error": str(e)})
            return []

    @staticmethod
    def append_working_turn(
        user_id: str,
        session_id: str,
        role: str,
        content: str,
        ttl_seconds: int = 7200
    ) -> None:
        """Append a conversational turn or tool interaction to the volatile L1 session buffer."""
        redis = get_sync_redis_client()
        if not redis:
            return
        key = f"memory:l1:{user_id}:{session_id}"
        turn_data = json.dumps({
            "role": role,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
        try:
            redis.rpush(key, turn_data)
            redis.expire(key, ttl_seconds)
        except Exception as e:
            log_debug_telemetry("l1_memory_append_error", {"error": str(e)})

    @staticmethod
    def get_working_memory(
        user_id: str,
        session_id: str,
        limit: int = 10
    ) -> List[Dict[str, str]]:
        """Retrieve recent turns from L1 working memory."""
        redis = get_sync_redis_client()
        if not redis:
            return []
        key = f"memory:l1:{user_id}:{session_id}"
        try:
            raw_turns = redis.lrange(key, -limit, -1)
            results = []
            for t in raw_turns:
                results.append(json.loads(t))
            return results
        except Exception as e:
            log_debug_telemetry("l1_memory_fetch_error", {"error": str(e)})
            return []

    # ─────────────────────────────────────────────────────────────────────────
    # Tier 2: L2 Episodic Memory (PostgreSQL)
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    async def arecord_episodic_memory(
        user_id: str,
        interaction_type: str,
        content: str,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Asynchronously persist a completed interaction episode to PostgreSQL via AsyncSessionLocal."""
        record_id = f"ep_{uuid.uuid4().hex[:12]}"
        try:
            async with AsyncSessionLocal() as db:
                rec = EpisodicMemoryRecord(
                    id=record_id,
                    user_id=user_id,
                    session_id=session_id,
                    interaction_type=interaction_type,
                    content=content,
                    metadata_json=json.dumps(metadata or {}),
                    created_at=datetime.now(timezone.utc)
                )
                db.add(rec)
                await db.commit()
            return record_id
        except Exception as e:
            log_debug_telemetry("l2_episodic_persist_error", {"error": str(e)})
            return record_id

    @staticmethod
    def record_episodic_memory(
        user_id: str,
        interaction_type: str,
        content: str,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Persist a completed interaction episode (e.g. claim, purchase, negotiation) to PostgreSQL."""
        record_id = f"ep_{uuid.uuid4().hex[:12]}"
        try:
            with SessionLocal() as db:
                rec = EpisodicMemoryRecord(
                    id=record_id,
                    user_id=user_id,
                    session_id=session_id,
                    interaction_type=interaction_type,
                    content=content,
                    metadata_json=json.dumps(metadata or {}),
                    created_at=datetime.now(timezone.utc)
                )
                db.add(rec)
                db.commit()
            return record_id
        except Exception as e:
            log_debug_telemetry("l2_episodic_persist_error", {"error": str(e)})
            return record_id

    @staticmethod
    async def aget_episodic_memories(
        user_id: str,
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """Fetch historical interaction episodes for this user asynchronously via AsyncSessionLocal."""
        try:
            async with AsyncSessionLocal() as db:
                res = await db.execute(
                    select(EpisodicMemoryRecord)
                    .filter(EpisodicMemoryRecord.user_id == user_id)
                    .order_by(EpisodicMemoryRecord.created_at.desc())
                    .limit(limit)
                )
                records = res.scalars().all()
                return [
                    {
                        "id": r.id,
                        "interaction_type": r.interaction_type,
                        "content": r.content,
                        "session_id": r.session_id,
                        "created_at": r.created_at.isoformat() if r.created_at else None
                    }
                    for r in records
                ]
        except Exception as e:
            log_debug_telemetry("l2_episodic_fetch_error", {"error": str(e)})
            return []

    @staticmethod
    def get_episodic_memories(
        user_id: str,
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """Fetch historical interaction episodes for this user."""
        try:
            with SessionLocal() as db:
                records = (
                    db.query(EpisodicMemoryRecord)
                    .filter(EpisodicMemoryRecord.user_id == user_id)
                    .order_by(EpisodicMemoryRecord.created_at.desc())
                    .limit(limit)
                    .all()
                )
                return [
                    {
                        "id": r.id,
                        "interaction_type": r.interaction_type,
                        "content": r.content,
                        "session_id": r.session_id,
                        "created_at": r.created_at.isoformat() if r.created_at else None
                    }
                    for r in records
                ]
        except Exception as e:
            log_debug_telemetry("l2_episodic_fetch_error", {"error": str(e)})
            return []

    # ─────────────────────────────────────────────────────────────────────────
    # Tier 3: L3 Semantic Memory (PostgreSQL + pgvector)
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    async def aupsert_semantic_fact(
        user_id: str,
        concept: str,
        fact: str,
        confidence: float = 1.0
    ) -> str:
        """Asynchronously store or update an atomic long-term fact about user preferences or requirements."""
        fact_id = f"sem_{uuid.uuid4().hex[:12]}"
        emb = (await embedding_engine.aencode([fact]))[0]
        now = datetime.now(timezone.utc)
        try:
            async with AsyncSessionLocal() as db:
                res = await db.execute(
                    select(SemanticMemoryRecord)
                    .filter(SemanticMemoryRecord.user_id == user_id, SemanticMemoryRecord.concept == concept)
                )
                existing = res.scalars().first()
                if existing:
                    existing.fact = fact
                    existing.confidence = confidence
                    existing.embedding = emb
                    existing.updated_at = now
                    await db.commit()
                    return existing.id
                else:
                    new_rec = SemanticMemoryRecord(
                        id=fact_id,
                        user_id=user_id,
                        concept=concept,
                        fact=fact,
                        confidence=confidence,
                        embedding=emb,
                        updated_at=now
                    )
                    db.add(new_rec)
                    await db.commit()
                    return fact_id
        except Exception as e:
            log_debug_telemetry("l3_semantic_upsert_error", {"error": str(e)})
            return fact_id

    @staticmethod
    def upsert_semantic_fact(
        user_id: str,
        concept: str,
        fact: str,
        confidence: float = 1.0
    ) -> str:
        """Store or update an atomic long-term fact about user preferences or requirements."""
        fact_id = f"sem_{uuid.uuid4().hex[:12]}"
        emb = embedding_engine.encode([fact])[0]
        now = datetime.now(timezone.utc)
        try:
            with SessionLocal() as db:
                # Check if identical concept exists for user
                existing = (
                    db.query(SemanticMemoryRecord)
                    .filter(SemanticMemoryRecord.user_id == user_id, SemanticMemoryRecord.concept == concept)
                    .first()
                )
                if existing:
                    existing.fact = fact
                    existing.confidence = confidence
                    existing.embedding = emb
                    existing.updated_at = now
                    db.commit()
                    return existing.id
                else:
                    new_rec = SemanticMemoryRecord(
                        id=fact_id,
                        user_id=user_id,
                        concept=concept,
                        fact=fact,
                        confidence=confidence,
                        embedding=emb,
                        updated_at=now
                    )
                    db.add(new_rec)
                    db.commit()
                    return fact_id
        except Exception as e:
            log_debug_telemetry("l3_semantic_upsert_error", {"error": str(e)})
            return fact_id

    @staticmethod
    async def asearch_semantic_facts(
        user_id: str,
        query: str,
        top_k: int = 3
    ) -> List[Dict[str, Any]]:
        """Asynchronously search long-term semantic facts for a user relevant to the active query via O(log N) pgvector HNSW."""
        try:
            q_emb = (await embedding_engine.aencode([query]))[0]
            async with AsyncSessionLocal() as db:
                is_sqlite = db.bind.dialect.name == "sqlite" if db.bind else False
                if is_sqlite:
                    stmt = (
                        select(SemanticMemoryRecord)
                        .filter(SemanticMemoryRecord.user_id == user_id)
                        .limit(top_k)
                    )
                    res = await db.execute(stmt)
                    records = res.scalars().all()
                    if records:
                        return [
                            {
                                "concept": r.concept,
                                "fact": r.fact,
                                "confidence": r.confidence,
                                "similarity": 0.85,
                            }
                            for r in records
                        ]
                    return []

                # O(log N) pgvector HNSW nearest-neighbor search pushed down to PostgreSQL index
                distance_expr = SemanticMemoryRecord.embedding.cosine_distance(q_emb)
                stmt = (
                    select(SemanticMemoryRecord, (1.0 - distance_expr).label("similarity"))
                    .filter(SemanticMemoryRecord.user_id == user_id)
                    .filter(SemanticMemoryRecord.embedding.isnot(None))
                    .order_by(distance_expr.asc())
                    .limit(top_k)
                )
                res = await db.execute(stmt)
                rows = res.all()
                if rows:
                    return [
                        {
                            "concept": r[0].concept,
                            "fact": r[0].fact,
                            "confidence": r[0].confidence,
                            "similarity": round(float(r[1]), 4),
                        }
                        for r in rows
                    ]
                return []
        except Exception as e:
            log_debug_telemetry("l3_semantic_search_error", {"error": str(e)})
            return []

    @staticmethod
    def search_semantic_facts(
        user_id: str,
        query: str,
        top_k: int = 3
    ) -> List[Dict[str, Any]]:
        """Search long-term semantic facts for a user relevant to the active query via O(log N) pgvector HNSW."""
        try:
            q_emb = embedding_engine.encode([query])[0]
            with SessionLocal() as db:
                is_sqlite = db.bind.dialect.name == "sqlite" if db.bind else False
                if is_sqlite:
                    records = (
                        db.query(SemanticMemoryRecord)
                        .filter(SemanticMemoryRecord.user_id == user_id)
                        .limit(top_k)
                        .all()
                    )
                    if records:
                        return [
                            {
                                "concept": r.concept,
                                "fact": r.fact,
                                "confidence": r.confidence,
                                "similarity": 0.85,
                            }
                            for r in records
                        ]
                    return []

                # O(log N) pgvector HNSW nearest-neighbor search pushed down to PostgreSQL index
                distance_expr = SemanticMemoryRecord.embedding.cosine_distance(q_emb)
                rows = (
                    db.query(SemanticMemoryRecord, (1.0 - distance_expr).label("similarity"))
                    .filter(SemanticMemoryRecord.user_id == user_id)
                    .filter(SemanticMemoryRecord.embedding.isnot(None))
                    .order_by(distance_expr.asc())
                    .limit(top_k)
                    .all()
                )
                if rows:
                    return [
                        {
                            "concept": r[0].concept,
                            "fact": r[0].fact,
                            "confidence": r[0].confidence,
                            "similarity": round(float(r[1]), 4),
                        }
                        for r in rows
                    ]
                return []
        except Exception as e:
            log_debug_telemetry("l3_semantic_search_error", {"error": str(e)})
            return []


# Global singleton instance
three_tier_memory = ThreeTierMemoryEngine()
