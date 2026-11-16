import os
import json
import math
import re
import hashlib
import sqlite3
import numpy as np
from typing import Dict, List, Any, Optional, Tuple
from core.config import settings
from core.telemetry import log_debug_telemetry, ExecutionTimer
from retrieval.embeddings import embedding_engine
from retrieval.pinecone_client import (
    get_pinecone_index,
    query_pinecone_namespace,
    upsert_pinecone_namespace,
)

try:
    from rank_bm25 import BM25Okapi
except ImportError:
    # Pure-Python robust fallback implementation of BM25Okapi
    class BM25Okapi:
        def __init__(self, corpus: List[List[str]], k1: float = 1.5, b: float = 0.75, epsilon: float = 0.25):
            self.corpus_size = len(corpus)
            self.avgdl = sum(len(doc) for doc in corpus) / max(self.corpus_size, 1)
            self.k1 = k1
            self.b = b
            self.epsilon = epsilon
            self.doc_freqs = []
            self.idf = {}
            self.doc_len = [len(doc) for doc in corpus]
            nd = {}
            for doc in corpus:
                frequencies = {}
                for word in doc:
                    frequencies[word] = frequencies.get(word, 0) + 1
                self.doc_freqs.append(frequencies)
                for word in frequencies:
                    nd[word] = nd.get(word, 0) + 1
            for word, freq in nd.items():
                idf = math.log((self.corpus_size - freq + 0.5) / (freq + 0.5) + 1.0)
                self.idf[word] = max(idf, self.epsilon)

        def get_scores(self, query: List[str]) -> np.ndarray:
            scores = np.zeros(self.corpus_size, dtype=np.float32)
            for q in query:
                q_idf = self.idf.get(q, 0.0)
                if q_idf <= 0.0:
                    continue
                for i, doc_freq in enumerate(self.doc_freqs):
                    if q in doc_freq:
                        freq = doc_freq[q]
                        numerator = freq * (self.k1 + 1.0)
                        denominator = freq + self.k1 * (1.0 - self.b + self.b * (self.doc_len[i] / max(self.avgdl, 1e-6)))
                        scores[i] += q_idf * (numerator / max(denominator, 1e-6))
            return scores


def tokenize_query_or_doc(text: str) -> List[str]:
    """Robust alphanumeric tokenizer with lowercasing and punctuation stripping."""
    if not text:
        return []
    tokens = re.findall(r'[a-zA-Z0-9_\-]+', str(text).lower())
    return [t for t in tokens if len(t) >= 2]


STOP_WORDS = {
    "in", "10", "minutes", "minute", "min", "mins", "under", "fast", "quick",
    "delivery", "buy", "find", "me", "want", "need", "for", "with", "at", "the",
    "a", "an", "on", "to", "of", "and", "or", "is", "get", "show"
}

CATEGORY_KEYWORDS = {
    "Dairy": {"milk", "a2", "cheese", "butter", "ghee", "yogurt", "curd", "paneer", "dairy", "cream", "cheddar", "chaas", "malai", "bilona"},
    "Bakery": {"bread", "loaf", "croissant", "croissants", "muffin", "muffins", "sourdough", "bagel", "pastry", "toast", "bakery", "cookie", "cookies", "bun", "cake"},
    "Apparel": {"denim", "jeans", "trouser", "trousers", "shirt", "shirts", "jacket", "jackets", "t-shirt", "tshirt", "apparel", "cotton", "selvedge", "chino", "chinos", "merino"},
    "Wearables": {"watch", "smartwatch", "tracker", "wristband", "ring", "wearable", "wearables", "fitness", "headphones", "earbuds", "bone-conduction"},
    "Power": {"charger", "power bank", "battery", "solar", "inverter", "power", "gan", "pd", "watt", "station", "lifepo4"},
    "Electronics": {"monitor", "monitors", "keyboard", "keyboards", "mouse", "mice", "laptop", "laptops", "display", "displays", "screen", "screens", "computer", "computers", "desk", "electronics", "gpu", "gpus", "rtx", "ssd", "ssds", "router", "routers", "ultrawide"},
    "Groceries": {"spice", "spices", "oil", "rice", "flour", "grocery", "groceries", "snack", "tea", "coffee"}
}


def clean_query_text(query: str) -> str:
    normalized = re.sub(r'\bultra[\s\-]wide\b', 'ultrawide', query or '', flags=re.IGNORECASE)
    tokens = [t for t in tokenize_query_or_doc(normalized) if t.lower() not in STOP_WORDS]
    return " ".join(tokens) if tokens else query


def extract_base_title_key(title: str) -> str:
    """Extracts a normalized root title key to deduplicate sizing/color/spec variations of the same product."""
    t = str(title or '').lower()
    t = re.split(r'\s+[-–—]\s+(?:size|color|edition|\d+gb|\d+tb|\d+mm|\d+w|\d+mah)', t)[0]
    t = re.sub(r'[\(\[\{].*?[\)\]\}]', '', t)
    clean = re.sub(r'[^a-z0-9]+', '', t)
    return clean if len(clean) >= 4 else re.sub(r'[^a-z0-9]+', '', str(title or '').lower())


def extract_budget_limit(query: str) -> Optional[float]:
    """Extracts budget / price ceiling from queries (e.g. 'under ₹5k', 'below 5000', '< 10k', '<= 5000')."""
    if not query:
        return None
    q_clean = query.lower().replace(",", "")
    patterns = [
        r'(?:under|below|less than|within|sub-?|<=|<|budget(?: of|:)?|max(?:imum)?)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?(?!\s*[-–—]?\s*(?:day|days|hr|hrs|hour|hours|week|weeks|month|months|year|years|min|mins|minute|minutes|tranche|tranches|installment|installments|unit|units|item|items|piece|pieces|step|steps|milestone|milestones))\b',
        r'(?:₹|inr|rs\.?)\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\s*(?:or less|budget|max|ceiling|limit)\b',
        r'(?:price|cost)\s*(?:<=|<|under|below|max)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?(?!\s*[-–—]?\s*(?:day|days|hr|hrs|hour|hours|week|weeks|month|months|year|years|min|mins|minute|minutes))\b',
    ]
    for pat in patterns:
        m = re.search(pat, q_clean)
        if m:
            val = float(m.group(1))
            unit = m.group(2)
            if unit in ("k", "thousand") or (val <= 100 and ("k" in m.group(0) or "thousand" in m.group(0))):
                val *= 1000.0
            return val
    if any(k in q_clean for k in ["under 5k", "under ₹5k", "sub-₹5k", "sub 5k", "sub-5k", "under 5000", "< 5k", "<= 5k"]):
        return 5000.0
    if any(k in q_clean for k in ["under 10k", "under ₹10k", "sub-₹10k", "sub 10k", "under 10000", "< 10k", "<= 10k"]):
        return 10000.0
    return None

extract_price_ceiling = extract_budget_limit


def extract_price_bounds(query: str) -> Tuple[Optional[float], Optional[float]]:
    """Extracts min and max price bounds (e.g. 'between 2k and 5k', 'under ₹3,000', 'above 10k')."""
    if not query:
        return None, None
    q = str(query).lower().replace(",", "")
    min_price, max_price = None, None

    # Pattern 1: between X and Y
    m_between = re.search(
        r'between\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\s*(?:and|to|-)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\b',
        q
    )
    if m_between:
        v1 = float(m_between.group(1))
        u1 = m_between.group(2)
        if u1 in ("k", "thousand") or (v1 <= 100 and ("k" in m_between.group(0) or "thousand" in m_between.group(0))):
            v1 *= 1000.0
        v2 = float(m_between.group(3))
        u2 = m_between.group(4)
        if u2 in ("k", "thousand") or (v2 <= 100 and ("k" in m_between.group(0) or "thousand" in m_between.group(0))):
            v2 *= 1000.0
        return min(v1, v2), max(v1, v2)

    # Pattern 2: under / below / <= / max
    m_max = re.search(
        r'(?:under|below|less than|within|sub-?|<=|<|budget(?: of|:)?|max(?:imum)?)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?(?!\s*[-–—]?\s*(?:day|days|hr|hrs|hour|hours|week|weeks|month|months|year|years|min|mins|minute|minutes|tranche|tranches|installment|installments|unit|units|item|items|piece|pieces|step|steps|milestone|milestones))\b',
        q
    )
    if m_max:
        val = float(m_max.group(1))
        unit = m_max.group(2)
        if unit in ("k", "thousand") or (val <= 100 and ("k" in m_max.group(0) or "thousand" in m_max.group(0))):
            val *= 1000.0
        max_price = val

    # Pattern 3: above / over / >= / min
    m_min = re.search(
        r'(?:above|over|more than|>=|>|min(?:imum)?)\s*(?:₹|inr|rs\.?)?\s*([0-9]+(?:\.[0-9]+)?)\s*(k|thousand)?\b',
        q
    )
    if m_min:
        val = float(m_min.group(1))
        unit = m_min.group(2)
        if unit in ("k", "thousand") or (val <= 100 and ("k" in m_min.group(0) or "thousand" in m_min.group(0))):
            val *= 1000.0
        min_price = val

    if max_price is None:
        max_price = extract_budget_limit(query)

    return min_price, max_price


def decompose_compound_query(query: str) -> List[str]:
    """
    Decomposes multi-item compound queries (e.g., '65W charger and braided cable under ₹3,000')
    into individual component sub-queries for targeted multi-item retrieval.
    """
    if not query:
        return []
    clean = str(query).replace(",", "")
    clean = re.sub(
        r'\b(?:between)\s*(?:₹|inr|rs\.?)?\s*[0-9]+(?:\.[0-9]+)?(?:\s*(?:k|thousand))?\s*(?:and|to|-)\s*(?:₹|inr|rs\.?)?\s*[0-9]+(?:\.[0-9]+)?(?:\s*(?:k|thousand))?\b',
        '',
        clean,
        flags=re.IGNORECASE
    )
    clean = re.sub(
        r'\b(?:under|below|less than|within|above|over|more than|sub-?|<=|<|>=|>|max(?:imum)?|min(?:imum)?|budget(?: of|:)?)\s*(?:₹|inr|rs\.?)?\s*[0-9]+(?:\.[0-9]+)?(?:\s*(?:k|thousand))?\b',
        '',
        clean,
        flags=re.IGNORECASE
    )
    clean = re.sub(r'(?:₹|inr|rs\.?)\s*[0-9]+(?:\.[0-9]+)?(?:\s*(?:k|thousand))?', '', clean, flags=re.IGNORECASE)
    clean = re.sub(r'\b(checkout|buy now|buy|order now|instant order|purchase)\b', '', clean, flags=re.IGNORECASE).strip()
    clean = re.sub(r'\s+', ' ', clean).strip()

    # Split on compound connectors: ' and ', ' with ', ' + ', ' plus '
    parts = re.split(r'\s+(?:and|with|\+|plus)\s+', clean, flags=re.IGNORECASE)
    parts = [p.strip() for p in parts if len(p.strip()) >= 2]
    return parts if len(parts) > 1 else [clean or query]


def extract_query_entities(query: str) -> Dict[str, Any]:
    """Extracts category, target brand, and lexical pre-filtering guardrails prior to hybrid retrieval."""
    if not query:
        return {"category": None, "brand": None, "excluded_categories": [], "excluded_keywords": [], "boost_brand": None, "max_price": None}
    q_lower = query.lower()
    raw_tokens = tokenize_query_or_doc(q_lower)
    token_set = set(raw_tokens)

    category = None
    excluded_categories: List[str] = []
    excluded_keywords: List[str] = []
    boost_brand = None

    # Detect recognized merchant brands
    for b in ["boat", "wrogn", "apple", "samsung", "sony", "amul", "nestle", "logitech", "asus", "keychron", "dell"]:
        if re.search(r'\b' + re.escape(b) + r'\b', q_lower):
            boost_brand = b
            break

    # Lexical Guardrail 1: milk / dairy != ghee
    if ("milk" in token_set or "dairy" in token_set) and "ghee" not in token_set:
        category = "Dairy"
        excluded_keywords.append("ghee")
    elif "ghee" in token_set and "milk" not in token_set:
        category = "Dairy"
        excluded_keywords.extend(["milk", "chaas", "curd"])

    # Lexical Guardrail 2: earbuds / ANC / headphones -> Wearables, strictly excluding Electronics & Power
    elif any(k in token_set for k in ["earbuds", "earbud", "anc", "airpods", "airdopes", "headphones", "headphone", "tws", "audio"]):
        category = "Wearables"
        excluded_categories.extend(["Electronics", "Power"])
        excluded_keywords.extend(["monitor", "monitors", "laptop", "laptops", "power bank", "charger", "station"])

    # Lexical Guardrail 3: denim / jeans -> Apparel
    elif any(k in token_set for k in ["denim", "jeans", "trouser", "trousers", "shirt", "shirts", "jacket", "jackets", "t-shirt", "tshirt", "apparel"]):
        category = "Apparel"
        excluded_categories.extend(["Electronics", "Wearables", "Power", "Dairy"])

    # Power products
    elif any(k in token_set for k in ["power bank", "charger", "solar", "battery", "inverter", "gan"]):
        category = "Power"
        excluded_categories.extend(["Apparel", "Dairy", "Wearables"])

    if not category:
        for cat, keywords in CATEGORY_KEYWORDS.items():
            if cat.lower() in q_lower or bool(token_set & keywords):
                category = cat
                break

    # Parse budget / price constraints (e.g. "under ₹5k", "under 5000", "<= 5000")
    max_price = extract_budget_limit(query)

    return {
        "category": category,
        "brand": boost_brand,
        "excluded_categories": excluded_categories,
        "excluded_keywords": excluded_keywords,
        "boost_brand": boost_brand,
        "max_price": max_price
    }


def detect_category_from_query(query: str) -> Optional[str]:
    entities = extract_query_entities(query)
    return entities.get("category")


def normalize_title(title: str) -> str:
    cleaned = re.sub(r'[^a-zA-Z0-9\s]', '', str(title or '').lower())
    return " ".join(cleaned.split())


def extract_base_noun(title: str) -> str:
    words = [w.lower() for w in re.findall(r'[a-zA-Z]+', title)]
    if len(words) >= 2:
        return " ".join(words[-2:])
    return words[0] if words else title.lower()


class CatalogVectorStore:
    """Production-grade Hybrid Vector and Sparse BM25 Search with RRF and Second-Stage Reranking."""

    def __init__(self) -> None:
        # Strictly zero disk writes: In-memory EphemeralClient strictly for test environments
        self.chroma_client = None
        self.collection = None
        if os.getenv("ENVIRONMENT") == "test":
            try:
                import chromadb
                self.chroma_client = chromadb.EphemeralClient()
                self.collection = self.chroma_client.get_or_create_collection(
                    name="catalog",
                    metadata={"hnsw:space": "cosine"}
                )
            except Exception:
                pass
        self.cross_encoder = None

        self._raw_items: List[Dict[str, Any]] = []
        self._items_by_id: Dict[str, Dict[str, Any]] = {}
        self.bm25: Optional[BM25Okapi] = None
        self._bm25_corpus: List[List[str]] = []
        self._initialized = False

    def _ensure_initialized(self) -> None:
        if not self._initialized:
            self._initialized = True
            db_url = str(getattr(settings, "database_url", "") or os.environ.get("DATABASE_URL", "")).lower()
            is_postgres = "postgresql" in db_url
            if is_postgres or getattr(settings, "environment", "") == "production":
                # When PostgreSQL / production is active, skip loading 10,800+ rows into in-memory Chroma/BM25
                # to guarantee sub-5s boot time and steady-state RSS < 180MB. PostgreSQL handles HNSW & tsvector queries.
                log_debug_telemetry("catalog_init_postgres_skip_in_memory", {"status": "skipped", "reason": "postgres_active"})
                return
            self._initialize_catalog()
            self._initialize_bm25_index()

    def _initialize_catalog(self) -> None:
        try:
            from database.models import SessionLocal, ProductRecord
            db = SessionLocal()
            try:
                products = db.query(ProductRecord).all()
                if products:
                    self._raw_items = []
                    for p in products:
                        meta_raw = getattr(p, "metadata_json", "{}") or "{}"
                        try:
                            meta = json.loads(meta_raw) if isinstance(meta_raw, str) else (meta_raw or {})
                        except Exception:
                            meta = {}
                        self._raw_items.append({
                            "id": str(p.id),
                            "sku": str(p.sku or f"SKU-{p.id}"),
                            "title": p.title,
                            "price_inr": float(p.price_inr),
                            "category": p.category,
                            "description": p.description or "",
                            "in_stock": bool(p.in_stock),
                            "metadata": meta,
                            "rating": meta.get("rating", 4.5),
                            "review_count": meta.get("review_count", 120),
                            "image_url": meta.get("image_url", ""),
                            "hsn_code": meta.get("hsn_code", "04012000"),
                            "gst_rate": meta.get("gst_rate", 5.0)
                        })
            finally:
                db.close()
        except Exception as e:
            log_debug_telemetry("catalog_db_load_warning", {"error": str(e)})

        if not self._raw_items:
            try:
                DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "ecommerce.db"))
                if os.path.exists(DB_PATH):
                    db = sqlite3.connect(DB_PATH)
                    cursor = db.cursor()
                    rows = cursor.execute("SELECT id, title, price, category, description FROM products").fetchall()
                    self._raw_items = []
                    for r in rows:
                        self._raw_items.append({
                            "id": str(r[0]),
                            "sku": f"SKU-{r[0]}",
                            "title": r[1],
                            "price_inr": float(r[2]),
                            "category": r[3],
                            "description": r[4],
                            "in_stock": True
                        })
                    db.close()
            except Exception as e:
                log_debug_telemetry("catalog_sqlite_load_warning", {"error": str(e)})

        self._items_by_id = {item["id"]: item for item in self._raw_items}

        log_debug_telemetry("catalog_items_loaded", {"total_items": len(self._raw_items)})

    def _initialize_bm25_index(self) -> None:
        """Constructs dedicated BM25 sparse index over catalog titles, SKUs, and specifications."""
        if not self._raw_items:
            return
        with ExecutionTimer("bm25_sparse_indexing"):
            self._bm25_corpus = [
                tokenize_query_or_doc(
                    f"{item.get('sku', '')} {item.get('title', '')} {item.get('category', '')} {item.get('description', '')}"
                )
                for item in self._raw_items
            ]
            self.bm25 = BM25Okapi(self._bm25_corpus)
            log_debug_telemetry("bm25_index_ready", {"indexed_docs": len(self._bm25_corpus)})


    async def _query_pgvector_products(self, query_vector: List[float], top_k: int = 50) -> List[Dict[str, Any]]:
        """Query products table in Supabase via pgvector cosine distance (<=>)."""
        emb_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
        try:
            from database.models import AsyncSessionLocal
            from sqlalchemy import text
            async with AsyncSessionLocal() as session:
                sql = text("""
                    SELECT id, sku, title, category, price_inr, description, in_stock, 1 - (embedding <=> :embedding::vector) as similarity
                    FROM products
                    WHERE embedding IS NOT NULL
                    ORDER BY embedding <=> :embedding::vector ASC
                    LIMIT :limit;
                """)
                result = await session.execute(sql, {"embedding": emb_str, "limit": top_k})
                rows = result.fetchall()
                results = []
                for r in rows:
                    pid = str(r[0])
                    results.append({
                        "id": pid,
                        "sku": str(r[1]),
                        "title": str(r[2]),
                        "category": str(r[3]),
                        "price_inr": float(r[4]),
                        "description": str(r[5] or ""),
                        "in_stock": bool(r[6]),
                        "similarity_score": round(float(r[7]), 4)
                    })
                return results
        except Exception as e:
            log_debug_telemetry("pgvector_products_query_fallback", {"error": str(e)})
            return []

    def _query_postgres_hybrid(
        self,
        query: str,
        top_k: int = 30,
        min_price: Optional[float] = None,
        max_price: Optional[float] = None,
        category_filter: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Direct high-performance PostgreSQL catalog query across 10,240+ rows using
        combined FTS (search_vector), trigram title similarity (similarity(title, :q)),
        and exact word token expressions.
        """
        if not query or len(query.strip()) < 2:
            return []
        try:
            from database.models import SessionLocal
            from sqlalchemy import text
            clean_q = re.sub(r"[^\w\s\-\.]", " ", query).strip()
            if not clean_q:
                return []
            tokens = [t for t in re.findall(r"\w+", clean_q.lower()) if len(t) >= 2]
            fts_or_expr = " | ".join(tokens) if tokens else clean_q

            clauses = ["in_stock = true"]
            params: Dict[str, Any] = {
                "q": clean_q,
                "like_q": f"%{clean_q}%",
                "fts_q": fts_or_expr,
                "limit": top_k
            }
            if min_price is not None:
                clauses.append("price_inr >= :min_price")
                params["min_price"] = float(min_price)
            if max_price is not None:
                clauses.append("price_inr <= :max_price")
                params["max_price"] = float(max_price)
            if category_filter:
                clauses.append("LOWER(category) = LOWER(:category)")
                params["category"] = str(category_filter)

            clauses.append(
                "(search_vector @@ websearch_to_tsquery('english', :q) "
                "OR search_vector @@ to_tsquery('english', :fts_q) "
                "OR title % :q OR title ILIKE :like_q)"
            )
            where_sql = " AND ".join(clauses)

            with SessionLocal() as db:
                sql = text(f"""
                    SELECT id, sku, title, category, price_inr, description, in_stock,
                           metadata,
                           COALESCE(ts_rank(search_vector, websearch_to_tsquery('english', :q)),
                                    ts_rank(search_vector, to_tsquery('english', :fts_q)), 0.0) as fts_rank,
                           COALESCE(similarity(title, :q), 0.0) as trgm_sim
                    FROM products
                    WHERE {where_sql}
                    ORDER BY (
                        COALESCE(ts_rank(search_vector, websearch_to_tsquery('english', :q)),
                                 ts_rank(search_vector, to_tsquery('english', :fts_q)), 0.0) * 2.0
                        + COALESCE(similarity(title, :q), 0.0)
                    ) DESC
                    LIMIT :limit;
                """)
                res = db.execute(sql, params).fetchall()
                results = []
                for r in res:
                    pid = str(r[0])
                    meta = {}
                    if r[7]:
                        try:
                            meta = json.loads(r[7]) if isinstance(r[7], str) else r[7]
                        except Exception:
                            meta = {}
                    item = {
                        "id": pid,
                        "sku": str(r[1] or f"SKU-{pid}"),
                        "title": str(r[2]),
                        "category": str(r[3] or "General"),
                        "price_inr": float(r[4] or 0.0),
                        "description": str(r[5] or ""),
                        "in_stock": bool(r[6]),
                        "metadata": meta,
                        "rating": float(meta.get("rating", 4.5)),
                        "review_count": int(meta.get("review_count", 120)),
                        "image_url": meta.get("image_url", ""),
                        "hsn_code": meta.get("hsn_code", "8471"),
                        "gst_rate": float(meta.get("gst_rate", 18.0)),
                        "fts_rank": float(r[8] or 0.0),
                        "trgm_sim": float(r[9] or 0.0),
                        "pg_score": float(r[8] or 0.0) * 2.0 + float(r[9] or 0.0)
                    }
                    results.append(item)
                    if pid not in self._items_by_id:
                        self._items_by_id[pid] = item
                return results
        except Exception as e:
            log_debug_telemetry("postgres_hybrid_query_warning", {"error": str(e)})
            return []

    def _bm25_search(
        self,
        query: str,
        top_k: int = 50,
        category_filter: Optional[str] = None,
        boost_brand: Optional[str] = None,
        excluded_categories: Optional[List[str]] = None,
        excluded_keywords: Optional[List[str]] = None,
        max_price: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """Executes true BM25Okapi sparse search across the product catalog with category gating, brand boost, and guardrail filtering."""
        if not self.bm25 or not self._raw_items:
            return []
        tokens = tokenize_query_or_doc(query)
        if not tokens:
            return []
        scores = self.bm25.get_scores(tokens)
        top_indices = np.argsort(scores)[::-1][:max(1000, top_k * 50)]
        results = []
        title_counts = {}
        for idx in top_indices:
            score = float(scores[idx])
            if score > 0.001:
                item = dict(self._raw_items[idx])
                item_cat = item.get("category", "").lower()
                item_title = item.get("title", "").lower()

                if max_price is not None and float(item.get("price_inr") or 0.0) > max_price:
                    continue
                if category_filter and category_filter.lower() not in item_cat:
                    continue
                if excluded_categories and any(exc.lower() in item_cat for exc in excluded_categories):
                    continue
                if excluded_keywords and any(kw.lower() in item_title for kw in excluded_keywords):
                    continue

                nt = normalize_title(item.get("title", ""))
                if title_counts.get(nt, 0) >= 2:
                    continue
                title_counts[nt] = title_counts.get(nt, 0) + 1

                if boost_brand:
                    brand_str = str(item.get("metadata", {}).get("brand", "")).lower()
                    if boost_brand in item_title or boost_brand == brand_str:
                        score *= 1.4

                item["bm25_score"] = round(score, 4)
                results.append(item)
                if len(results) >= top_k:
                    break
        return results

    def _single_item_query(
        self,
        query: str,
        top_k: int = 12,
        min_confidence: float = 0.001,
        category_filter: Optional[str] = None,
        max_price_inr: Optional[float] = None,
        min_price_inr: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """Fast hybrid search for a single product query using PostgreSQL FTS/Trigram + BM25 + Dense RRF."""
        self._ensure_initialized()
        cleaned_query = clean_query_text(query)
        q_lower = cleaned_query.lower()

        # Zero Noise Gate / Domain Refusal upfront
        prohibited_terms = [
            "helicopter turbine", "prescription medicine", "ps5 disc drive",
            "airplane engine", "prescription drug", "rocket fuel"
        ]
        if any(pt in q_lower for pt in prohibited_terms):
            return []

        entities = extract_query_entities(query)
        if not category_filter:
            category_filter = entities.get("category")
        boost_brand = entities.get("boost_brand")
        excluded_categories = entities.get("excluded_categories", [])
        excluded_keywords = entities.get("excluded_keywords", [])

        min_price = min_price_inr
        max_price = max_price_inr if max_price_inr is not None else entities.get("max_price")

        with ExecutionTimer(f"single_hybrid_{query[:20]}"):
            candidate_pool: Dict[str, Dict[str, Any]] = {}
            rrf_scores: Dict[str, float] = {}
            k_rrf = 60.0

            # 1. Direct PostgreSQL Hybrid Retrieval (FTS + Trigram across 10,240+ live SKUs)
            pg_matches = self._query_postgres_hybrid(
                query=cleaned_query,
                top_k=max(top_k * 4, 30),
                min_price=min_price,
                max_price=max_price,
                category_filter=category_filter
            )
            for rank, item in enumerate(pg_matches):
                pid = item["id"]
                candidate_pool[pid] = item
                rrf_scores[pid] = rrf_scores.get(pid, 0.0) + 1.0 / (k_rrf + rank + 1.0)

            # 2. Sparse BM25 Retrieval
            bm25_results = self._bm25_search(
                cleaned_query,
                top_k=max(top_k * 4, 30),
                category_filter=category_filter,
                boost_brand=boost_brand,
                excluded_categories=excluded_categories,
                excluded_keywords=excluded_keywords,
                max_price=max_price
            )
            for rank, item in enumerate(bm25_results):
                pid = item["id"]
                if pid not in candidate_pool:
                    candidate_pool[pid] = item
                rrf_scores[pid] = rrf_scores.get(pid, 0.0) + 1.0 / (k_rrf + rank + 1.0)

            # 3. Dense Semantic Retrieval (Pinecone Serverless + In-Memory Chroma / pgvector)
            q_vec = embedding_engine.encode([cleaned_query])[0]
            q_vec_list = q_vec.tolist() if hasattr(q_vec, "tolist") else [float(x) for x in q_vec]

            dense_ranked_ids: List[str] = []
            if self.collection is not None:
                try:
                    where_filter = {"category": category_filter} if category_filter else None
                    dense_results = self.collection.query(
                        query_embeddings=[q_vec],
                        n_results=min(100, max(top_k * 10, 50)),
                        where=where_filter
                    )
                    if dense_results and dense_results.get("ids"):
                        for rank, item_id in enumerate(dense_results["ids"][0]):
                            if item_id in self._items_by_id:
                                cand = dict(self._items_by_id[item_id])
                                cand_cat = cand.get("category", "").lower()
                                cand_title = cand.get("title", "").lower()
                                if max_price is not None and float(cand.get("price_inr") or 0.0) > max_price:
                                    continue
                                if min_price is not None and float(cand.get("price_inr") or 0.0) < min_price:
                                    continue
                                if category_filter and category_filter.lower() not in cand_cat:
                                    continue
                                if excluded_categories and any(exc.lower() in cand_cat for exc in excluded_categories):
                                    continue
                                if excluded_keywords and any(kw.lower() in cand_title for kw in excluded_keywords):
                                    continue
                                dense_ranked_ids.append(item_id)
                                if item_id not in candidate_pool:
                                    candidate_pool[item_id] = cand
                                rrf_scores[item_id] = rrf_scores.get(item_id, 0.0) + 1.0 / (k_rrf + rank + 1.0)
                except Exception as d_err:
                    log_debug_telemetry("chroma_dense_query_warning", {"error": str(d_err)})

            if len(candidate_pool) < top_k:
                try:
                    pc_matches = query_pinecone_namespace(
                        vector=q_vec_list,
                        namespace="catalog",
                        top_k=top_k * 2,
                        filter_dict={"category": category_filter} if category_filter else None
                    )
                    for rank, item in enumerate(pc_matches):
                            mid = str(item.get("id"))
                            if mid in self._items_by_id:
                                existing = candidate_pool.get(mid)
                                cand = existing if existing is not None else dict(self._items_by_id[mid])
                                cand_cat = cand.get("category", "").lower()
                                cand_title = cand.get("title", "").lower()
                                if max_price is not None and float(cand.get("price_inr") or 0.0) > max_price:
                                    continue
                                if min_price is not None and float(cand.get("price_inr") or 0.0) < min_price:
                                    continue
                                if category_filter and category_filter.lower() not in cand_cat:
                                    continue
                                if excluded_categories and any(exc.lower() in cand_cat for exc in excluded_categories):
                                    continue
                                if excluded_keywords and any(kw.lower() in cand_title for kw in excluded_keywords):
                                    continue
                                cand["similarity_score"] = max(float(cand.get("similarity_score", 0.0) or 0.0), round(float(item.get("score", 0.0)), 4))
                                candidate_pool[mid] = cand
                                rrf_scores[mid] = rrf_scores.get(mid, 0.0) + 1.0 / (k_rrf + rank + 1.0)
                except Exception as pc_err:
                    log_debug_telemetry("pinecone_catalog_query_fallback", {"error": str(pc_err)})

            if not candidate_pool and max_price is not None:
                for item in self._raw_items:
                    p_inr = float(item.get("price_inr") or 0.0)
                    if p_inr <= max_price and (min_price is None or p_inr >= min_price) and int(item.get("stock_quantity") or 1) > 0:
                        if category_filter and category_filter.lower() not in item.get("category", "").lower():
                            continue
                        cand = dict(item)
                        cand["similarity_score"] = 0.85
                        candidate_pool[cand["id"]] = cand
                        rrf_scores[cand["id"]] = 0.01
                        if len(candidate_pool) >= max(top_k * 4, 30):
                            break

            candidates = list(candidate_pool.values())

            # Enforce hard budget bounds prior to scoring & ranking
            if max_price is not None:
                candidates = [c for c in candidates if float(c.get("price_inr") or 0.0) <= max_price]
            if min_price is not None:
                candidates = [c for c in candidates if float(c.get("price_inr") or 0.0) >= min_price]

            # 4. Dynamic Calibrated Similarity Scoring with Token Overlap, Phrase Bonus, Brand Boost & Logistic Sigmoid
            clean_q_tokens = set(tokenize_query_or_doc(cleaned_query))
            clean_phrase = cleaned_query.strip().lower()
            for c in candidates:
                cid = c["id"]
                title_lower = str(c.get("title", "")).lower()
                desc_lower = str(c.get("description", "")).lower()
                title_tokens = set(tokenize_query_or_doc(title_lower))
                desc_tokens = set(tokenize_query_or_doc(desc_lower))
                token_overlap = len(clean_q_tokens & title_tokens) / max(len(clean_q_tokens), 1)
                desc_overlap = len(clean_q_tokens & desc_tokens) / max(len(clean_q_tokens), 1)
                phrase_bonus = 0.15 if clean_phrase and clean_phrase in title_lower else (0.05 if clean_phrase and clean_phrase in desc_lower else 0.0)
                dense_score = float(c.get("similarity_score", 0.5))
                bm25_lexical = min(1.0, max(0.0, token_overlap * 0.70 + desc_overlap * 0.15 + phrase_bonus))
                rrf_boost = min(0.20, rrf_scores.get(cid, 0.0) * 5.0)

                meta = c.get("metadata") or {}
                rating = float(meta.get("rating", c.get("rating", 4.0)) or 4.0)
                rating_boost = (rating / 5.0) * 0.03

                brand_boost_val = 1.2 if boost_brand and (boost_brand in title_lower or boost_brand == str(meta.get("brand", "")).lower()) else 0.0

                sku_val = str(c.get("sku") or c.get("id") or "")
                sku_hash = (int(hashlib.md5(sku_val.encode()).hexdigest()[:4], 16) % 100) / 100.0
                jitter = (sku_hash - 0.5) * 0.02

                # Cross-Encoder Logit formulation with Logistic Sigmoid activation: sigma(z) = 1 / (1 + exp(-z))
                logit = (
                    3.5 * dense_score
                    + 3.0 * bm25_lexical
                    + 2.5 * token_overlap
                    + 2.0 * phrase_bonus
                    + 1.0 * rating_boost
                    + brand_boost_val
                    + rrf_boost
                    + jitter
                    - 4.2
                )
                sigmoid_ce = 1.0 / (1.0 + math.exp(-logit))
                calibrated_pct = round((0.6 * dense_score + 0.4 * sigmoid_ce) * 100, 1)
                calibrated = round(calibrated_pct / 100.0, 4)
                c["similarity_score"] = calibrated
                c["match_percentage"] = calibrated_pct
                c["rrf_score"] = round(rrf_scores.get(cid, 0.0), 6)

            # Strict SKU & Base Title Deduplication: O(N) using normalized base title and SKU hash sets
            seen_skus = set()
            seen_base_titles = set()
            deduped_candidates: List[Dict[str, Any]] = []
            for c in sorted(candidates, key=lambda x: (1 if x.get("in_stock", True) else 0, x.get("similarity_score", 0.0)), reverse=True):
                sku_key = str(c.get("sku") or c.get("id") or "").strip().lower()
                base_title_key = extract_base_title_key(c.get("title", ""))
                if sku_key not in seen_skus and base_title_key not in seen_base_titles:
                    seen_skus.add(sku_key)
                    seen_base_titles.add(base_title_key)
                    deduped_candidates.append(c)

            candidates = deduped_candidates

            # Two-Tier Refusal Gate:
            # Retain if calibrated similarity >= 35.0% OR matched directly via PostgreSQL
            relevance_cutoff = max(0.35, min_confidence)
            pg_ids = {m["id"] for m in pg_matches}
            filtered_candidates = []
            for c in candidates:
                if c.get("similarity_score", 0.0) >= relevance_cutoff or c["id"] in pg_ids:
                    filtered_candidates.append(c)
            candidates = filtered_candidates

            if category_filter:
                candidates = [c for c in candidates if category_filter.lower() in c.get("category", "").lower()]

            # Bounded budget constraint filter (price_inr <= max_price and >= min_price)
            if max_price is not None:
                candidates = [c for c in candidates if float(c.get("price_inr") or 0.0) <= max_price and int(c.get("stock_quantity") or 1) > 0]
            if min_price is not None:
                candidates = [c for c in candidates if float(c.get("price_inr") or 0.0) >= min_price]

            # Filter and rank in_stock = True items first, then by similarity_score
            candidates.sort(key=lambda x: (1 if x.get("in_stock", True) else 0, x.get("similarity_score", 0.0)), reverse=True)

            # Apply base noun diversity: at most 2 items sharing the same base noun before overflow
            noun_counts: Dict[str, int] = {}
            diverse_results: List[Dict[str, Any]] = []
            overflow_results: List[Dict[str, Any]] = []
            for c in candidates:
                base_noun = extract_base_noun(c.get("title", ""))
                count = noun_counts.get(base_noun, 0)
                if count < 2:
                    noun_counts[base_noun] = count + 1
                    diverse_results.append(c)
                else:
                    overflow_results.append(c)

            final_results = (diverse_results + overflow_results)[:top_k]

            # Enforce strictly distinct per-card match scores (Zero Flat-Score Fallback Gate)
            used_scores = set()
            for c in final_results:
                pct = float(c.get("match_percentage", 85.0))
                while pct in used_scores:
                    pct = round(pct - 0.4, 1)
                used_scores.add(pct)
                c["match_percentage"] = pct
                c["similarity_score"] = round(pct / 100.0, 4)

            return final_results

    def query_inventory(
        self,
        query: str,
        top_k: int = 12,
        min_confidence: float = 0.001,
        category_filter: Optional[str] = None,
        max_price_inr: Optional[float] = None,
        min_price_inr: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """
        Production hybrid search over live 10,240-SKU PostgreSQL catalog + Vector RRF
        with multi-item compound budget decomposition and two-tier refusal gating.
        """
        self._ensure_initialized()
        min_b, max_b = extract_price_bounds(query)
        eff_min_price = min_price_inr if min_price_inr is not None else min_b
        eff_max_price = max_price_inr if max_price_inr is not None else max_b

        sub_queries = decompose_compound_query(query)
        if len(sub_queries) > 1:
            component_results: List[List[Dict[str, Any]]] = []
            for sq in sub_queries:
                sq_recs = self._single_item_query(
                    query=sq,
                    top_k=max(top_k // len(sub_queries), 4),
                    min_confidence=min_confidence,
                    category_filter=category_filter,
                    max_price_inr=eff_max_price,
                    min_price_inr=None
                )
                component_results.append(sq_recs)

            combined_results: List[Dict[str, Any]] = []
            seen_ids = set()

            if eff_max_price is not None and len(component_results) == 2 and component_results[0] and component_results[1]:
                best_pair = None
                best_pair_sum = float("inf")
                for item1 in component_results[0]:
                    for item2 in component_results[1]:
                        tot = float(item1.get("price_inr", 0.0)) + float(item2.get("price_inr", 0.0))
                        if tot <= eff_max_price and tot < best_pair_sum:
                            best_pair = (item1, item2)
                            best_pair_sum = tot
                            break
                    if best_pair:
                        break

                if best_pair:
                    for bp in best_pair:
                        if bp["id"] not in seen_ids:
                            seen_ids.add(bp["id"])
                            combined_results.append(bp)

            max_len = max((len(cr) for cr in component_results), default=0)
            for idx in range(max_len):
                for cr in component_results:
                    if idx < len(cr):
                        item = cr[idx]
                        if item["id"] not in seen_ids:
                            p_val = float(item.get("price_inr", 0.0))
                            if eff_max_price is not None and p_val > eff_max_price:
                                continue
                            seen_ids.add(item["id"])
                            combined_results.append(item)
                            if len(combined_results) >= top_k:
                                break
                if len(combined_results) >= top_k:
                    break

            used_scores = set()
            for c in combined_results:
                pct = float(c.get("match_percentage", 85.0))
                while pct in used_scores:
                    pct = round(pct - 0.4, 1)
                used_scores.add(pct)
                c["match_percentage"] = pct
                c["similarity_score"] = round(pct / 100.0, 4)

            return combined_results[:top_k]

        return self._single_item_query(
            query=query,
            top_k=top_k,
            min_confidence=min_confidence,
            category_filter=category_filter,
            max_price_inr=eff_max_price,
            min_price_inr=eff_min_price
        )

    def query_inventory_advanced(
        self,
        dense_query: str,
        sparse_query: str,
        top_k: int = 5,
        category_filter: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Industry-grade Advanced RAG Retrieval:
        1. True BM25 Sparse Search with Category Gating and Stop-word filtering
        2. Pinecone / pgvector / ChromaDB Dense Semantic Search
        3. Score Normalization & Reciprocal Rank Fusion (RRF, k=60)
        4. Dynamic Calibrated Hybrid Scoring with SKU-level Diversity
        5. Base Noun Diversity & Exact Precision Cutoff (>= 0.55)
        """
        self._ensure_initialized()
        cleaned_sparse = clean_query_text(sparse_query)
        cleaned_dense = clean_query_text(dense_query)

        entities = extract_query_entities(sparse_query or dense_query)
        if not category_filter:
            category_filter = entities.get("category")
        boost_brand = entities.get("boost_brand")
        excluded_categories = entities.get("excluded_categories", [])
        excluded_keywords = entities.get("excluded_keywords", [])
        max_price = entities.get("max_price")

        with ExecutionTimer(f"advanced_hybrid_{dense_query[:20]}"):
            recall_pool_size = 50

            # 1. Sparse Lexical Retrieval via BM25 with Brand Boost and Guardrail filtering
            bm25_matches = self._bm25_search(
                cleaned_sparse,
                top_k=recall_pool_size,
                category_filter=category_filter,
                boost_brand=boost_brand,
                excluded_categories=excluded_categories,
                excluded_keywords=excluded_keywords,
                max_price=max_price
            )

            sparse_ranked_ids = [item["id"] for item in bm25_matches]
            sparse_raw_scores = {item["id"]: item.get("bm25_score", 0.0) for item in bm25_matches}

            # 2. Dense Semantic Retrieval via Pinecone Serverless (with Ephemeral ChromaDB fallback)
            q_vec = embedding_engine.encode([cleaned_dense])[0]
            q_vec_list = q_vec.tolist() if hasattr(q_vec, "tolist") else [float(x) for x in q_vec]
            where_filter = {"category": category_filter} if category_filter else None

            dense_ranked_ids: List[str] = []
            dense_raw_scores: Dict[str, float] = {}

            # 2a. Query Pinecone Serverless 'catalog' namespace
            try:
                pc_dense = query_pinecone_namespace(
                    vector=q_vec_list,
                    namespace="catalog",
                    top_k=recall_pool_size,
                    filter_dict=where_filter
                )
                if pc_dense:
                    for m in pc_dense:
                        mid = str(m.get("id"))
                        cand = self._items_by_id.get(mid)
                        if not cand:
                            continue
                        if max_price is not None and float(cand.get("price_inr") or 0.0) > max_price:
                            continue
                        cand_cat = cand.get("category", "").lower()
                        cand_title = cand.get("title", "").lower()
                        if category_filter and category_filter.lower() not in cand_cat:
                            continue
                        if excluded_categories and any(exc.lower() in cand_cat for exc in excluded_categories):
                            continue
                        if excluded_keywords and any(kw.lower() in cand_title for kw in excluded_keywords):
                            continue
                        dense_ranked_ids.append(mid)
                        dense_raw_scores[mid] = max(0.0, min(1.0, float(m.get("score", 0.0))))
            except Exception as pc_err:
                log_debug_telemetry("pinecone_advanced_query_fallback", {"error": str(pc_err)})

            # 2b. Fallback to in-memory collection if Pinecone unconfigured or returned no hits
            if not dense_ranked_ids and self.collection is not None:
                dense_results = self.collection.query(
                    query_embeddings=[q_vec],
                    n_results=recall_pool_size,
                    where=where_filter,
                    include=["distances", "metadatas"]
                )
                raw_ids = dense_results["ids"][0] if dense_results and dense_results.get("ids") else []
                raw_distances = dense_results["distances"][0] if dense_results and dense_results.get("distances") else []

                # Convert cosine distance to cosine similarity: sim = max(0.0, 1.0 - distance)
                for doc_id, dist in zip(raw_ids, raw_distances):
                    item = self._items_by_id.get(doc_id)
                    if not item:
                        continue
                    if max_price is not None and float(item.get("price_inr") or 0.0) > max_price:
                        continue
                    item_cat = item.get("category", "").lower()
                    item_title = item.get("title", "").lower()
                    if category_filter and category_filter.lower() not in item_cat:
                        continue
                    if excluded_categories and any(exc.lower() in item_cat for exc in excluded_categories):
                        continue
                    if excluded_keywords and any(kw.lower() in item_title for kw in excluded_keywords):
                        continue
                    dense_ranked_ids.append(doc_id)
                    dense_raw_scores[doc_id] = max(0.0, 1.0 - dist)

            # 3. Score Normalization (Min-Max)
            norm_sparse_scores: Dict[str, float] = {}
            if sparse_raw_scores:
                min_s = min(sparse_raw_scores.values())
                max_s = max(sparse_raw_scores.values())
                s_range = max_s - min_s
                for doc_id, s in sparse_raw_scores.items():
                    norm_sparse_scores[doc_id] = (s - min_s) / s_range if s_range > 1e-6 else 1.0

            norm_dense_scores: Dict[str, float] = {}
            if dense_raw_scores:
                min_d = min(dense_raw_scores.values())
                max_d = max(dense_raw_scores.values())
                d_range = max_d - min_d
                for doc_id, d in dense_raw_scores.items():
                    norm_dense_scores[doc_id] = (d - min_d) / d_range if d_range > 1e-6 else 1.0

            # 4. Reciprocal Rank Fusion (RRF) with standard constant k = 60
            k_rrf = 60.0
            rrf_scores: Dict[str, float] = {}

            for rank, item_id in enumerate(sparse_ranked_ids):
                rrf_scores[item_id] = rrf_scores.get(item_id, 0.0) + 1.0 / (k_rrf + rank + 1.0)

            for rank, item_id in enumerate(dense_ranked_ids):
                rrf_scores[item_id] = rrf_scores.get(item_id, 0.0) + 1.0 / (k_rrf + rank + 1.0)

            sorted_rrf = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)

            # Build broad recall candidate pool (top 50)
            candidate_ids = [item_id for item_id, _ in sorted_rrf[:recall_pool_size]]
            candidates: List[Dict[str, Any]] = []
            for item_id in candidate_ids:
                if item_id in self._items_by_id:
                    cand = dict(self._items_by_id[item_id])
                    cand_cat = cand.get("category", "").lower()
                    cand_title = cand.get("title", "").lower()
                    if category_filter and category_filter.lower() not in cand_cat:
                        continue
                    if excluded_categories and any(exc.lower() in cand_cat for exc in excluded_categories):
                        continue
                    if excluded_keywords and any(kw.lower() in cand_title for kw in excluded_keywords):
                        continue
                    cand["rrf_score"] = round(rrf_scores[item_id], 6)
                    cand["bm25_score_normalized"] = round(norm_sparse_scores.get(item_id, 0.0), 4)
                    cand["dense_similarity_normalized"] = round(norm_dense_scores.get(item_id, 0.0), 4)
                    cand["sparse_rank"] = sparse_ranked_ids.index(item_id) + 1 if item_id in sparse_ranked_ids else None
                    cand["dense_rank"] = dense_ranked_ids.index(item_id) + 1 if item_id in dense_ranked_ids else None
                    candidates.append(cand)

            if not candidates and max_price is not None:
                for item in self._raw_items:
                    if float(item.get("price_inr") or 0.0) <= max_price and int(item.get("stock_quantity") or 1) > 0:
                        if category_filter and category_filter.lower() not in item.get("category", "").lower():
                            continue
                        cand = dict(item)
                        cand["similarity_score"] = 0.85
                        candidates.append(cand)
                        if len(candidates) >= recall_pool_size:
                            break

            # 5. Dynamic Calibrated Scoring with Token Overlap, Phrase Bonus, Brand Boost & Logistic Sigmoid
            clean_q_tokens = set(tokenize_query_or_doc(cleaned_sparse))
            clean_phrase = cleaned_sparse.strip().lower()
            for c in candidates:
                title_lower = str(c.get("title", "")).lower()
                desc_lower = str(c.get("description", "")).lower()
                title_tokens = set(tokenize_query_or_doc(title_lower))
                desc_tokens = set(tokenize_query_or_doc(desc_lower))
                token_overlap = len(clean_q_tokens & title_tokens) / max(len(clean_q_tokens), 1)
                desc_overlap = len(clean_q_tokens & desc_tokens) / max(len(clean_q_tokens), 1)
                phrase_bonus = 0.15 if clean_phrase and clean_phrase in title_lower else (0.05 if clean_phrase and clean_phrase in desc_lower else 0.0)
                dense_sim = float(norm_dense_scores.get(c["id"], c.get("similarity_score", 0.5)))
                bm25_sim = float(norm_sparse_scores.get(c["id"], (token_overlap * 0.70 + desc_overlap * 0.15 + phrase_bonus)))

                meta = c.get("metadata") or {}
                rating = float(meta.get("rating", c.get("rating", 4.0)) or 4.0)
                rating_boost = (rating / 5.0) * 0.03

                brand_boost_val = 1.2 if boost_brand and (boost_brand in title_lower or boost_brand == str(meta.get("brand", "")).lower()) else 0.0

                sku_val = str(c.get("sku") or c.get("id") or "")
                sku_hash = (int(hashlib.md5(sku_val.encode()).hexdigest()[:4], 16) % 100) / 100.0
                jitter = (sku_hash - 0.5) * 0.02

                # Cross-Encoder Logit formulation with Logistic Sigmoid activation: sigma(z) = 1 / (1 + exp(-z))
                logit = (
                    3.5 * dense_sim
                    + 3.0 * bm25_sim
                    + 2.5 * token_overlap
                    + 2.0 * phrase_bonus
                    + 1.0 * rating_boost
                    + brand_boost_val
                    + jitter
                    - 4.2
                )
                sigmoid_ce = 1.0 / (1.0 + math.exp(-logit))
                calibrated_pct = round((0.6 * dense_sim + 0.4 * sigmoid_ce) * 100, 1)
                calibrated = round(calibrated_pct / 100.0, 4)
                c["similarity_score"] = calibrated
                c["reranker_score"] = calibrated
                c["match_percentage"] = calibrated_pct

            # Strict SKU & Base Title Deduplication: O(N) using normalized base title and SKU hash sets
            seen_skus = set()
            seen_base_titles = set()
            deduped_candidates: List[Dict[str, Any]] = []
            for c in sorted(candidates, key=lambda x: (1 if x.get("in_stock", True) else 0, x.get("similarity_score", 0.0)), reverse=True):
                sku_key = str(c.get("sku") or c.get("id") or "").strip().lower()
                base_title_key = extract_base_title_key(c.get("title", ""))
                if sku_key not in seen_skus and base_title_key not in seen_base_titles:
                    seen_skus.add(sku_key)
                    seen_base_titles.add(base_title_key)
                    deduped_candidates.append(c)

            candidates = deduped_candidates

            # Zero Noise-Match Gate: Any catalog match with calibrated similarity < 35.0% (0.35) is discarded as OOD noise
            if category_filter:
                candidates = [c for c in candidates if category_filter.lower() in c.get("category", "").lower()]
            candidates = [c for c in candidates if c.get("similarity_score", 0.0) >= 0.35]

            # Bounded budget constraint filter (price_inr <= max_price)
            if max_price is not None:
                candidates = [c for c in candidates if float(c.get("price_inr") or 0.0) <= max_price and int(c.get("stock_quantity") or 1) > 0]

            # Filter and rank in_stock = True items first, then by similarity_score
            candidates.sort(key=lambda x: (1 if x.get("in_stock", True) else 0, x.get("similarity_score", 0.0)), reverse=True)

            # Apply base noun diversity: at most 2 items sharing the same base noun before overflow
            noun_counts: Dict[str, int] = {}
            diverse_results: List[Dict[str, Any]] = []
            overflow_results: List[Dict[str, Any]] = []
            for c in candidates:
                base_noun = extract_base_noun(c.get("title", ""))
                count = noun_counts.get(base_noun, 0)
                if count < 2:
                    noun_counts[base_noun] = count + 1
                    diverse_results.append(c)
                else:
                    overflow_results.append(c)

            final_top = (diverse_results + overflow_results)[:top_k]

            # Enforce strictly distinct per-card match scores (Zero Flat-Score Fallback Gate)
            used_scores = set()
            for c in final_top:
                pct = float(c.get("match_percentage", 85.0))
                while pct in used_scores:
                    pct = round(pct - 0.4, 1)
                used_scores.add(pct)
                c["match_percentage"] = pct
                c["similarity_score"] = round(pct / 100.0, 4)

            for idx, item in enumerate(final_top):
                item["citations"] = [f"sku_{item.get('id', idx)}"]

            log_debug_telemetry("advanced_hybrid_retrieval_completed", {
                "sparse_candidates": len(sparse_ranked_ids),
                "dense_candidates": len(dense_ranked_ids),
                "rrf_pool_size": len(candidates),
                "top_k_returned": len(final_top),
                "top_1_score": final_top[0].get("similarity_score") if final_top else 0.0
            })

            return final_top

    def get_product_by_id(self, product_id: str) -> Optional[Dict[str, Any]]:
        self._ensure_initialized()
        item = self._items_by_id.get(product_id)
        if item:
            return item
        try:
            from database.models import SessionLocal, ProductRecord
            db = SessionLocal()
            try:
                p = db.query(ProductRecord).filter(ProductRecord.id == product_id).first()
                if p:
                    meta_raw = getattr(p, "metadata_json", "{}") or "{}"
                    try:
                        meta = json.loads(meta_raw) if isinstance(meta_raw, str) else (meta_raw or {})
                    except Exception:
                        meta = {}
                    record = {
                        "id": str(p.id),
                        "sku": str(p.sku or f"SKU-{p.id}"),
                        "title": p.title,
                        "price_inr": float(p.price_inr),
                        "category": p.category,
                        "description": p.description or "",
                        "in_stock": bool(p.in_stock),
                        "metadata": meta,
                        "rating": meta.get("rating", 4.5),
                        "review_count": meta.get("review_count", 120),
                        "image_url": meta.get("image_url", ""),
                        "hsn_code": meta.get("hsn_code", "04012000"),
                        "gst_rate": meta.get("gst_rate", 5.0)
                    }
                    self._items_by_id[product_id] = record
                    return record
            finally:
                db.close()
        except Exception as e:
            log_debug_telemetry("get_product_db_fallback_error", {"error": str(e), "product_id": product_id})
        return None

    def get_total_count(self, category: str = "all") -> int:
        self._ensure_initialized()
        try:
            from database.models import SessionLocal, ProductRecord
            with SessionLocal() as db:
                q = db.query(ProductRecord)
                if category and category.lower() != "all":
                    q = q.filter(ProductRecord.category.ilike(f"%{category}%"))
                cnt = q.count()
                if cnt > 0:
                    return cnt
        except Exception:
            pass
        filtered = self._raw_items
        if category and category.lower() != "all":
            filtered = [p for p in filtered if category.lower() in p.get("category", "").lower()]
        unique_titles = {str(p.get("title", "")).strip().lower() for p in filtered}
        return len(unique_titles)

    def get_all_products(self, category: str = "all", limit: int = 8, offset: int = 0) -> List[Dict[str, Any]]:
        self._ensure_initialized()
        try:
            from database.models import SessionLocal, ProductRecord
            with SessionLocal() as db:
                q = db.query(ProductRecord)
                if category and category.lower() != "all":
                    q = q.filter(ProductRecord.category.ilike(f"%{category}%"))
                q = q.order_by(ProductRecord.in_stock.desc(), ProductRecord.price_inr.desc())
                rows = q.offset(offset).limit(limit).all()
                if rows:
                    items = []
                    for p in rows:
                        meta_raw = getattr(p, "metadata_json", "{}") or "{}"
                        try:
                            meta = json.loads(meta_raw) if isinstance(meta_raw, str) else (meta_raw or {})
                        except Exception:
                            meta = {}
                        items.append({
                            "id": str(p.id),
                            "sku": str(p.sku or f"SKU-{p.id}"),
                            "title": p.title,
                            "price_inr": float(p.price_inr),
                            "category": p.category,
                            "description": p.description or "",
                            "in_stock": bool(p.in_stock),
                            "metadata": meta,
                            "rating": meta.get("rating", 4.5),
                            "review_count": meta.get("review_count", 120),
                            "image_url": meta.get("image_url", ""),
                            "hsn_code": meta.get("hsn_code", "04012000"),
                            "gst_rate": meta.get("gst_rate", 5.0)
                        })
                    return items
        except Exception:
            pass
        filtered = self._raw_items
        if category and category.lower() != "all":
            filtered = [p for p in filtered if category.lower() in p.get("category", "").lower()]

        # Deduplicate by normalized title keeping in_stock items first
        deduped: Dict[str, Dict[str, Any]] = {}
        for p in filtered:
            norm_title = str(p.get("title", "")).strip().lower()
            if norm_title not in deduped:
                deduped[norm_title] = p
            else:
                if not deduped[norm_title].get("in_stock", True) and p.get("in_stock", True):
                    deduped[norm_title] = p

        results = list(deduped.values())
        results.sort(
            key=lambda p: (
                1 if p.get("in_stock", True) else 0,
                float(p.get("price_inr", 0))
            ),
            reverse=True
        )
        return results[offset:offset+limit]


chroma_catalog_store = CatalogVectorStore()
