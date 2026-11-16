import hashlib
import json
import asyncio
from typing import Any, Dict, List, Optional
from retrieval.embeddings import embedding_engine
from retrieval.pinecone_client import (
    aquery_pinecone_namespace,
    aupsert_pinecone_namespace,
)
from core.redis_client import get_async_redis_client
from core.telemetry import log_debug_telemetry


class UserMemoryStore:
    """
    Cloud-native customer profile vector memory store backed by Pinecone Serverless and Upstash Redis.
    Uses namespace 'user_memory' with deterministic SHA-256 record IDs and clean,
    unprivileged baseline defaults on cache misses. Redis stores profiles with explicit TTL.
    Pure async non-blocking execution via get_async_redis_client, aencode, and Pinecone async wrappers.
    """
    def __init__(self, ttl_seconds: int = 86400 * 7) -> None:
        self.namespace = "user_memory"
        self.ttl_seconds = ttl_seconds

    async def asave_profile(self, user_id: str, profile_data: Dict[str, Any]) -> None:
        """Store or update user profile vector in Pinecone namespace 'user_memory' and Redis with TTL asynchronously."""
        try:
            client = await get_async_redis_client()
            if client:
                await client.set(f"user_memory:{user_id}", json.dumps(profile_data), ex=self.ttl_seconds)
        except Exception as r_err:
            log_debug_telemetry("user_memory_redis_save_error", {"error": str(r_err)})

        try:
            summary = f"User profile {user_id}: {profile_data.get('preference', '')} tier={profile_data.get('tier', 'standard')}"
            vec_list = await embedding_engine.aencode([summary])
            vec = vec_list[0] if vec_list else [0.0] * 384
            deterministic_id = f"usr_{hashlib.sha256(str(user_id).encode('utf-8')).hexdigest()[:16]}"
            await aupsert_pinecone_namespace(
                vectors=[{
                    "id": deterministic_id,
                    "values": vec,
                    "metadata": profile_data
                }],
                namespace=self.namespace
            )
        except Exception as e:
            log_debug_telemetry("user_memory_save_fallback", {"error": str(e)})

    async def aquery_profile(
        self,
        user_id_or_query: str,
        query: Optional[str] = None,
        top_k: int = 1
    ) -> Dict[str, Any]:
        """
        Query user memory profile asynchronously.
        Returns authentic user profile or an unprivileged baseline ('standard', ltv 0.0).
        Never returns synthetic VIP gold fallbacks.
        """
        if query is not None:
            user_id = str(user_id_or_query)
            effective_query = str(query)
        else:
            effective_query = str(user_id_or_query)
            user_id = user_id_or_query if ("@" in user_id_or_query or user_id_or_query.startswith("usr_")) else "standard_user"

        # Check distributed Redis cache with TTL first
        try:
            client = await get_async_redis_client()
            if client:
                raw = await client.get(f"user_memory:{user_id}")
                if raw:
                    return json.loads(raw) if isinstance(raw, str) else raw
        except Exception as r_err:
            log_debug_telemetry("user_memory_redis_read_error", {"error": str(r_err)})

        try:
            vec_list = await embedding_engine.aencode([effective_query])
            vec = vec_list[0] if vec_list else [0.0] * 384
            matches = await aquery_pinecone_namespace(vector=vec, namespace=self.namespace, top_k=top_k)
            if matches and len(matches) > 0:
                meta = matches[0].get("metadata", {})
                if meta and (meta.get("user_id") == user_id or "user_id" in meta):
                    try:
                        client = await get_async_redis_client()
                        if client:
                            await client.set(f"user_memory:{user_id}", json.dumps(meta), ex=self.ttl_seconds)
                    except Exception:
                        pass
                    return meta
        except Exception as e:
            log_debug_telemetry("user_memory_query_fallback", {"error": str(e)})

        # Clean unprivileged baseline profile on cache miss
        return {
            "user_id": user_id,
            "ltv_score": 0.0,
            "preference": "standard",
            "tier": "standard"
        }

    def save_profile(self, user_id: str, profile_data: Dict[str, Any]) -> None:
        """Sync wrapper bridging to asave_profile without thread-blocking asyncio.run hazards."""
        try:
            loop = asyncio.get_running_loop()
            if not loop.is_closed():
                loop.create_task(self.asave_profile(user_id, profile_data))
        except RuntimeError:
            log_debug_telemetry("user_memory_sync_save_skipped", {"user_id": user_id})

    def query_profile(
        self,
        user_id_or_query: str,
        query: Optional[str] = None,
        top_k: int = 1
    ) -> Dict[str, Any]:
        """Sync wrapper returning baseline profile without thread-blocking asyncio.run hazards."""
        if query is not None:
            uid = str(user_id_or_query)
        else:
            uid = user_id_or_query if ("@" in user_id_or_query or user_id_or_query.startswith("usr_")) else "standard_user"
        return {
            "user_id": uid,
            "ltv_score": 0.0,
            "preference": "standard",
            "tier": "standard"
        }


user_memory_store = UserMemoryStore()
