import pytest
from services.retention_service import retention_service
from retrieval.policy_store import policy_vector_store

@pytest.mark.asyncio
async def test_apparel_claim_category_filtering():
    # Setup mock catalog item and order
    order_id = "test_ord_1"
    product_id = "test_prod_apparel"
    
    # Mocking order hydration since test doesn't have DB context
    # We will test search_policies directly to ensure metadata filtering works
    
    # Apparel query
    matches = policy_vector_store.search_policies(
        claim_query="The shirt has a tear",
        top_k=3,
        product_category="Apparel"
    )
    
    # Verify no electronics policies matched
    for match in matches:
        cat = match.get("category", "").lower()
        assert "electronic" not in cat, f"Found electronics policy for Apparel: {match}"

@pytest.mark.asyncio
async def test_electronics_claim_category_filtering():
    # Electronics query
    matches = policy_vector_store.search_policies(
        claim_query="The motherboard short circuited",
        top_k=3,
        product_category="Electronics & GPUs"
    )
    
    # Verify no apparel policies matched
    for match in matches:
        cat = match.get("category", "").lower()
        assert "apparel" not in cat, f"Found apparel policy for Electronics: {match}"
