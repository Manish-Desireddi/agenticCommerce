"""Kinds of product the store has in stock, read from the live catalog's own words.

The shopping agent sees this list, so it plans with things the store sells, and its answer is checked against it: it
can't call a kind unavailable without having looked. `KINDS` only says which words name a product; a kind counts once an
in-stock product is one ("Dress Shirt" is a shirt, "Laptop SSD" is an SSD).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional

from core.telemetry import log_debug_telemetry

# kind -> the other spellings titles and shoppers use for it
KINDS: Dict[str, tuple] = {
    "monitor": (), "keyboard": (), "mouse": ("mice",), "headphones": ("headphone",), "microphone": (), "webcam": (), "ssd": (),
    "laptop": (), "tablet": (), "phone": (), "camera": (), "speaker": (), "printer": (), "router": (),
    "smartwatch": ("smartwatches", "watch", "watches"), "earbuds": ("earbud",),
    "charger": (), "power bank": (), "cable": (),
    "shirt": (), "jeans": (), "t-shirt": ("tee", "tees"), "jacket": (), "hoodie": (), "dress": ("dresses",), "kurta": (),
    "milk": (), "cheese": (), "yogurt": (), "paneer": (), "butter": (), "ghee": (), "curd": ("dahi",),
    "bread": (), "croissant": (), "cookies": ("cookie",), "cake": (), "bun": (), "muffin": (), "rusk": (),
}


def _pattern(kind: str) -> str:
    return "(?:" + "|".join(re.escape(w) + ("" if w.endswith("s") else "s?") for w in (kind, *KINDS[kind])) + ")"


# "t-shirt" must not also read as "shirt", hence the hyphen in the boundaries.
_KIND_RES = {k: re.compile(rf"(?<![\w-]){_pattern(k)}(?![\w-])", re.IGNORECASE) for k in KINDS}
_AFTER_NAME_RE = re.compile(r" with | for | - |,|\(", re.IGNORECASE)


def kinds_in(text: str, kinds: Iterable[str] = KINDS) -> List[str]:
    return [k for k in kinds if _KIND_RES[k].search(text or "")]


def _last_kind(text: str, at_end: bool = False) -> Optional[str]:
    last = max(((m.end(), k) for k, rx in _KIND_RES.items() for m in rx.finditer(text or "")), default=None)
    if last is None or (at_end and text[last[0]:].strip()):
        return None
    return last[1]


def wanted_kind(search: str) -> Optional[str]:
    """The kind a search phrase asks for: its last word. 'mouse pad' is not a request for a mouse."""
    return _last_kind(search.strip(), at_end=True)


def product_kind(product: Dict[str, Any]) -> Optional[str]:
    """What a product is. The last kind in its name wins ('Studio Monitor Headphones'); some names leave it to the specs."""
    name = short_name(str(product.get("title") or ""))
    specs = product.get("specs")
    return _last_kind(name) or _last_kind(str(specs.get("type") or "") if isinstance(specs, dict) else "")


def short_name(title: str) -> str:
    """The title without its colour, size and feature suffixes; variants of one model share it."""
    return _AFTER_NAME_RE.split(title or "")[0].strip()


async def kinds_in_stock() -> List[str]:
    """Kinds with at least one in-stock product. Empty when the catalog can't be read, which switches the check off."""
    from api.v1.endpoints.commerce.facet_retrieval import stocked_names
    try:
        names = await stocked_names()
    except Exception as exc:
        log_debug_telemetry("product_kinds_unavailable", {"error": type(exc).__name__})
        return []
    return _kinds_of(names)


@lru_cache(maxsize=2)
def _kinds_of(names: frozenset) -> List[str]:
    stocked = {product_kind({"title": n}) for n in names}
    return [k for k in KINDS if k in stocked]
