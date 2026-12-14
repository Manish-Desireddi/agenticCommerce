"""Relevance gate: product words the catalog has never seen must be flagged, catalog words must not."""
import pytest
from sqlalchemy import select

from api.v1.endpoints.commerce.facet_retrieval import (
    _NON_PRODUCT_WORDS,
    _tokenize_words,
    find_unmatched_terms,
)

pytestmark = pytest.mark.asyncio


async def _vocabulary() -> frozenset:
    from database.models import AsyncSessionLocal, ProductRecord

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(ProductRecord.title, ProductRecord.category))).all()
    words: set = set()
    for title, category in rows:
        words.update(_tokenize_words(title))
        words.update(_tokenize_words(category))
    assert words, "test catalog is empty"
    return frozenset(words)


def _refused(subject: str, vocabulary: frozenset) -> bool:
    product_words = [w for w in _tokenize_words(subject) if w not in _NON_PRODUCT_WORDS]
    unmatched = find_unmatched_terms(subject, vocabulary)
    return bool(product_words) and len(unmatched) * 2 >= len(product_words)


@pytest.mark.parametrize("subject", ["best phone good camera", "organic honey", "running shoes"])
async def test_products_the_catalog_does_not_sell_are_refused(subject):
    assert _refused(subject, await _vocabulary())


@pytest.mark.parametrize("subject", ["whole milk", "curved monitor", "ultrawide oled monitors"])
async def test_products_the_catalog_sells_are_not_refused(subject):
    assert not _refused(subject, await _vocabulary())


async def test_typos_and_plurals_still_match():
    vocabulary = await _vocabulary()
    assert find_unmatched_terms("monitors", vocabulary) == []
    assert find_unmatched_terms("moniter", vocabulary) == []
