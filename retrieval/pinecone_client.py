import os
import asyncio
import logging
from typing import Any, Dict, List, Optional
from core.config import settings
from core.telemetry import log_debug_telemetry

logger = logging.getLogger(__name__)

_pinecone_index = None


def get_pinecone_index(index_name: Optional[str] = None):
    """
    Returns an active Pinecone Serverless Index instance.
    Directly caches index reference without blocking on control plane list_indexes().
    Raises hard RuntimeError if PINECONE_API_KEY is unconfigured or connection fails (Zero-Mock Policy).
    """
    global _pinecone_index
    if _pinecone_index is not None:
        return _pinecone_index

    api_key = (
        getattr(settings, "pinecone_api_key", None)
        or os.environ.get("PINECONE_API_KEY", "")
    ).strip()

    if not api_key:
        raise RuntimeError("PINECONE_API_KEY is missing or empty. Cannot connect to vector database.")

    target_name = (
        index_name
        or getattr(settings, "pinecone_index_name", None)
        or os.environ.get("PINECONE_INDEX_NAME", "agentic-commerce")
    ).strip()

    try:
        from pinecone import Pinecone

        pc = Pinecone(api_key=api_key)
        _pinecone_index = pc.Index(target_name)
        logger.info(f"Connected to Pinecone Serverless Index '{target_name}'.")
        return _pinecone_index
    except Exception as e:
        log_debug_telemetry("pinecone_connect_error", {"error": str(e)})
        raise RuntimeError(f"Pinecone Serverless connection failed for index '{target_name}': {e}") from e


def query_pinecone_namespace(
    vector: List[float],
    namespace: str,
    top_k: int = 5,
    filter_dict: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Query Pinecone vectors partitioned by namespace ('catalog' or 'policies').
    Returns formatted results list with id, score, and metadata.
    Raises RuntimeError on failure.
    """
    index = get_pinecone_index()

    try:
        kwargs: Dict[str, Any] = {
            "vector": vector,
            "top_k": top_k,
            "namespace": namespace,
            "include_metadata": True,
        }
        if filter_dict:
            kwargs["filter"] = filter_dict

        resp = index.query(**kwargs)
        matches = resp.get("matches", []) if isinstance(resp, dict) else getattr(resp, "matches", [])
        results = []
        for m in matches:
            if isinstance(m, dict):
                m_id = m.get("id")
                m_score = float(m.get("score", 0.0))
                m_meta = m.get("metadata", {})
            elif hasattr(m, "to_dict"):
                m_d = m.to_dict()
                m_id = m_d.get("id")
                m_score = float(m_d.get("score", 0.0))
                m_meta = m_d.get("metadata", {})
            else:
                m_id = getattr(m, "id", None)
                m_score = float(getattr(m, "score", 0.0))
                m_meta = getattr(m, "metadata", {}) or {}
            results.append({
                "id": m_id,
                "score": m_score,
                "metadata": m_meta,
            })
        return results
    except Exception as e:
        log_debug_telemetry("pinecone_query_error", {"namespace": namespace, "error": str(e)})
        raise RuntimeError(f"Pinecone query in namespace '{namespace}' failed: {e}") from e


def upsert_pinecone_namespace(
    vectors: List[Dict[str, Any]],
    namespace: str,
    batch_size: int = 100,
) -> bool:
    """
    Batch upsert vector records into Pinecone partitioned by namespace.
    Raises RuntimeError on failure.
    """
    index = get_pinecone_index()

    try:
        for i in range(0, len(vectors), batch_size):
            batch = vectors[i:i + batch_size]
            index.upsert(vectors=batch, namespace=namespace)
        log_debug_telemetry("pinecone_upsert_success", {"namespace": namespace, "count": len(vectors)})
        return True
    except Exception as e:
        log_debug_telemetry("pinecone_upsert_error", {"namespace": namespace, "error": str(e)})
        raise RuntimeError(f"Pinecone batch upsert in namespace '{namespace}' failed: {e}") from e


upsert_pinecone_records = upsert_pinecone_namespace


async def aquery_pinecone_namespace(
    vector: List[float],
    namespace: str,
    top_k: int = 5,
    filter_dict: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Non-blocking async query wrapper offloaded via asyncio.to_thread."""
    return await asyncio.to_thread(
        query_pinecone_namespace,
        vector=vector,
        namespace=namespace,
        top_k=top_k,
        filter_dict=filter_dict
    )


async def aupsert_pinecone_namespace(
    vectors: List[Dict[str, Any]],
    namespace: str,
    batch_size: int = 100,
) -> bool:
    """Non-blocking async batch upsert wrapper offloaded via asyncio.to_thread."""
    return await asyncio.to_thread(
        upsert_pinecone_namespace,
        vectors=vectors,
        namespace=namespace,
        batch_size=batch_size
    )


aupsert_pinecone_records = aupsert_pinecone_namespace
