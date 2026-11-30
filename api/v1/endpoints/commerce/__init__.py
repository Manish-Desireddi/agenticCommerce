"""Commerce API package. Routes are split by domain; this module composes them into one router."""
from fastapi import APIRouter

from . import chat, payments, tax, cart, audit, admin, catalog, negotiation, mandates, analytics
from .facet_retrieval import (
    aget_catalog_in_stock_count_cached,
    execute_facet_hybrid_retrieval,
    get_catalog_in_stock_count_cached,
    strip_command_meta_words,
)


router = APIRouter()
for _module in (chat, payments, tax, cart, audit, admin, catalog, negotiation, mandates, analytics):
    router.include_router(_module.router)


__all__ = [
    "router",
    "aget_catalog_in_stock_count_cached",
    "execute_facet_hybrid_retrieval",
    "get_catalog_in_stock_count_cached",
    "strip_command_meta_words",
]
