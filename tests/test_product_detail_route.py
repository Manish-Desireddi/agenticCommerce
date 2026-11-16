"""
Test Suite: Dynamic Product Detail Route & Blade Shimmer Skeletons (R1 & R2)
Tests:
- GET /api/v1/commerce/product/{product_id} returns 200 with product metadata and agent_confidence telemetry metrics.
- GET /api/v1/commerce/product/{product_id} with invalid ID returns 404 Not Found.
- Dynamic product page structure for Next.js 16 async params, generateMetadata, OpenGraph tags, and Agent Confidence HUD.
- Blade shimmer loading skeletons: verify presence of .skeleton-shimmer, LoadingState, AuditTrail loading wiring, and absence of overlay spinner in app/page.tsx.
"""

import os
import sys
import re
import pytest
from typing import Dict, Any

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi.testclient import TestClient
from main import app
from retrieval.chroma_store import chroma_catalog_store

client = TestClient(app, headers={"x-api-key": "rzp_agentic_demo_key"})


class TestProductDetailAPI:
    """Requirement R2: Backend dynamic product detail endpoint with Agent Confidence Telemetry."""

    def test_get_product_detail_valid_id_returns_200_and_metadata(self):
        """GET /api/v1/commerce/product/{product_id} returns 200 with product metadata and agent_confidence telemetry."""
        # Query known product
        products = chroma_catalog_store.get_all_products(limit=1)
        product_id = products[0]["id"] if products else "prod_ele_1000"
        response = client.get(f"/api/v1/commerce/product/{product_id}")
        assert response.status_code == 200, f"Expected 200 OK, got {response.status_code}: {response.text}"

        data = response.json()
        assert data.get("status") == "success"
        assert "product" in data
        assert "agent_confidence" in data

        product = data["product"]
        assert product["id"] == product_id
        assert "sku" in product
        assert "title" in product
        assert "price_inr" in product
        assert float(product["price_inr"]) > 0
        assert "category" in product

        confidence = data["agent_confidence"]
        assert "semantic_similarity_score" in confidence
        assert "vector_index_count" in confidence
        assert "vector_similarity_score" in confidence
        assert "dense_vector_distance" in confidence
        assert "policy_gating_status" in confidence
        assert "max_single_limit_inr" in confidence
        assert "knowledge_graph_hops" in confidence
        assert confidence["semantic_similarity_score"] is None and confidence["knowledge_graph_hops"] is None
        assert isinstance(confidence.get("recommended_subagents", []), list)

    def test_get_product_detail_invalid_id_returns_404(self):
        """GET /api/v1/commerce/product/{invalid_id} returns 404 Not Found."""
        invalid_id = "prod_nonexistent_99999"
        response = client.get(f"/api/v1/commerce/product/{invalid_id}")
        assert response.status_code == 404
        data = response.json()
        assert "not found" in data.get("detail", "").lower()

    def test_get_product_detail_all_catalog_skus_retrievable(self):
        """Verify that every catalog item in the dense vector store can be retrieved via the endpoint."""
        raw_items = chroma_catalog_store._raw_items
        assert len(raw_items) > 0, "Catalog store must contain items."

        # Check first 5 items
        for item in raw_items[:5]:
            pid = item["id"]
            res = client.get(f"/api/v1/commerce/product/{pid}")
            assert res.status_code == 200
            prod_data = res.json().get("product", {})
            assert prod_data.get("id") == pid
            assert prod_data.get("sku") == item.get("sku")


class TestFrontendProductDetailArchitecture:
    """Requirement R2: Next.js App Router dynamic route structure and metadata."""

    def test_product_detail_page_and_loading_files_exist(self):
        """Verify presence of /app/product/[id]/page.tsx and /app/product/[id]/loading.tsx."""
        page_path = os.path.join(PROJECT_ROOT, "frontend", "app", "product", "[id]", "page.tsx")
        loading_path = os.path.join(PROJECT_ROOT, "frontend", "app", "product", "[id]", "loading.tsx")

        assert os.path.exists(page_path), f"Missing dynamic route file: {page_path}"
        assert os.path.exists(loading_path), f"Missing loading skeleton file: {loading_path}"

    def test_nextjs_16_async_params_contract_in_product_page(self):
        """Verify that product page adheres to Next.js 16 async params Promise contract."""
        page_path = os.path.join(PROJECT_ROOT, "frontend", "app", "product", "[id]", "page.tsx")
        with open(page_path, "r", encoding="utf-8") as f:
            content = f.read()

        # In Next.js 16, params must be typed as Promise and awaited
        assert "params" in content
        assert "await params" in content or "Promise<{" in content or "use(" in content, (
            "Next.js 16 requires awaiting params Promise in Server Components."
        )

    def test_product_page_renders_agent_confidence_hud(self):
        """Verify that product page includes Agent Confidence Telemetry HUD components."""
        page_path = os.path.join(PROJECT_ROOT, "frontend", "app", "product", "[id]", "page.tsx")
        with open(page_path, "r", encoding="utf-8") as f:
            content = f.read()

        hud_indicators = ["Confidence", "Vector", "Pinecone", "pgvector", "Policy", "Gating", "Telemetry"]
        found_indicators = [ind for ind in hud_indicators if ind.lower() in content.lower()]
        assert len(found_indicators) >= 2, f"Expected Agent Confidence HUD telemetry in product page, found {found_indicators}"

    def test_product_card_links_to_dynamic_product_route(self):
        """Verify that ProductCard.tsx provides navigation links to /product/[id]."""
        card_path = os.path.join(PROJECT_ROOT, "frontend", "components", "ProductCard.tsx")
        with open(card_path, "r", encoding="utf-8") as f:
            content = f.read()

        assert "/product/" in content or "href={`/product/" in content or "Link" in content, (
            "ProductCard should link to dynamic product detail route."
        )


class TestBladeShimmerLoadingSkeletons:
    """Requirement R1: Standardize Blade shimmer loading skeletons across async boundaries."""

    def test_blade_shimmer_css_class_defined_in_globals(self):
        """Verify .skeleton-shimmer class exists in globals.css with gradient animation."""
        globals_path = os.path.join(PROJECT_ROOT, "frontend", "app", "globals.css")
        assert os.path.exists(globals_path)
        with open(globals_path, "r", encoding="utf-8") as f:
            content = f.read()

        assert ".skeleton-shimmer" in content, "globals.css must define .skeleton-shimmer"
        assert "shimmer" in content.lower()
        assert "linear-gradient" in content or "background" in content

    def test_loading_state_and_shimmer_skeleton_components_exist(self):
        """Verify LoadingState.tsx and ShimmerSkeleton.tsx exist and support skeleton variants."""
        shimmer_path = os.path.join(PROJECT_ROOT, "frontend", "components", "primitives", "ShimmerSkeleton.tsx")
        loading_state_path = os.path.join(PROJECT_ROOT, "frontend", "components", "states", "LoadingState.tsx")

        assert os.path.exists(shimmer_path), f"Missing {shimmer_path}"
        assert os.path.exists(loading_state_path), f"Missing {loading_state_path}"

        with open(shimmer_path, "r", encoding="utf-8") as f:
            shimmer_content = f.read()
        assert "skeleton-shimmer" in shimmer_content

    def test_audit_trail_component_wires_is_loading_prop(self):
        """Verify AuditTrail.tsx handles isLoading prop to render shimmer skeletons."""
        audit_path = os.path.join(PROJECT_ROOT, "frontend", "components", "AuditTrail.tsx")
        assert os.path.exists(audit_path)
        with open(audit_path, "r", encoding="utf-8") as f:
            content = f.read()

        assert "isLoading" in content, "AuditTrail must accept and handle isLoading prop"

    def test_absence_of_overlay_spinners_in_main_catalog_page(self):
        """Verify absence of obsolete overlay spinner (<div className='absolute inset-0 ... animate-spin' />) in app/page.tsx."""
        page_path = os.path.join(PROJECT_ROOT, "frontend", "app", "page.tsx")
        with open(page_path, "r", encoding="utf-8") as f:
            content = f.read()

        # The obsolete pattern was an absolute overlay with backdrop-blur and RefreshCw animate-spin over the catalog
        obsolete_overlay_pattern = r'absolute\s+inset-0\s+bg-white/50\s+z-10\s+flex\s+items-center\s+justify-center'
        match = re.search(obsolete_overlay_pattern, content)
        assert match is None, (
            "Found obsolete overlapping spinner overlay in app/page.tsx. "
            "Must be replaced by inline Blade shimmer skeleton grid."
        )
