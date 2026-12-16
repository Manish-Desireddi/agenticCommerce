"""Per-SKU unit cost access. Costs are confidential: only the negotiation floor and merchant admins read them.

A missing row means "no negotiable floor" (fail-closed upstream). Callers must never accept a cost
from request or tool arguments.
"""
from __future__ import annotations

from typing import Dict, Iterable, Optional

from sqlalchemy import select

from core.telemetry import log_debug_telemetry
from core.ttl_cache import TTLCache


_COST_CACHE = TTLCache(ttl_s=60.0)


async def get_unit_cost(product_id: str) -> Optional[float]:
    """Unit cost in INR, or None when no cost row exists / the database is unreachable."""
    if not product_id:
        return None
    return await _COST_CACHE.get_or_load(product_id, lambda: _load_unit_cost(product_id))


async def _load_unit_cost(product_id: str) -> Optional[float]:
    from database.models import AsyncSessionLocal, ProductCostRecord

    try:
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(select(ProductCostRecord.cost_inr).where(ProductCostRecord.product_id == product_id))
            ).first()
    except Exception as exc:
        log_debug_telemetry("product_cost_lookup_failed", {"error": type(exc).__name__})
        return None
    if not row or row[0] is None:
        return None
    cost = float(row[0])
    return cost if cost > 0 else None


async def upsert_unit_costs(costs: Dict[str, float], updated_by: str, source: str = "merchant_admin") -> Dict[str, str]:
    """Insert/update cost rows. Returns {product_id: 'created'|'updated'}. Raises LookupError for unknown
    products and ValueError for non-positive or above-list costs so a bad load never half-applies."""
    from datetime import datetime, timezone
    from database.models import AsyncSessionLocal, ProductCostRecord, ProductRecord

    ids = list(costs.keys())
    async with AsyncSessionLocal() as db:
        products = {
            p.id: p
            for p in (await db.execute(select(ProductRecord).where(ProductRecord.id.in_(ids)))).scalars().all()
        }
        missing = [pid for pid in ids if pid not in products]
        if missing:
            raise LookupError(f"Unknown product ids: {', '.join(sorted(missing)[:5])}")
        for pid, cost in costs.items():
            if not (float(cost) > 0):
                raise ValueError(f"Cost for {pid} must be positive.")
            if float(cost) > float(products[pid].price_inr):
                raise ValueError(f"Cost for {pid} exceeds its list price.")
        existing = {
            r.product_id: r
            for r in (await db.execute(select(ProductCostRecord).where(ProductCostRecord.product_id.in_(ids)))).scalars().all()
        }
        outcome: Dict[str, str] = {}
        now = datetime.now(timezone.utc)
        for pid, cost in costs.items():
            rec = existing.get(pid)
            if rec is None:
                db.add(ProductCostRecord(product_id=pid, cost_inr=round(float(cost), 2), source=source, updated_by=updated_by, updated_at=now))
                outcome[pid] = "created"
            else:
                rec.cost_inr = round(float(cost), 2)
                rec.source = source
                rec.updated_by = updated_by
                rec.updated_at = now
                outcome[pid] = "updated"
        await db.commit()
    for pid in outcome:
        _COST_CACHE.invalidate(pid)
    return outcome
