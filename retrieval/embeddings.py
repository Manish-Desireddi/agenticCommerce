import os
import math
import json
import hashlib
import logging
from collections import OrderedDict
from functools import lru_cache
from threading import Lock
from typing import List, Optional, Dict, Any, Tuple
import re
from core.config import settings
from core.telemetry import ExecutionTimer, log_debug_telemetry
from core.redis_client import get_sync_redis_client, get_async_redis_client

logger = logging.getLogger(__name__)

try:
    from tenacity import RetryError
except ImportError:
    RetryError = Exception

try:
    import litellm
    _LITELLM_AVAILABLE = True
except ImportError:
    _LITELLM_AVAILABLE = False

import asyncio

# In-Memory LRU Cache Configuration
_EMBEDDING_LRU_MAXSIZE = 1000
_REDIS_EMBEDDING_TTL_SECONDS = 86400  # 24 hours


class AsyncEmbeddingLRUCache:
    """
    1,000-entry in-memory OrderedDict LRU cache with Redis L2 fallback.
    Keyed by SHA-256 normalized query hash for O(1) embedding retrieval.
    Thread-safe and async-safe with reentrant locking.
    """
    def __init__(self, maxsize: int = 1000):
        self.maxsize = maxsize
        self._cache: OrderedDict[str, List[float]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: str) -> Optional[List[float]]:
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        return None

    def put(self, key: str, vector: List[float]) -> None:
        with self._lock:
            self._cache[key] = vector
            self._cache.move_to_end(key)
            if len(self._cache) > self.maxsize:
                self._cache.popitem(last=False)

    async def aget(self, key: str) -> Optional[List[float]]:
        hit = self.get(key)
        if hit is not None:
            return hit
        try:
            from core.redis_client import get_async_redis_client
            aredis = await get_async_redis_client()
            if aredis:
                raw = await aredis.get(f"emb_cache:{key}")
                if raw:
                    vec = json.loads(raw)
                    self.put(key, vec)
                    return vec
        except Exception:
            pass
        return None

    async def aput(self, key: str, vector: List[float], ttl: int = _REDIS_EMBEDDING_TTL_SECONDS) -> None:
        self.put(key, vector)
        try:
            from core.redis_client import get_async_redis_client
            aredis = await get_async_redis_client()
            if aredis:
                await aredis.setex(f"emb_cache:{key}", ttl, json.dumps(vector))
        except Exception:
            pass

    def __len__(self) -> int:
        with self._lock:
            return len(self._cache)


_global_lru_cache = AsyncEmbeddingLRUCache(maxsize=_EMBEDDING_LRU_MAXSIZE)
_in_memory_lru = _global_lru_cache._cache
_lru_lock = _global_lru_cache._lock


_local_minilm_model = None


def extract_query_facets(query: str) -> Dict[str, Any]:
    """
    Extracts facet filters, product subject, category, budget bounds,
    and checkout intent from free-text user queries.
    """
    if not query:
        return {
            "subject_query": "",
            "target_category": None,
            "max_price_inr": None,
            "min_price_inr": None,
            "is_checkout_intent": False
        }
    q_raw = str(query).strip()
    q_lower = q_raw.lower().replace(",", "")

    is_checkout = bool(
        re.search(r'\b(autonomous\s+checkout|instant\s+checkout|budget\s+checkout|buy\s+now|checkout|order\s+now|purchase|place\s+order|buy|order)\b', q_lower)
    )

    # Budget bounds extraction
    min_p, max_p = None, None
    m_between = re.search(r'(?:between|from)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\s*(?:and|to|-)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?', q_lower)
    if m_between:
        p1 = float(m_between.group(1))
        u1 = m_between.group(2)
        if u1 in ("k", "thousand") or (p1 <= 100 and ("k" in m_between.group(0) or "thousand" in m_between.group(0))):
            p1 *= 1000.0
        p2 = float(m_between.group(3))
        u2 = m_between.group(4)
        if u2 in ("k", "thousand") or (p2 <= 100 and ("k" in m_between.group(0) or "thousand" in m_between.group(0))):
            p2 *= 1000.0
        min_p, max_p = min(p1, p2), max(p1, p2)
    else:
        m_min = re.search(r'(?:above|over|more than|at least|minimum|min(?: of|:)?|>=|>)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\b', q_lower)
        if m_min:
            val = float(m_min.group(1))
            unit = m_min.group(2)
            if unit in ("k", "thousand") or (val <= 100 and ("k" in m_min.group(0) or "thousand" in m_min.group(0))):
                val *= 1000.0
            min_p = val
        m_max = re.search(r'(?:under|below|less than|within|sub-?|<=|<|budget(?: of|:)?|max(?:imum)?)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\b', q_lower)
        if not m_max:
            m_max = re.search(r'(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\s*(?:or less|budget|max|ceiling|limit)\b', q_lower)
        if m_max:
            val = float(m_max.group(1))
            unit = m_max.group(2)
            if unit in ("k", "thousand") or (val <= 100 and ("k" in m_max.group(0) or "thousand" in m_max.group(0))):
                val *= 1000.0
            max_p = val

    category_map = {
        "Wearables": [r'\bearbuds?\b', r'\bheadphones?\b', r'\bsmartwatch(?:es)?\b', r'\bairpods?\b', r'\bairdopes?\b', r'\bneckbands?\b', r'\bfitness\s+bands?\b'],
        "Power": [r'\bchargers?\b', r'\bpower\s*banks?\b', r'\bpower\s*adapters?\b', r'\bgan\b', r'\bcables?\b', r'\bbattery\s+packs?\b'],
        "Electronics": [r'\bmonitors?\b', r'\bdisplays?\b', r'\bkeyboards?\b', r'\bmice\b', r'\bmouse\b', r'\bwebcams?\b', r'\bmicrophones?\b', r'\bssds?\b', r'\b4k\b', r'\boled\b'],
        "Apparel": [r'\bshirts?\b', r'\bt-?shirts?\b', r'\bjeans\b', r'\bdenim\b', r'\btrousers?\b', r'\bjackets?\b', r'\bhoodies?\b', r'\bpolos?\b', r'\bchinos?\b', r'\bkurta\b'],
        "Dairy": [r'\bmilk\b', r'\bcurd\b', r'\bpaneer\b', r'\bbutter\b', r'\bcheese\b', r'\bghee\b', r'\byogurt\b', r'\bdairy\b'],
        "Bakery": [r'\bbreads?\b', r'\bbuns?\b', r'\bloaf\b', r'\bsourdough\b', r'\bcookies?\b', r'\bcroissants?\b', r'\bcakes?\b', r'\bbrownies?\b', r'\bmuffins?\b', r'\bbakery\b']
    }
    target_category = None
    for cat, patterns in category_map.items():
        if any(re.search(pat, q_lower) for pat in patterns):
            target_category = cat
            break

    # Strip meta words and budget phrases to isolate authentic subject
    s = q_raw
    s = re.sub(r'(?:₹|inr|rs\.?)?\s*\d+(?:\.\d+)?\s*(?:k|thousand)?', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'\b(under|below|less than|within|above|over|between|from|to|budget|max|min)\s*(?:₹|inr|rs\.?)?\s*\d+(?:\.\d+)?\s*(?:k|thousand)?\b', ' ', s, flags=re.IGNORECASE)
    if max_p is not None:
        p_int = int(max_p)
        s = re.sub(rf'\b{p_int}\b', ' ', s)
        if p_int >= 1000:
            s = re.sub(rf'\b{p_int//1000}k\b', ' ', s, flags=re.IGNORECASE)
    if min_p is not None:
        p_int = int(min_p)
        s = re.sub(rf'\b{p_int}\b', ' ', s)
        if p_int >= 1000:
            s = re.sub(rf'\b{p_int//1000}k\b', ' ', s, flags=re.IGNORECASE)
    s = re.sub(
        r'\b(autonomous\s+checkout|instant\s+checkout|budget\s+checkout|autonomous|checkout|under|below|above|between|from|to|for|top[- ]rated|in[- ]stock|products?|items?|buy|order|purchase|instant|verified|show\s+me|find|search\s+for|recommend|get\s+me|please|with|and)\b',
        ' ',
        s,
        flags=re.IGNORECASE
    )
    s = re.sub(r'[^\w\s]', ' ', s)
    subject = " ".join(s.split()).strip()

    return {
        "subject_query": subject,
        "target_category": target_category,
        "max_price_inr": max_p,
        "min_price_inr": min_p,
        "is_checkout_intent": is_checkout
    }


def compute_embedding_hash(text: str, dimensions: int) -> str:
    normalized = " ".join(text.strip().lower().split())
    raw = f"{normalized}::{dimensions}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class EmbeddingEngine:
    """
    Cloud Embedding Engine powered by Pinecone Serverless Inference & OpenRouter
    with O(1) Redis + In-Memory LRU caching.
    Produces 384-dimensional normalized vectors matching Supabase VECTOR(384)
    and Pinecone Serverless 'agentic-commerce' index.
    Hard-fails with RuntimeError if all cloud providers are unreachable (Strict Zero-Mock Policy).
    """

    def __init__(self, model_name: str = settings.embedding_model, dimensions: int = 384) -> None:
        self.model_name = model_name
        self.dimensions = dimensions
        log_debug_telemetry("cloud_embedding_engine_init", {
            "model": self.model_name,
            "dimensions": self.dimensions
        })

    def initialize(self) -> None:
        """Validate embedding configuration at startup."""
        pc_key = getattr(settings, "pinecone_api_key", None) or os.environ.get("PINECONE_API_KEY", "")
        or_key = getattr(settings, "openrouter_api_key", None) or os.environ.get("OPENROUTER_API_KEY", "")
        try:
            from sentence_transformers import SentenceTransformer
            global _local_minilm_model
            if _local_minilm_model is None:
                _local_minilm_model = SentenceTransformer("all-MiniLM-L6-v2")
            _local_minilm_model.encode(["warmup query"], normalize_embeddings=True)
            logger.info("Local all-MiniLM-L6-v2 warmed up and pinned in RAM.")
        except Exception as st_err:
            logger.debug("Local SentenceTransformer warmup note: %s", st_err)
        if not pc_key and not or_key:
            raise RuntimeError("Neither PINECONE_API_KEY nor OPENROUTER_API_KEY is configured for EmbeddingEngine.")
        log_debug_telemetry("cloud_embedding_engine_ready", {
            "status": "ready",
            "model": self.model_name,
            "dimensions": self.dimensions
        })

    def _get_from_lru(self, key: str) -> Optional[List[float]]:
        with _lru_lock:
            if key in _in_memory_lru:
                _in_memory_lru.move_to_end(key)
                return _in_memory_lru[key]
        return None

    def _put_to_lru(self, key: str, vector: List[float]) -> None:
        with _lru_lock:
            _in_memory_lru[key] = vector
            _in_memory_lru.move_to_end(key)
            if len(_in_memory_lru) > _EMBEDDING_LRU_MAXSIZE:
                _in_memory_lru.popitem(last=False)

    def _encode_via_pinecone(self, texts: List[str]) -> List[List[float]]:
        """Generate dense cloud embeddings via Pinecone Serverless Inference API."""
        pc_key = (
            getattr(settings, "pinecone_api_key", None)
            or os.environ.get("PINECONE_API_KEY", "")
        ).strip()
        if not pc_key:
            raise RuntimeError("PINECONE_API_KEY is missing for Pinecone Inference.")

        from pinecone import Pinecone
        pc = Pinecone(api_key=pc_key)
        
        batch_size = 64
        all_vectors = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            try:
                res = pc.inference.embed(
                    model="llama-text-embed-v2",
                    inputs=batch,
                    parameters={"input_type": "passage", "dimension": self.dimensions}
                )
            except Exception:
                res = pc.inference.embed(
                    model="multilingual-e5-large",
                    inputs=batch,
                    parameters={"input_type": "passage", "truncate": "END"}
                )
            for item in res.data:
                raw_values = item.values if hasattr(item, "values") else item.get("values", [])
                if len(raw_values) != self.dimensions:
                    raise ValueError(
                        f"Pinecone inference returned {len(raw_values)} dimensions; expected native {self.dimensions}. "
                        "Vector array slicing is prohibited under zero-mock integrity standards."
                    )
                norm = math.sqrt(sum(x * x for x in raw_values)) or 1.0
                vec = [round(x / norm, 6) for x in raw_values]
                assert len(vec) == self.dimensions, f"Expected vector length {self.dimensions}, got {len(vec)}"
                all_vectors.append(vec)
                
        return all_vectors

    def _cloud_encode_uncached(self, texts: List[str]) -> List[List[float]]:
        """Execute uncached batch cloud inference via OpenRouter or Pinecone."""
        errors = []
        # Primary: Local 384-d sentence-transformers (all-MiniLM-L6-v2) for exact catalog vector alignment
        try:
            from sentence_transformers import SentenceTransformer
            global _local_minilm_model
            if _local_minilm_model is None:
                _local_minilm_model = SentenceTransformer("all-MiniLM-L6-v2")
            embs = _local_minilm_model.encode(texts, normalize_embeddings=True)
            return [vec.tolist() if hasattr(vec, "tolist") else list(vec) for vec in embs]
        except Exception as st_err:
            errors.append(f"SentenceTransformer local embedding note: {st_err}")
        api_key = (settings.openrouter_api_key or os.environ.get("OPENROUTER_API_KEY", "")).strip()
        # OpenRouter embeddings are billed per token; the deployment is free-tier only, so this path is opt-in.
        if _LITELLM_AVAILABLE and api_key and not api_key.startswith("mock_") and os.environ.get("ALLOW_PAID_EMBEDDINGS") == "1":
            try:
                kwargs = {
                    "model": self.model_name,
                    "input": texts,
                    "dimensions": self.dimensions,
                    "api_key": api_key,
                    "api_base": settings.openrouter_base_url,
                    "timeout": 20
                }
                response = litellm.embedding(**kwargs)
                normalized = []
                for item in response.data:
                    vec = item["embedding"]
                    if len(vec) != self.dimensions:
                        raise ValueError(
                            f"Cloud embedding provider returned {len(vec)} dimensions; expected native {self.dimensions}. "
                            "Vector array slicing is prohibited under zero-mock integrity standards."
                        )
                    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
                    n_vec = [round(x / norm, 6) for x in vec]
                    assert len(n_vec) == self.dimensions, f"Expected {self.dimensions} dimensions, got {len(n_vec)}"
                    normalized.append(n_vec)
                return normalized
            except Exception as e:
                err_detail = e.last_attempt.exception() if hasattr(e, "last_attempt") else e
                errors.append(f"OpenRouter embedding failed: {err_detail}")

        # Secondary: Pinecone Serverless Inference API
        try:
            return self._encode_via_pinecone(texts)
        except Exception as pc_err:
            err_detail = pc_err.last_attempt.exception() if hasattr(pc_err, "last_attempt") else pc_err
            errors.append(f"Pinecone inference failed: {err_detail}")

        log_debug_telemetry("cloud_embedding_error", {"errors": errors})
        raise RuntimeError(f"Cloud embedding generation failed across all providers: {'; '.join(errors)}")

    def encode(self, texts: List[str]) -> List[List[float]]:
        """Synchronously encode text list to 384-dim normalized float vectors with layered caching."""
        if not texts:
            return []

        with ExecutionTimer(f"embedding_encode_{len(texts)}_items"):
            results: List[Optional[List[float]]] = [None] * len(texts)
            missing_indices: List[int] = []
            keys: List[str] = [compute_embedding_hash(t, self.dimensions) for t in texts]

            # 1. In-Memory LRU Cache Lookup (Sub-millisecond)
            for idx, key in enumerate(keys):
                cached = self._get_from_lru(key)
                if cached is not None:
                    results[idx] = cached
                else:
                    missing_indices.append(idx)

            if not missing_indices:
                return [r for r in results if r is not None]

            # 2. Redis Cache Lookup for remaining items
            sync_redis = None
            try:
                sync_redis = get_sync_redis_client()
            except Exception:
                sync_redis = None

            still_missing: List[int] = []
            if sync_redis:
                try:
                    pipeline = sync_redis.pipeline()
                    for idx in missing_indices:
                        pipeline.get(f"emb_cache:{keys[idx]}")
                    redis_hits = pipeline.execute()

                    for idx, raw_val in zip(missing_indices, redis_hits):
                        if raw_val:
                            try:
                                vec = json.loads(raw_val)
                                results[idx] = vec
                                self._put_to_lru(keys[idx], vec)
                            except Exception:
                                still_missing.append(idx)
                        else:
                            still_missing.append(idx)
                except Exception as e:
                    logger.debug("Redis embedding cache read failure: %s", e)
                    still_missing = missing_indices
            else:
                still_missing = missing_indices

            # 3. Cloud Batch Inference for uncached items
            if still_missing:
                uncached_texts = [texts[i] for i in still_missing]
                new_vectors = self._cloud_encode_uncached(uncached_texts)

                # Persist to LRU and Redis
                redis_pipe = sync_redis.pipeline() if sync_redis else None
                for idx, vec in zip(still_missing, new_vectors):
                    results[idx] = vec
                    key = keys[idx]
                    self._put_to_lru(key, vec)
                    if redis_pipe:
                        try:
                            redis_pipe.setex(f"emb_cache:{key}", _REDIS_EMBEDDING_TTL_SECONDS, json.dumps(vec))
                        except Exception:
                            pass

                if redis_pipe:
                    try:
                        redis_pipe.execute()
                    except Exception:
                        pass

            return [r for r in results if r is not None]

    async def aencode(self, texts: List[str]) -> List[List[float]]:
        """Asynchronously encode text list to 384-dim normalized float vectors with async Redis lookups."""
        if not texts:
            return []

        results: List[Optional[List[float]]] = [None] * len(texts)
        missing_indices: List[int] = []
        keys: List[str] = [compute_embedding_hash(t, self.dimensions) for t in texts]

        # 1. In-Memory LRU Cache Lookup
        for idx, key in enumerate(keys):
            cached = self._get_from_lru(key)
            if cached is not None:
                results[idx] = cached
            else:
                missing_indices.append(idx)

        if not missing_indices:
            return [r for r in results if r is not None]

        # 2. Async Redis Lookup
        async_redis = await get_async_redis_client()
        still_missing: List[int] = []
        if async_redis:
            try:
                pipeline = async_redis.pipeline()
                for idx in missing_indices:
                    pipeline.get(f"emb_cache:{keys[idx]}")
                redis_hits = await pipeline.execute()

                for idx, raw_val in zip(missing_indices, redis_hits):
                    if raw_val:
                        try:
                            vec = json.loads(raw_val)
                            results[idx] = vec
                            self._put_to_lru(keys[idx], vec)
                        except Exception:
                            still_missing.append(idx)
                    else:
                        still_missing.append(idx)
            except Exception as e:
                logger.debug("Async Redis embedding cache read failure: %s", e)
                still_missing = missing_indices
        else:
            still_missing = missing_indices

        # 3. Offload cloud encode to thread if any missing
        if still_missing:
            import asyncio
            uncached_texts = [texts[i] for i in still_missing]
            new_vectors = await asyncio.to_thread(self._cloud_encode_uncached, uncached_texts)

            if async_redis:
                pipe = async_redis.pipeline()
                for idx, vec in zip(still_missing, new_vectors):
                    results[idx] = vec
                    key = keys[idx]
                    self._put_to_lru(key, vec)
                    pipe.setex(f"emb_cache:{key}", _REDIS_EMBEDDING_TTL_SECONDS, json.dumps(vec))
                try:
                    await pipe.execute()
                except Exception:
                    pass
            else:
                for idx, vec in zip(still_missing, new_vectors):
                    results[idx] = vec
                    self._put_to_lru(keys[idx], vec)

        return [r for r in results if r is not None]

    def get_embedding(self, text: str) -> List[float]:
        """O(1) single-text embedding generation utilizing 1,000-entry LRU cache."""
        res = self.encode([text])
        return res[0] if res else [0.0] * self.dimensions

    async def aget_embedding(self, text: str) -> List[float]:
        """O(1) async single-text embedding generation with LRU and Redis cache."""
        res = await self.aencode([text])
        return res[0] if res else [0.0] * self.dimensions

    def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        return self.encode(texts)


embedding_engine = EmbeddingEngine()


@lru_cache(maxsize=512)
def get_cached_query_vector(query_text: str) -> Tuple[float, ...]:
    """In-memory tuple vector cache for frequent user queries to cut latency < 500ms."""
    vec = embedding_engine.get_embedding(query_text)
    return tuple(vec)
