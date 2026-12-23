"""Fills a multi-item set from the catalog: the shopping agent names the parts, code finds them within the budget.

The agent already works out what a setup needs, so there is no second model call here. A part the store doesn't have is
reported next to the parts it does have; one missing part never sinks the set. Prices are catalog prices and no discount
is invented.
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Dict, List, Optional

from retrieval.product_kinds import product_kind, wanted_kind

MIN_PARTS, MAX_PARTS = 2, 6
OPTIONS_PER_PART = 3
_OPTION_FIELDS = ("id", "title", "brand", "category", "price_inr", "in_stock", "stock_quantity")   # the model reads 5,000 characters
PARALLEL_SEARCHES = 3   # the hosted database pool holds a handful of connections for everyone

Search = Callable[[str, Optional[float]], Awaitable[Dict[str, Any]]]
Check = Callable[[List[Dict[str, Any]]], Dict[str, Any]]


def read_parts(parts: Any, to_number: Callable[[Any], Optional[float]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for p in parts if isinstance(parts, list) else []:
        p = p if isinstance(p, dict) else {"search": p}
        search = str(p.get("search") or p.get("part") or "").strip()
        if search:
            out.append({"part": str(p.get("part") or search).strip()[:60], "search": search[:120], "cap": to_number(p.get("max_price_inr"))})
    if not MIN_PARTS <= len(out) <= MAX_PARTS:
        raise ValueError(f'parts must list {MIN_PARTS} to {MAX_PARTS} items, e.g. [{{"part": "Screen", "search": "gaming monitor", "max_price_inr": 25000}}]')
    return out


def _share_budget(parts: List[Dict[str, Any]], budget: Optional[float]) -> None:
    """Caps never add up to more than the budget, so neither does the set. Parts without a cap split what is left."""
    if not budget:
        return
    open_parts = [p for p in parts if not p["cap"]]
    used = sum(p["cap"] or 0.0 for p in parts)
    if open_parts:
        spare = budget - used if used < budget else budget * len(open_parts) / len(parts)
        for p in open_parts:
            p["cap"] = spare / len(open_parts)
    total = sum(p["cap"] for p in parts)
    if total > budget:
        for p in parts:
            p["cap"] *= budget / total


async def plan_set(parts: List[Dict[str, Any]], budget: Optional[float], *, search: Search, check: Check) -> Dict[str, Any]:
    _share_budget(parts, budget)
    gate = asyncio.Semaphore(PARALLEL_SEARCHES)

    async def look(part: Dict[str, Any], cap: Optional[float]) -> Dict[str, Any]:
        async with gate:
            found = await search(part["search"], cap)
        kind = wanted_kind(part["search"])
        fits = [i for i in found["items"] if i["in_stock"] and (cap is None or i["price_inr"] <= cap)
                and (kind is None or product_kind(i) == kind)]
        return {**found, "items": fits}

    results = await asyncio.gather(*(look(p, p["cap"]) for p in parts))
    taken: set = set()
    picks: Dict[int, Dict[str, Any]] = {}
    options: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []

    def fill(i: int, items: List[Dict[str, Any]]) -> bool:
        fresh = [x for x in items if x["id"] not in taken][:OPTIONS_PER_PART]
        if not fresh:
            return False
        taken.update(x["id"] for x in fresh)
        picks[i] = {**fresh[0], "part": parts[i]["part"]}
        options.extend({"part": parts[i]["part"], **{k: x.get(k) for k in _OPTION_FIELDS}} for x in fresh[1:])
        return True

    unfilled = [i for i, r in enumerate(results) if not fill(i, r["items"])]
    for i in unfilled:
        left = budget - sum(p["price_inr"] for p in picks.values()) if budget else None
        # A share that was too small may still fit in what the other parts left over.
        if left and left > (parts[i]["cap"] or 0.0) and not results[i].get("unknown_words"):
            results[i] = await look(parts[i], left)
            if fill(i, results[i]["items"]):
                continue
        gap = {"part": parts[i]["part"], "searched": parts[i]["search"]}
        gap["reason"] = "The store doesn't sell this." if results[i].get("unknown_words") else "Nothing suitable within the budget left for it."
        if results[i].get("cheapest_match_inr"):
            gap["cheapest_match_inr"] = results[i]["cheapest_match_inr"]
        missing.append(gap)

    chosen = [picks[i] for i in sorted(picks)]
    total = round(sum(p["price_inr"] for p in chosen), 2)
    compat = check(chosen)
    return {
        "suggested_set": [{"part": p["part"], "id": p["id"], "title": p["title"], "price_inr": p["price_inr"]} for p in chosen],
        "total_inr": total,
        "budget_left_inr": round(budget - total, 2) if budget else None,
        "compatibility_warnings": list(compat.get("warnings") or []),
        "missing_parts": missing,
        "items": chosen + options,
    }
