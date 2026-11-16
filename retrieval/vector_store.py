import os
import json
import asyncio
from typing import Any, Dict, List, Optional
import numpy as np
import httpx
from fastapi import HTTPException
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


class VectorStoreService:
    """
    Production-grade Serverless Vector Store Service.
    Supports:
    - Supabase pgvector (via SQLAlchemy AsyncSessionLocal on knowledge_embeddings table)
    - Pinecone (via PINECONE_API_KEY and PINECONE_INDEX_HOST)
    - Upstash Vector (via UPSTASH_VECTOR_REST_URL and UPSTASH_VECTOR_REST_TOKEN)
    - In-Memory Zero-Disk Fallback
    """

    def __init__(self, collection_name: str = "knowledge_embeddings") -> None:
        self.collection_name = collection_name
        self.pinecone_api_key = os.environ.get("PINECONE_API_KEY")
        self.pinecone_host = os.environ.get("PINECONE_INDEX_HOST")
        self.upstash_url = os.environ.get("UPSTASH_VECTOR_REST_URL")
        self.upstash_token = os.environ.get("UPSTASH_VECTOR_REST_TOKEN")
        self._memory_store: Dict[str, Dict[str, Any]] = {}
        self._ephemeral_client = None
        self._ephemeral_collection = None

    def _get_ephemeral_collection(self):
        if os.getenv("ENVIRONMENT") == "production":
            return None
        if self._ephemeral_collection is None:
            try:
                import chromadb
                self._ephemeral_client = chromadb.EphemeralClient()
                self._ephemeral_collection = self._ephemeral_client.get_or_create_collection(
                    name=self.collection_name,
                    metadata={"hnsw:space": "cosine"}
                )
            except Exception:
                pass
        return self._ephemeral_collection

    async def _upsert_pgvector(self, documents: List[str], metadatas: List[Dict[str, Any]], ids: List[str], embeddings: List[List[float]]) -> bool:
        """Upsert records into Supabase knowledge_embeddings table."""
        async with AsyncSessionLocal() as session:
            async with session.begin():
                for doc_id, doc, meta, emb in zip(ids, documents, metadatas, embeddings):
                    emb_str = f"[{','.join(str(float(x)) for x in emb)}]"
                    meta_str = json.dumps(meta) if isinstance(meta, dict) else "{}"
                    sql = text("""
                        INSERT INTO knowledge_embeddings (id, content, metadata, embedding, updated_at)
                        VALUES (:id, :content, :metadata::jsonb, :embedding::vector, NOW())
                        ON CONFLICT (id) DO UPDATE SET
                            content = EXCLUDED.content,
                            metadata = EXCLUDED.metadata,
                            embedding = EXCLUDED.embedding,
                            updated_at = NOW();
                    """)
                    await session.execute(sql, {
                        "id": doc_id,
                        "content": doc,
                        "metadata": meta_str,
                        "embedding": emb_str
                    })
            await session.commit()
        return True

    async def _query_pgvector(self, query_vector: List[float], top_k: int = 5) -> List[Dict[str, Any]]:
        """Query nearest neighbors via pgvector cosine distance operator (<=>)."""
        emb_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
        async with AsyncSessionLocal() as session:
            sql = text("""
                SELECT id, content, metadata, 1 - (embedding <=> :embedding::vector) as similarity
                FROM knowledge_embeddings
                WHERE embedding IS NOT NULL
                ORDER BY embedding <=> :embedding::vector ASC
                LIMIT :limit;
            """)
            result = await session.execute(sql, {"embedding": emb_str, "limit": top_k})
            rows = result.fetchall()
            return [
                {
                    "id": str(r[0]),
                    "document": str(r[1]),
                    "metadata": r[2] if isinstance(r[2], dict) else json.loads(str(r[2])) if r[2] else {},
                    "score": round(float(r[3]), 4)
                }
                for r in rows
            ]

    def upsert_documents(self, documents: List[str], metadatas: List[Dict[str, Any]], ids: List[str]) -> bool:
        with ExecutionTimer(f"vector_store_upsert_{len(ids)}_docs"):
            try:
                embeddings = embedding_engine.encode(documents)
                if isinstance(embeddings, np.ndarray):
                    embeddings_list = embeddings.tolist()
                else:
                    embeddings_list = [[float(v) for v in vec] for vec in embeddings]

                # 1. Supabase pgvector if PostgreSQL configured
                if os.environ.get("DATABASE_URL") and "postgres" in os.environ.get("DATABASE_URL", "").lower():
                    try:
                        from database.models import SessionLocal
                        with SessionLocal() as session:
                            for doc_id, doc, meta, emb in zip(ids, documents, metadatas, embeddings_list):
                                emb_str = f"[{','.join(str(float(x)) for x in emb)}]"
                                meta_str = json.dumps(meta) if isinstance(meta, dict) else "{}"
                                sql = text("""
                                    INSERT INTO knowledge_embeddings (id, content, metadata, embedding, updated_at)
                                    VALUES (:id, :content, :metadata::jsonb, :embedding::vector, NOW())
                                    ON CONFLICT (id) DO UPDATE SET
                                        content = EXCLUDED.content,
                                        metadata = EXCLUDED.metadata,
                                        embedding = EXCLUDED.embedding,
                                        updated_at = NOW();
                                """)
                                session.execute(sql, {
                                    "id": doc_id,
                                    "content": doc,
                                    "metadata": meta_str,
                                    "embedding": emb_str
                                })
                            session.commit()
                        log_debug_telemetry("pgvector_upsert_success", {"count": len(ids)})
                        return True
                    except Exception as pg_err:
                        log_debug_telemetry("pgvector_upsert_fallback", {"error": str(pg_err)})

                # 2. Pinecone Serverless Vector Storage
                if get_pinecone_index() is not None:
                    vectors = []
                    for i in range(len(ids)):
                        meta = dict(metadatas[i]) if i < len(metadatas) else {}
                        meta["document"] = documents[i]
                        vectors.append({
                            "id": ids[i],
                            "values": embeddings_list[i],
                            "metadata": meta
                        })
                    if upsert_pinecone_namespace(vectors, namespace=self.collection_name):
                        log_debug_telemetry("pinecone_upsert_success", {"count": len(ids)})
                        return True

                # 3. Upstash Vector Storage
                if self.upstash_url and self.upstash_token:
                    url = f"{self.upstash_url.rstrip('/')}/upsert"
                    headers = {
                        "Authorization": f"Bearer {self.upstash_token}",
                        "Content-Type": "application/json"
                    }
                    records = []
                    for i in range(len(ids)):
                        meta = dict(metadatas[i]) if i < len(metadatas) else {}
                        meta["document"] = documents[i]
                        records.append({
                            "id": ids[i],
                            "vector": embeddings_list[i],
                            "metadata": meta
                        })
                    with httpx.Client(timeout=10.0) as client:
                        resp = client.post(url, headers=headers, json=records)
                        resp.raise_for_status()
                    log_debug_telemetry("upstash_vector_upsert_success", {"count": len(ids)})
                    return True

                # 4. Zero-Disk In-Memory Fallback strictly for test environments
                if os.getenv("ENVIRONMENT") == "production":
                    raise HTTPException(status_code=503, detail="Vector store service unavailable: database offline")

                for doc_id, doc, meta, emb in zip(ids, documents, metadatas, embeddings_list):
                    self._memory_store[doc_id] = {
                        "id": doc_id,
                        "document": doc,
                        "metadata": meta,
                        "vector": emb
                    }
                log_debug_telemetry("in_memory_vector_upsert_success", {"count": len(ids)})
                return True
            except HTTPException:
                raise
            except Exception as e:
                log_debug_telemetry("vector_store_upsert_failure", {"error": str(e)})
                if os.getenv("ENVIRONMENT") == "production":
                    raise HTTPException(status_code=503, detail=f"Vector store service failure: {str(e)}")
                raise e

    def query(self, query_text: str, top_k: int = 5) -> List[Dict[str, Any]]:
        with ExecutionTimer("vector_store_query"):
            try:
                query_vector = embedding_engine.encode([query_text])[0]
                if hasattr(query_vector, "tolist"):
                    query_vector_list = query_vector.tolist()
                else:
                    query_vector_list = [float(v) for v in query_vector]

                # 1. Supabase pgvector if PostgreSQL configured
                if os.environ.get("DATABASE_URL") and "postgres" in os.environ.get("DATABASE_URL", "").lower():
                    try:
                        from database.models import SessionLocal
                        emb_str = f"[{','.join(str(float(x)) for x in query_vector_list)}]"
                        with SessionLocal() as session:
                            sql = text("""
                                SELECT id, content, metadata, 1 - (embedding <=> :embedding::vector) as similarity
                                FROM knowledge_embeddings
                                WHERE embedding IS NOT NULL
                                ORDER BY embedding <=> :embedding::vector ASC
                                LIMIT :limit;
                            """)
                            result = session.execute(sql, {"embedding": emb_str, "limit": top_k})
                            rows = result.fetchall()
                            results = [
                                {
                                    "id": str(r[0]),
                                    "document": str(r[1]),
                                    "metadata": r[2] if isinstance(r[2], dict) else json.loads(str(r[2])) if r[2] else {},
                                    "score": round(float(r[3]), 4)
                                }
                                for r in rows
                            ]
                            if results:
                                return results
                    except Exception as pg_err:
                        log_debug_telemetry("pgvector_query_fallback", {"error": str(pg_err)})

                # 2. Pinecone Serverless Vector Search
                pc_results = query_pinecone_namespace(query_vector_list, namespace=self.collection_name, top_k=top_k)
                if pc_results:
                    return [
                        {
                            "id": str(r.get("id")),
                            "document": r.get("metadata", {}).get("document", ""),
                            "metadata": {k: v for k, v in r.get("metadata", {}).items() if k != "document"},
                            "score": float(r.get("score", 0.0))
                        }
                        for r in pc_results
                    ]

                # 3. Upstash Vector Search
                if self.upstash_url and self.upstash_token:
                    url = f"{self.upstash_url.rstrip('/')}/query"
                    headers = {
                        "Authorization": f"Bearer {self.upstash_token}",
                        "Content-Type": "application/json"
                    }
                    payload = {
                        "vector": query_vector_list,
                        "topK": top_k,
                        "includeMetadata": True
                    }
                    with httpx.Client(timeout=10.0) as client:
                        resp = client.post(url, headers=headers, json=payload)
                        resp.raise_for_status()
                        results = resp.json().get("result", [])
                        return [
                            {
                                "id": r.get("id"),
                                "document": r.get("metadata", {}).get("document", ""),
                                "metadata": {k: v for k, v in r.get("metadata", {}).items() if k != "document"},
                                "score": float(r.get("score", 0.0))
                            }
                            for r in results
                        ]

                # 4. Zero-Disk In-Memory Search (strictly for test environments)
                if os.getenv("ENVIRONMENT") == "production":
                    raise HTTPException(status_code=503, detail="Vector search service unavailable: database offline")

                matches = []
                q_vec = np.array(query_vector_list, dtype=np.float32)
                for doc_id, item in self._memory_store.items():
                    d_vec = np.array(item["vector"], dtype=np.float32)
                    sim = float(np.dot(q_vec, d_vec))
                    matches.append({
                        "id": doc_id,
                        "document": item["document"],
                        "metadata": item["metadata"],
                        "score": round(max(0.0, min(1.0, sim)), 4)
                    })
                matches.sort(key=lambda x: x["score"], reverse=True)
                return matches[:top_k]
            except HTTPException:
                raise
            except Exception as e:
                log_debug_telemetry("vector_store_query_failure", {"error": str(e)})
                if os.getenv("ENVIRONMENT") == "production":
                    raise HTTPException(status_code=503, detail=f"Vector search service failure: {str(e)}")
                return []

    def query_similar(self, query: str = "", query_text: str = "", top_k: int = 5) -> List[Dict[str, Any]]:
        return self.query(query_text=query_text or query, top_k=top_k)


vector_store = VectorStoreService()
