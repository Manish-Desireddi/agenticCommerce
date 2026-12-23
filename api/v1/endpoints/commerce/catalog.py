"""Commerce API: catalog."""
import re
import json
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from core.telemetry import log_debug_telemetry
from core.security import (
    get_optional_identity,
    AuthenticatedIdentity,
)
from retrieval.chroma_store import chroma_catalog_store

from .facet_retrieval import aget_catalog_in_stock_count_cached, strip_command_meta_words

router = APIRouter()


@router.get("/catalog/count", summary="Get Total In-Stock Catalog SKU Count")
async def get_catalog_count(
    identity: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)
):
    count = await aget_catalog_in_stock_count_cached()
    return {
        "status": "success",
        "in_stock_sku_count": count,
        "count": count
    }


@router.get("/catalog", summary="Get catalog items with hybrid search and pagination")
async def get_catalog(
    category: str = "all",
    query: str = "",
    sort_by: str = "relevance",  # relevance, price_asc, price_desc
    in_stock_only: bool = False,
    limit: int = 12,
    offset: int = 0,
    identity: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)
):
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    in_stock_total = await aget_catalog_in_stock_count_cached()

    from database.models import AsyncSessionLocal
    from sqlalchemy import text

    try:
        async with AsyncSessionLocal() as db:
            where_clauses = []
            params: Dict[str, Any] = {"limit": limit, "offset": offset}

            from retrieval.chroma_store import extract_price_ceiling
            max_price_inr = extract_price_ceiling(query) if query else None
            if max_price_inr is not None:
                where_clauses.append("price_inr <= :max_price_ceiling")
                params["max_price_ceiling"] = float(max_price_inr)

            if in_stock_only:
                where_clauses.append("in_stock = true AND stock_quantity > 0")

            if category and category.lower() != "all":
                where_clauses.append("lower(category) = lower(:cat)")
                params["cat"] = category.strip()

            select_rank = "0.0 as rank"
            stripped_catalog_q = strip_command_meta_words(query) if query else ""
            if stripped_catalog_q:
                params["q"] = stripped_catalog_q
                where_clauses.append(
                    "(search_vector @@ plainto_tsquery('english', :q) OR title ILIKE '%' || :q || '%' OR description ILIKE '%' || :q || '%' OR title % :q)"
                )
                select_rank = "ts_rank_cd(search_vector, plainto_tsquery('english', :q)) as rank"
            elif query and query.strip() and max_price_inr is None:
                clean_q = query.strip()
                params["q"] = clean_q
                where_clauses.append(
                    "(search_vector @@ plainto_tsquery('english', :q) OR title ILIKE '%' || :q || '%' OR description ILIKE '%' || :q || '%' OR title % :q)"
                )
                select_rank = "ts_rank_cd(search_vector, plainto_tsquery('english', :q)) as rank"

            where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

            if sort_by == "price_asc":
                order_sql = "ORDER BY price_inr ASC"
            elif sort_by == "price_desc":
                order_sql = "ORDER BY price_inr DESC"
            elif query and query.strip():
                order_sql = "ORDER BY rank DESC, in_stock DESC, price_inr DESC"
            else:
                order_sql = """ORDER BY
                  in_stock DESC,
                  ROW_NUMBER() OVER (PARTITION BY split_part(title, ' (', 1) ORDER BY id) ASC,
                  md5(id) ASC"""

            count_sql = f"SELECT count(1) FROM public.products {where_sql}"
            res_cnt = await db.execute(text(count_sql), params)
            total_matching = res_cnt.scalar() or 0

            data_sql = f"""
                SELECT id, sku, title, category, price_inr, description, in_stock, stock_quantity, metadata, {select_rank}
                FROM public.products
                {where_sql}
                {order_sql}
                LIMIT :limit OFFSET :offset
            """
            res_data = await db.execute(text(data_sql), params)
            rows = res_data.fetchall()

            def _clean_description(desc: str, title: str) -> str:
                c = re.sub(r'^Official\s+[A-Za-z0-9\s]+(?:display|product|item|gear|collection|wear|apparel|hardware):\s*', '', desc, flags=re.IGNORECASE)
                return c.strip() or desc

            items = []
            for r in rows:
                title_str = str(r[2])
                meta = r[8] if isinstance(r[8], dict) else {}
                if isinstance(r[8], str):
                    try:
                        meta = json.loads(r[8])
                    except Exception:
                        meta = {}
                items.append({
                    "id": str(r[0]),
                    "sku": str(r[1] or f"SKU-{r[0]}"),
                    "title": title_str,
                    "category": str(r[3]),
                    "price_inr": float(r[4]),
                    "description": _clean_description(str(r[5] or ""), title_str),
                    "in_stock": bool(r[6]),
                    "stock_quantity": int(r[7] or 0),
                    "metadata": meta,
                    "rating": float(meta.get("rating", 4.5)),
                    "review_count": int(meta.get("review_count", 120)),
                    "image_url": str(meta.get("image_url", "")),
                    "hsn_code": str(meta.get("hsn_code", "8471")),
                    "gst_rate": float(meta.get("gst_rate", 18.0)),
                    "similarity_score": round(float(r[9]), 4) if len(r) > 9 and r[9] is not None else None
                })

            if total_matching == 0 and query and query.strip():
                # Hybrid semantic & BM25 fallback for conversational queries like 'A2 cow milk 10 minute delivery'
                chroma_recs = chroma_catalog_store.query_inventory(
                    query=query,
                    top_k=limit,
                    category_filter=category if category.lower() != "all" else None,
                    max_price_inr=max_price_inr
                )
                if chroma_recs:
                    return {
                        "status": "success",
                        "count": len(chroma_recs),
                        "total": len(chroma_recs),
                        "in_stock_sku_count": in_stock_total,
                        "offset": offset,
                        "limit": limit,
                        "items": chroma_recs
                    }

            return {
                "status": "success",
                "count": len(items),
                "total": total_matching,
                "in_stock_sku_count": in_stock_total,
                "offset": offset,
                "limit": limit,
                "items": items
            }
    except Exception as db_err:
        log_debug_telemetry("catalog_db_query_fallback", {"error": str(db_err)})
        if query and query.strip():
            from retrieval.chroma_store import extract_price_ceiling
            max_price_inr = extract_price_ceiling(query)
            items = chroma_catalog_store.query_inventory(query=query, top_k=limit, category_filter=category if category.lower() != "all" else None, max_price_inr=max_price_inr)
            return {
                "status": "success",
                "count": len(items),
                "total": len(items),
                "in_stock_sku_count": in_stock_total,
                "items": items
            }
        items = chroma_catalog_store.get_all_products(category=category, limit=limit, offset=offset)
        return {
            "status": "success",
            "count": len(items),
            "total": chroma_catalog_store.get_total_count(category=category),
            "in_stock_sku_count": in_stock_total,
            "items": items
        }


@router.get("/product/{product_id}", summary="Get Product Details with Agent Confidence Telemetry")
async def get_product_detail(
    product_id: str,
    identity: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)
):
    product = chroma_catalog_store.get_product_by_id(product_id)
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product with ID '{product_id}' not found in catalog."
        )

    prod_dict = dict(product)

    from core.config import settings
    price = float(prod_dict.get("price_inr", 0.0))
    passes_limit = price <= settings.transaction_single_limit_inr
    gating_status = "APPROVED" if passes_limit else "REQUIRES_OVERRIDE"

    # A product page has no query, so there is no real similarity, distance or hop count to report.
    # These stay null until a search turn supplies measured values.
    sim_calibrated = None
    dist_calibrated = None
    graph_hops = None

    rec_subagents = ["inventory_searcher", "policy_retriever"]
    if price > 10000:
        rec_subagents.append("gating_auditor")
    if price > 20000:
        rec_subagents.append("negotiator")

    agent_confidence = {
        "semantic_similarity_score": sim_calibrated,
        "vector_index_count": len(chroma_catalog_store._raw_items),
        "vector_similarity_score": sim_calibrated,
        "dense_vector_distance": dist_calibrated,
        "knowledge_graph_hops": graph_hops,
        "policy_gating_status": gating_status,
        "max_single_limit_inr": float(settings.transaction_single_limit_inr),
        "recommended_subagents": rec_subagents
    }

    # Emit telemetry so the HUD picks it up via websockets
    from core.redis_bus import redis_bus
    import asyncio
    
    # We must fire and forget or await, but since get_product_detail is async, we can await
    # Wait, redis_bus might not be connected if not used. It's safe to await.
    # We will await redis_bus.publish
    
    async def publish_telemetry():
        try:
            await redis_bus.publish("a2a:telemetry", {
                "event": "product_viewed",
                "product_id": product_id,
                "data": agent_confidence
            })
        except Exception:
            pass
            
    asyncio.create_task(publish_telemetry())

    return {
        "status": "success",
        "product": prod_dict,
        "agent_confidence": agent_confidence
    }


@router.get("/swarm-stats", summary="Get Live Multi-Agent Swarm Statistics")
async def get_swarm_stats(
    identity: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)
):
    """Returns real-time counts from Redis and Supabase for active negotiation sessions, saga reversals, and recurring mandates."""
    import time
    from core.redis_client import get_async_redis_client
    from database.models import AsyncSessionLocal, AuditRecord
    from sqlalchemy import select, func

    aredis = await get_async_redis_client()
    active_negotiation_sessions = 0
    pending_reversals = 0
    recurring_mandates_count = 0

    if aredis:
        try:
            nego_keys = await aredis.keys("nego:*") or []
            active_negotiation_sessions = len(set(k.split(":")[-1] for k in nego_keys if ":" in k))
        except Exception:
            pass

        try:
            saga_keys = await aredis.keys("saga:*") or []
            pending_reversals = len(saga_keys)
        except Exception:
            pass

        try:
            mandate_keys = await aredis.keys("mandate:*") or []
            recurring_mandates_count = len(mandate_keys)
        except Exception:
            pass

    try:
        async with AsyncSessionLocal() as db:
            res_rev = await db.execute(
                select(func.count(AuditRecord.audit_id)).filter(
                    AuditRecord.action.in_(["saga_rollback", "transaction_reversed", "refund_processed"])
                )
            )
            db_reversals = res_rev.scalar() or 0
            pending_reversals = max(pending_reversals, db_reversals)
    except Exception:
        pass

    return {
        "status": "success",
        "active_negotiation_sessions": active_negotiation_sessions,
        "pending_reversals": pending_reversals,
        "recurring_mandates_count": recurring_mandates_count,
        "active_agents": 6,
        "timestamp": time.time()
    }


@router.get("/product/{product_id}/cross-sells", summary="Graph RAG Frequently Bought Together")
async def get_cross_sells(product_id: str, identity: Optional[AuthenticatedIdentity] = Depends(get_optional_identity)):
    from retrieval.knowledge_graph import ecommerce_knowledge_graph
    from retrieval.chroma_store import chroma_catalog_store
    
    related_ids = ecommerce_knowledge_graph.find_frequently_bought_together(product_id, top_k=4)
    results = []
    for item in related_ids:
        # Assuming find_frequently_bought_together returns dicts with product id or something.
        pid = item.get("id") if isinstance(item, dict) else item
        if pid:
            p = chroma_catalog_store.get_product_by_id(pid)
            if p:
                results.append(p)
                
    # If graph is empty, fallback to category match
    if not results:
        p = chroma_catalog_store.get_product_by_id(product_id)
        if p and "category" in p:
            cat_items = chroma_catalog_store.search_catalog(p["category"], top_k=5)
            results = [x for x in cat_items if x["id"] != product_id][:4]

    return {"status": "success", "cross_sells": results}


@router.get("/graph", summary="Multi-Hop Knowledge Graph Dynamic Subgraph")
async def get_knowledge_graph_subgraph(query: Optional[str] = None, product_id: Optional[str] = None, category: Optional[str] = None):
    from retrieval.knowledge_graph import ecommerce_knowledge_graph
    return ecommerce_knowledge_graph.query_subgraph(query=query or "", product_id=product_id, category=category)


@router.get("/product/{product_id}/stock", summary="Real-time Inventory Check")
async def get_real_time_stock(product_id: str):
    """Stock the product page can show as verified: the products table (what settlement decrements) minus live
    holds. It used to read a field the catalog cache never sets, so every product showed in stock."""
    from services.inventory_lock import inventory_lock_manager
    stock = await inventory_lock_manager.availability_async(product_id)
    return {"status": "success", "in_stock": stock["available_stock"] > 0, **stock}
