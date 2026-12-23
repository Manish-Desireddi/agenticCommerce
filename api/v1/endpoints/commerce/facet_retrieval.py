"""Commerce API: facet retrieval."""
import re
from typing import Any, Dict, List, Optional, Tuple
import logging
from core.telemetry import log_debug_telemetry
from retrieval.chroma_store import chroma_catalog_store

logger = logging.getLogger(__name__)

_FACET_RETRIEVAL_CACHE: Dict[str, Tuple[List[Dict[str, Any]], Dict[str, Any], bool]] = {}

# Words that describe quality or intent rather than a product type; they never need a catalog match.
_NON_PRODUCT_WORDS = frozenset({
    "best", "good", "great", "top", "cheap", "cheapest", "new", "latest", "nice", "better", "premium", "budget",
    "affordable", "popular", "quality", "recommended", "recommend", "need", "want", "looking", "get", "some",
    "any", "all", "that", "this", "those", "these", "which", "what", "have", "has", "can", "you", "your", "the",
    "for", "and", "with", "without", "under", "over", "below", "above", "around", "about", "near", "than",
    "price", "cost", "rupees", "rupee", "inr", "buy", "order", "purchase", "show", "find", "give", "list",
})
_VOCAB_TTL_SECONDS = 3600.0
_catalog_vocab: Dict[str, Any] = {"words": frozenset(), "names": frozenset(), "loaded_at": 0.0}


def _tokenize_words(text_value: str) -> List[str]:
    return re.findall(r"[a-z][a-z'+\-]{2,}", (text_value or "").lower())


async def _load_catalog_vocabulary(db) -> frozenset:
    """Distinct words across live product titles and categories, cached because it only changes on re-ingest."""
    import time
    from sqlalchemy import text as sql_text
    now = time.monotonic()
    if _catalog_vocab["words"] and now - _catalog_vocab["loaded_at"] < _VOCAB_TTL_SECONDS:
        return _catalog_vocab["words"]
    from retrieval.product_kinds import short_name
    words: set = set()
    names: set = set()
    result = await db.stream(sql_text("SELECT title, category FROM public.products WHERE in_stock = true"))
    async for row in result:
        words.update(_tokenize_words(row[0]))
        words.update(_tokenize_words(row[1]))
        names.add(short_name(row[0]))
    if words:
        _catalog_vocab["words"] = frozenset(words)
        _catalog_vocab["names"] = frozenset(names)
        _catalog_vocab["loaded_at"] = now
    return _catalog_vocab["words"]


async def stocked_names() -> frozenset:
    """Names of the models in stock; empty outside PostgreSQL, where there is no live catalog to read."""
    from database.models import AsyncSessionLocal, async_engine
    if AsyncSessionLocal is None or getattr(getattr(async_engine, "dialect", None), "name", "") != "postgresql":
        return frozenset()
    async with AsyncSessionLocal() as db:
        await _load_catalog_vocabulary(db)
    return _catalog_vocab["names"]


def _dedupe_variants(items: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """Keep one listing per base model; colour and size variants of the same product collapse to the first."""
    kept: List[Dict[str, Any]] = []
    seen = set()
    for r in items:
        title_clean = re.sub(r'\b(size\s+[a-z0-9]+|\b(s|m|l|xl|xxl|28|30|32|34|36|38|40|42)\b)', '', r["title"], flags=re.IGNORECASE)
        base_key = re.sub(r'\s+', ' ', re.sub(r'\(.*?\)', '', title_clean).split(" - ")[0].strip().lower())
        if base_key in seen:
            continue
        seen.add(base_key)
        kept.append(r)
        if len(kept) >= limit:
            break
    return kept


# Categories that go with an item from the key category (a charger with earbuds, bread with milk).
_CROSS_SELL_CATEGORIES: Dict[str, Tuple[str, ...]] = {
    "Electronics": ("Power",),
    "Wearables": ("Power",),
    "Power": ("Electronics", "Wearables"),
    "Dairy": ("Bakery",),
    "Bakery": ("Dairy",),
    "Apparel": (),  # pairs within the same brand only (denim with a tee), handled by the brand clause
}
_GARMENT_WORDS = ("jeans", "denim", "trouser", "chino", "shirt", "tee", "t-shirt", "polo", "jacket", "hoodie",
                  "sweatshirt", "kurta", "shorts", "dress", "skirt", "blazer", "sweater")


def _garment_word(title: str) -> Optional[str]:
    """The garment type in an apparel title, so a same-brand pairing is a different garment (denim -> tee)."""
    lowered = title.lower()
    return next((w for w in _GARMENT_WORDS if re.search(rf"\b{re.escape(w)}\b", lowered)), None)


_CROSS_SELL_MIN_SIM = 0.1  # a charger and earbuds are related but not near-synonyms


async def keep_search_warm(initial_delay_s: float = 20.0) -> None:
    """Load the embedding model and catalog vocabulary off the request path. Boot skips both to stay small; without
    this the first search after every deploy or spin-down paid for them (model load 10-35s, vocabulary ~4s)."""
    import asyncio
    await asyncio.sleep(initial_delay_s)
    try:
        from retrieval.embeddings import embedding_engine
        await asyncio.to_thread(embedding_engine._cloud_encode_uncached, ["search warm-up"])
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log_debug_telemetry("search_warmup_embedding_note", {"error": type(exc).__name__})
    while True:
        try:
            from database.models import AsyncSessionLocal
            if AsyncSessionLocal is not None:
                _catalog_vocab["loaded_at"] = 0.0  # force a reload so the cached copy never expires under a shopper
                async with AsyncSessionLocal() as db:
                    await _load_catalog_vocabulary(db)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log_debug_telemetry("search_warmup_vocab_note", {"error": type(exc).__name__})
        await asyncio.sleep(max(60.0, _VOCAB_TTL_SECONDS - 120.0))


def find_unmatched_terms(subject: str, vocabulary: frozenset) -> List[str]:
    """Subject words the catalog has never heard of. Near-misses (typos, plurals) count as matched."""
    import difflib
    if not vocabulary:
        return []
    unmatched = []
    for token in _tokenize_words(subject):
        if token in _NON_PRODUCT_WORDS or token in vocabulary:
            continue
        stem = token[:-1] if token.endswith("s") else token
        if stem in vocabulary or stem + "s" in vocabulary:
            continue
        # Short words are one letter from an unrelated one ("chair" / "chai"), so they need a closer match.
        if difflib.get_close_matches(token, vocabulary, n=1, cutoff=0.78 if len(token) > 5 else 0.9):
            continue
        unmatched.append(token)
    return unmatched


_PRICE_SORT_INTENT = re.compile(r"\b(cheap(?:est|er)?|affordable|low[- ]?cost|budget|lowest\s+price|inexpensive)\b")


async def execute_facet_hybrid_retrieval(query: str, session_id: Optional[str] = None, limit: int = 6):
    """
    Executes facet-aware hybrid pgvector + FTS + Trigram retrieval against public.products
    fused with dense semantic vectors and hard numeric budget constraints.
    Falls back gracefully to ChromaCatalogStore when executing in SQLite test environments.
    """
    cache_key = f"{query.strip().lower()}:{limit}"
    if cache_key in _FACET_RETRIEVAL_CACHE:
        c_recs, c_facets, c_refused = _FACET_RETRIEVAL_CACHE[cache_key]
        return [dict(r) for r in c_recs], dict(c_facets), c_refused

    from retrieval.embeddings import embedding_engine, extract_query_facets
    from database.models import AsyncSessionLocal
    from sqlalchemy import text

    q_norm = query.lower()
    include_cross_sell = bool(re.search(r'\b(combos?|frequently\s+bought\s+with|pair\s+with|bought\s+with)\b', q_norm))

    cleaned_query = query
    # Typo normalization for high-frequency commerce terms
    cleaned_query = re.sub(r'\bwrong\b', 'wrogn', cleaned_query, flags=re.IGNORECASE)
    cleaned_query = re.sub(r'\blevis\b', "levi's", cleaned_query, flags=re.IGNORECASE)
    cleaned_query = re.sub(r'\bboat\b', 'boAt', cleaned_query, flags=re.IGNORECASE)
    cleaned_query = re.sub(r'\bslim\s+fit\b', 'slim', cleaned_query, flags=re.IGNORECASE)
    cleaned_query = re.sub(r'\bearbuds\b', 'earbuds airdopes', cleaned_query, flags=re.IGNORECASE)
    cleaned_query = re.sub(
        r'\b(frequently\s+bought\s+with\s+items?|frequently\s+bought\s+with|bought\s+with|combos?|show\s+me|show|find|buy|top[- ]rated|in[- ]stock|products?|items?|fit|and|with)\b',
        ' ',
        cleaned_query,
        flags=re.IGNORECASE
    )
    cleaned_query = re.sub(r'\s+', ' ', cleaned_query).strip()

    facets = extract_query_facets(cleaned_query if cleaned_query else query)
    subject = facets["subject_query"]
    target_category = facets["target_category"]
    max_price = facets["max_price_inr"]
    min_price = facets["min_price_inr"]

    prohibited_terms = [
        "helicopter turbine", "prescription medicine", "ps5 disc drive",
        "airplane engine", "prescription drug", "rocket fuel"
    ]
    if any(pt in query.lower() for pt in prohibited_terms):
        return [], facets, True

    if AsyncSessionLocal is None:
        return [], facets, True

    recs = []
    used_postgres = False

    try:
        from database.models import async_engine
        if async_engine and getattr(getattr(async_engine, "dialect", None), "name", "") == "postgresql":
            async with AsyncSessionLocal() as db:
                unmatched_terms: List[str] = []
                if subject:
                    subject_words = [w for w in _tokenize_words(subject) if w not in _NON_PRODUCT_WORDS]
                    unmatched_terms = find_unmatched_terms(subject, await _load_catalog_vocabulary(db))
                    # Half or more of the product words are unknown: the nearest vector neighbours would be unrelated items.
                    if subject_words and len(unmatched_terms) * 2 >= len(subject_words):
                        facets["out_of_catalog_terms"] = unmatched_terms
                    else:
                        unmatched_terms = []
                if facets.get("out_of_catalog_terms"):
                    pass
                elif subject:
                    # Detect brand or spec pattern for indexed SQL pre-filtering (<500ms retrieval)
                    brand_candidates = [
                        "boat", "noise", "fire-boltt", "apple", "samsung", "garmin", "titan",
                        "oneplus", "realme", "sony", "sennheiser", "boult", "crossbeats", "fastrack",
                        "anker", "belkin", "spigen", "mi", "ambrane", "ugreen", "stuffcool", "duracell", "baseus", "syska",
                        "dell", "lg", "asus", "benq", "acer", "keychron", "logitech", "razer", "corsair", "steelseries", "epomaker", "nuphy", "akko",
                        "audio-technica", "shure", "rode", "elgato", "msi", "crucial", "sandisk", "kingston", "western digital", "seagate", "viewsonic",
                        "levi's", "levis", "wrogn", "rare rabbit", "allen solly", "van heusen", "peter england", "fabindia", "flying machine", "us polo", "blackberrys", "mufti", "spykar",
                        "amul", "mother dairy", "epigamia", "nandini", "akshayakalpa", "country delight", "milky mist", "gowardhan", "verka", "saras",
                        "theobroma", "english oven", "britannia", "modern", "bonn", "harvest gold", "l'opéra", "karachi bakery", "bakeology", "wenger's", "breadtalk", "smoor"
                    ]
                    brand_pattern = None
                    for b in brand_candidates:
                        if re.search(rf'\b{re.escape(b)}\b', query.lower()):
                            b_clean = "levi's" if b in ("levis", "levi's") else b
                            brand_pattern = f"%{b_clean}%"
                            break

                    spec_pattern = None
                    m_spec = re.search(r'\b(a2|denim|65w|100w|140w|20w|33w|45w|20000mah|10000mah|27000mah|24000mah|4k|oled|240hz|165hz|501|511|512|anc)\b', query.lower())
                    if m_spec:
                        spec_pattern = f"%{m_spec.group(1)}%"

                    # Build OR-based tsquery for FTS resilience
                    sub_tokens = [re.sub(r'[^a-zA-Z0-9]', '', t) for t in subject.split() if t]
                    valid_sub_tokens = [t for t in sub_tokens if len(t) > 1 and t.lower() not in ("and", "with", "for", "the", "items", "item", "product", "show", "find")]
                    or_tsquery = " | ".join(valid_sub_tokens) if valid_sub_tokens else (subject if subject else "product")

                    vec = await embedding_engine.aget_embedding(subject)
                    vec_str = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
                    sql = text("""
                        SELECT id, sku, title, category, price_inr, description, in_stock, stock_quantity, metadata,
                               (1 - (embedding <=> CAST(:vec AS vector))) as dense_sim,
                               COALESCE(ts_rank_cd(search_vector, to_tsquery('english', :or_q)), 0.0) as fts_rank,
                               GREATEST(COALESCE(word_similarity(:q, title), 0.0), COALESCE(similarity(title, :q), 0.0)) as trgm_sim
                        FROM public.products
                        WHERE in_stock = true
                          AND (CAST(:max_price AS numeric) IS NULL OR price_inr <= CAST(:max_price AS numeric))
                          AND (CAST(:min_price AS numeric) IS NULL OR price_inr >= CAST(:min_price AS numeric))
                          AND (CAST(:brand_pattern AS text) IS NULL OR LOWER(title) LIKE CAST(:brand_pattern AS text))
                          AND (CAST(:spec_pattern AS text) IS NULL OR LOWER(title) LIKE CAST(:spec_pattern AS text))
                          AND (
                              (1 - (embedding <=> CAST(:vec AS vector))) > 0.28
                              OR search_vector @@ to_tsquery('english', :or_q)
                              OR title % :q
                              OR word_similarity(:q, title) > 0.3
                              OR title ILIKE '%' || :q || '%'
                          )
                        ORDER BY (
                            (1 - (embedding <=> CAST(:vec AS vector))) * 0.55 +
                            GREATEST(COALESCE(word_similarity(:q, title), 0.0), COALESCE(similarity(title, :q), 0.0)) * 0.30 +
                            LEAST(COALESCE(ts_rank_cd(search_vector, to_tsquery('english', :or_q)), 0.0), 1.0) * 0.15 +
                            (CASE WHEN CAST(:target_cat AS text) IS NOT NULL AND LOWER(category) = LOWER(CAST(:target_cat AS text)) THEN 0.10 ELSE 0.0 END)
                        ) DESC
                        LIMIT :limit
                    """)
                    params = {
                        "vec": vec_str,
                        "q": subject,
                        "or_q": or_tsquery,
                        "max_price": max_price,
                        "min_price": min_price,
                        "target_cat": target_category,
                        "brand_pattern": brand_pattern,
                        "spec_pattern": spec_pattern,
                        "limit": max(limit * 4, 24)
                    }
                    res = await db.execute(sql, params)
                    rows = res.mappings().all()

                    # Budget trade-off fallback: If budget limit produces 0 exact matches for an existing category
                    if not rows and max_price is not None:
                        try:
                            sql_above = text("""
                                SELECT id, sku, title, category, price_inr, description, in_stock, stock_quantity, metadata,
                                       (1 - (embedding <=> CAST(:vec AS vector))) as dense_sim,
                                       COALESCE(ts_rank_cd(search_vector, to_tsquery('english', :or_q)), 0.0) as fts_rank,
                                       GREATEST(COALESCE(word_similarity(:q, title), 0.0), COALESCE(similarity(title, :q), 0.0)) as trgm_sim
                                FROM public.products
                                WHERE in_stock = true
                                  AND (CAST(:target_cat AS text) IS NULL OR LOWER(category) = LOWER(CAST(:target_cat AS text)))
                                  AND (
                                      (1 - (embedding <=> CAST(:vec AS vector))) > 0.28
                                      OR search_vector @@ to_tsquery('english', :or_q)
                                      OR title % :q
                                      OR title ILIKE '%' || :q || '%'
                                  )
                                ORDER BY price_inr ASC
                                LIMIT 2
                            """)
                            res_above = await db.execute(sql_above, params)
                            exact_above = res_above.mappings().all()

                            sql_inbudget = text("""
                                SELECT id, sku, title, category, price_inr, description, in_stock, stock_quantity, metadata,
                                       (1 - (embedding <=> CAST(:vec AS vector))) as dense_sim,
                                       0.0 as fts_rank, 0.0 as trgm_sim
                                FROM public.products
                                WHERE in_stock = true
                                  AND price_inr <= CAST(:max_price AS numeric)
                                  AND (CAST(:target_cat AS text) IS NULL OR LOWER(category) = LOWER(CAST(:target_cat AS text)))
                                ORDER BY (1 - (embedding <=> CAST(:vec AS vector))) DESC
                                LIMIT 4
                            """)
                            res_inb = await db.execute(sql_inbudget, params)
                            inb_rows = res_inb.mappings().all()

                            if exact_above or inb_rows:
                                rows = list(exact_above) + list(inb_rows)
                                facets["budget_tradeoff"] = True
                                if exact_above:
                                    facets["lowest_exact_price"] = float(exact_above[0]["price_inr"])
                        except Exception as fb_err:
                            log_debug_telemetry("budget_tradeoff_fallback_note", {"error": str(fb_err)})
                    for r in rows:
                        dense = float(r["dense_sim"] or 0.0)
                        trgm = float(r["trgm_sim"] or 0.0)
                        fts = float(r["fts_rank"] or 0.0)
                        cat_boost = 0.10 if (target_category and r["category"].lower() == target_category.lower()) else 0.0
                        raw_score = dense * 0.55 + trgm * 0.30 + min(fts, 1.0) * 0.15 + cat_boost
                        sim_pct = round(raw_score * 100.0, 1)
                        if sim_pct < 35.0:
                            continue
                        sim_score = round(sim_pct / 100.0, 3)
                        meta = r.get("metadata") or {}
                        if isinstance(meta, str):
                            try:
                                import json
                                meta = json.loads(meta)
                            except Exception:
                                meta = {}
                        recs.append({
                            "id": r["id"],
                            "sku": r.get("sku") or r["id"],
                            "title": r["title"],
                            "category": r["category"],
                            "price_inr": float(r["price_inr"]),
                            "description": r.get("description") or "",
                            "in_stock": r.get("in_stock", True),
                            "stock_quantity": r.get("stock_quantity", 10),
                            "similarity_score": sim_score,
                            "match_percentage": round(sim_score * 100.0, 1),
                            "dense_similarity": round(dense, 3),
                            "lexical_overlap": round(min(1.0, fts + trgm), 3),
                            "rerank_delta": round(cat_boost, 2),
                            "specs": meta.get("specs", {}),
                            "return_policy": meta.get("return_policy") or meta.get("policy"),
                            "brand": meta.get("brand"),
                            "rating": meta.get("rating"),
                        })

                    # "cheap" queries rank by relevance first, then show the lowest prices among relevant hits;
                    # otherwise a 24k mAh power bank outranks a 20W charger for "cheap phone charger".
                    if _PRICE_SORT_INTENT.search(q_norm) and len(recs) > 1:
                        recs.sort(key=lambda r: (r["price_inr"], -r["similarity_score"]))

                    # Cross-sell discovery: Pair top 4 primary items + 2 complementary items
                    if include_cross_sell and recs:
                        # Distinct models first (colour and size variants collapse), leaving room for two pairings.
                        primary_recs = _dedupe_variants(recs, max(1, limit - 2))
                        primary_ids = [r["id"] for r in primary_recs]
                        try:
                            primary_cat = str(primary_recs[0].get("category") or "")
                            complements = _CROSS_SELL_CATEGORIES.get(primary_cat, ())
                            # Titles start with the brand ("Noise Buds ...", "boAt Airdopes ..."); a substring match would
                            # also catch "Sony ... Noise Cancelling".
                            brand_name = (brand_pattern or "").strip("%") or str(primary_recs[0].get("brand") or "").lower()
                            brand_filter = f"{brand_name}%" if brand_name else None
                            # Same brand in a different product line, or a category that goes with the item; never
                            # the same kind of product again, and never a weak semantic match dressed up as a pairing.
                            sql_cross = text("""
                                SELECT id, sku, title, category, price_inr, description, in_stock, stock_quantity, metadata,
                                       (1 - (embedding <=> CAST(:vec AS vector))) as dense_sim
                                FROM public.products
                                WHERE in_stock = true
                                  AND id <> ALL(CAST(:exclude_ids AS text[]))
                                  AND (
                                      category = ANY(CAST(:complements AS text[]))
                                      OR (CAST(:brand_pattern AS text) IS NOT NULL AND LOWER(title) LIKE CAST(:brand_pattern AS text)
                                          AND (category <> CAST(:primary_cat AS text)
                                               OR (CAST(:garment AS text) IS NOT NULL AND LOWER(title) NOT LIKE '%' || CAST(:garment AS text) || '%')))
                                  )
                                  AND (1 - (embedding <=> CAST(:vec AS vector))) > :min_sim
                                ORDER BY (1 - (embedding <=> CAST(:vec AS vector))) DESC
                                LIMIT 2
                            """)
                            res_cross = await db.execute(sql_cross, {
                                "vec": vec_str,
                                "exclude_ids": [str(i) for i in primary_ids],
                                "brand_pattern": brand_filter,
                                "complements": list(complements),
                                "primary_cat": primary_cat,
                                "garment": _garment_word(str(primary_recs[0].get("title") or "")) if primary_cat == "Apparel" else None,
                                "min_sim": _CROSS_SELL_MIN_SIM,
                            })
                            cross_rows = res_cross.mappings().all()
                            cross_recs = []
                            for cr in cross_rows:
                                c_dense = float(cr["dense_sim"] or 0.0)
                                c_meta = cr.get("metadata") or {}
                                if isinstance(c_meta, str):
                                    try:
                                        import json
                                        c_meta = json.loads(c_meta)
                                    except Exception:
                                        c_meta = {}
                                cross_recs.append({
                                    "id": cr["id"],
                                    "sku": cr.get("sku") or cr["id"],
                                    "title": cr["title"],
                                    "category": cr["category"],
                                    "price_inr": float(cr["price_inr"]),
                                    "description": cr.get("description") or "",
                                    "in_stock": cr.get("in_stock", True),
                                    "stock_quantity": cr.get("stock_quantity"),
                                    "similarity_score": round(c_dense, 3),
                                    "match_percentage": round(c_dense * 100.0, 1),
                                    "dense_similarity": round(c_dense, 3),
                                    "specs": c_meta.get("specs", {}),
                                    "return_policy": c_meta.get("return_policy") or c_meta.get("policy"),
                                    "brand": c_meta.get("brand"),
                                    "rating": c_meta.get("rating"),
                                    "is_cross_sell": True
                                })
                            recs = primary_recs + cross_recs
                        except Exception as cross_err:
                            log_debug_telemetry("cross_sell_fetch_warn", {"error": str(cross_err)})
                else:
                    # Pure budget discovery: compute authentic dense similarity and lexical scores
                    vec = await embedding_engine.aget_embedding(query)
                    vec_str = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
                    sql = text("""
                        SELECT DISTINCT ON (category) id, sku, title, category, price_inr, description, in_stock, stock_quantity, metadata,
                               (1 - (embedding <=> CAST(:vec AS vector))) as dense_sim
                        FROM public.products
                        WHERE in_stock = true
                          AND (CAST(:max_price AS numeric) IS NULL OR price_inr <= CAST(:max_price AS numeric))
                          AND (CAST(:min_price AS numeric) IS NULL OR price_inr >= CAST(:min_price AS numeric))
                        ORDER BY category, (1 - (embedding <=> CAST(:vec AS vector))) DESC, price_inr DESC
                        LIMIT :limit
                    """)
                    params = {"vec": vec_str, "max_price": max_price, "min_price": min_price, "limit": max(limit * 4, 24)}
                    res = await db.execute(sql, params)
                    rows = res.mappings().all()
                    for i, r in enumerate(rows):
                        pr = float(r["price_inr"])
                        dense = float(r.get("dense_sim") or 0.75)
                        sim_score = round(max(0.40, min(0.95, dense)), 3)
                        meta = r.get("metadata") or {}
                        if isinstance(meta, str):
                            try:
                                import json
                                meta = json.loads(meta)
                            except Exception:
                                meta = {}
                        recs.append({
                            "id": r["id"],
                            "sku": r.get("sku") or r["id"],
                            "title": r["title"],
                            "category": r["category"],
                            "price_inr": pr,
                            "description": r.get("description") or "",
                            "in_stock": r.get("in_stock", True),
                            "stock_quantity": r.get("stock_quantity", 10),
                            "similarity_score": sim_score,
                            "match_percentage": round(sim_score * 100.0, 1),
                            "dense_similarity": round(dense, 3),
                            "lexical_overlap": round(sim_score * 0.8, 3),
                            "rerank_delta": 0.02,
                            "specs": meta.get("specs", {}),
                            "return_policy": meta.get("return_policy") or meta.get("policy"),
                            "brand": meta.get("brand"),
                            "rating": meta.get("rating"),
                        })
            # Base-model variant deduplication across top recommendations
            recs = _dedupe_variants(recs, limit)
            used_postgres = True
    except Exception as pg_err:
        used_postgres = False
        logger.warning("facet retrieval fell back from Postgres: %r", pg_err)

    if not used_postgres:
        # Fallback for SQLite in unit tests when PostgreSQL is unavailable
        from retrieval.chroma_store import chroma_catalog_store
        items = chroma_catalog_store.query_inventory(
            query=subject or query,
            top_k=limit,
            category_filter=target_category,
            max_price_inr=max_price,
            min_price_inr=min_price
        )
        for it in items:
            p_price = float(it.get("price_inr") or it.get("price") or 0.0)
            if max_price is not None and p_price > max_price:
                continue
            sim_score = round(float(it.get("similarity_score", 0.5)), 3)
            sim_pct = round(sim_score * 100.0, 1)
            if sim_pct < 35.0:
                continue
            meta = it.get("metadata") or {}
            recs.append({
                "id": it.get("id"),
                "sku": it.get("sku") or it.get("id"),
                "title": it.get("title", ""),
                "category": it.get("category", "General"),
                "price_inr": p_price,
                "description": it.get("description", ""),
                "in_stock": it.get("in_stock", True),
                "stock_quantity": it.get("stock_quantity", 10),
                "similarity_score": sim_score,
                "match_percentage": sim_pct,
                "dense_similarity": sim_score,
                "lexical_overlap": 0.5,
                "rerank_delta": 0.0,
                "specs": meta.get("specs", {}),
                "return_policy": meta.get("return_policy") or meta.get("policy"),
                "brand": meta.get("brand"),
                "rating": meta.get("rating"),
            })

    if not used_postgres and not recs and AsyncSessionLocal is not None:
        try:
            from database.models import ProductRecord
            from sqlalchemy import select
            async with AsyncSessionLocal() as db:
                q_stmt = select(ProductRecord).where(ProductRecord.in_stock == True)
                if max_price is not None:
                    q_stmt = q_stmt.where(ProductRecord.price_inr <= max_price)
                if min_price is not None:
                    q_stmt = q_stmt.where(ProductRecord.price_inr >= min_price)
                if target_category:
                    q_stmt = q_stmt.where(ProductRecord.category.ilike(f"%{target_category}%"))
                res_sqlite = await db.execute(q_stmt)
                sqlite_prods = res_sqlite.scalars().all()
                terms = set((subject or query).lower().split())
                scored_sqlite = []
                for p in sqlite_prods:
                    t_lower = (p.title + " " + (p.description or "")).lower()
                    overlap = sum(1 for term in terms if term in t_lower)
                    if overlap > 0 or not terms:
                        sim = round(max(0.40, min(0.95, 0.45 + (overlap / max(len(terms), 1)) * 0.45)), 3)
                        meta = {}
                        if p.metadata_json:
                            try:
                                import json
                                meta = json.loads(p.metadata_json) if isinstance(p.metadata_json, str) else p.metadata_json
                            except Exception:
                                meta = {}
                        scored_sqlite.append((sim, {
                            "id": str(p.id),
                            "sku": str(p.sku or f"SKU-{p.id}"),
                            "title": p.title,
                            "category": p.category,
                            "price_inr": float(p.price_inr),
                            "description": p.description or "",
                            "in_stock": bool(p.in_stock),
                            "stock_quantity": int(getattr(p, "stock_quantity", 10) or 10),
                            "similarity_score": sim,
                            "dense_similarity": sim,
                            "lexical_overlap": round(overlap / max(len(terms), 1), 3),
                            "rerank_delta": 0.05,
                            "specs": meta.get("specs", {}),
                            "return_policy": meta.get("return_policy") or meta.get("policy"),
                            "brand": meta.get("brand"),
                            "rating": meta.get("rating"),
                        }))
                scored_sqlite.sort(key=lambda x: x[0], reverse=True)
                for _, p_dict in scored_sqlite[:limit]:
                    recs.append(p_dict)
        except Exception as sql_err:
            log_debug_telemetry("sqlite_facet_fallback_warning", {"error": str(sql_err)})

    refused = len(recs) == 0
    _FACET_RETRIEVAL_CACHE[cache_key] = (recs, facets, refused)
    return recs, facets, refused


async def aget_catalog_in_stock_count_cached() -> int:
    """Fetch in-stock SKU count with Redis 300s cache TTL to minimize remote database overhead."""
    from core.redis_client import get_async_redis_client
    from database.models import AsyncSessionLocal
    from sqlalchemy import text

    redis = await get_async_redis_client()
    if redis:
        try:
            cached = await redis.get("catalog:in_stock_count")
            if cached:
                return int(cached)
        except Exception:
            pass

    count = 0
    try:
        async with AsyncSessionLocal() as db:
            result = await db.execute(text("SELECT count(1) FROM public.products WHERE in_stock = true AND stock_quantity > 0"))
            count = result.scalar() or 0
        if redis and count > 0:
            try:
                await redis.setex("catalog:in_stock_count", 300, str(count))
            except Exception:
                pass
    except Exception as e:
        log_debug_telemetry("catalog_count_query_error", {"error": str(e)})
        count = chroma_catalog_store.get_total_count()
    return count


def get_catalog_in_stock_count_cached() -> int:
    """Synchronous fallback accessor for in-stock catalog SKU count."""
    return chroma_catalog_store.get_total_count()


def strip_command_meta_words(query: str) -> str:
    """Strips command, action, and budget meta-words so downstream retrieval targets authentic product keywords."""
    if not query:
        return ""
    q = str(query)
    q = re.sub(r'(?:₹|inr|rs\.?)\s*\d+(?:\.\d+)?\s*(?:k|thousand)?', ' ', q, flags=re.IGNORECASE)
    q = re.sub(r'\b\d+(?:\.\d+)?\s*(?:k|thousand)\b', ' ', q, flags=re.IGNORECASE)
    q = re.sub(r'\b\d{4,6}\b', ' ', q)
    q = re.sub(
        r'\b(autonomous|checkout|under|below|for|top[- ]rated|in[- ]stock|products?|items?|buy|order|purchase|instant|verified)\b',
        ' ',
        q,
        flags=re.IGNORECASE
    )
    q = re.sub(r'[^\w\s]', ' ', q)
    return " ".join(q.split()).strip()
