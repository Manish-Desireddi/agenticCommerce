import pytest
import uuid
import json
import httpx
from fastapi.testclient import TestClient
from main import app
from core.security import create_access_token
from database.models import SessionLocal, OrderRecord, AuditRecord
from retrieval.chroma_store import chroma_catalog_store
from services.tax_engine import tax_engine

client = TestClient(app)


# ==============================================================================
# Dynamic Integration & Contract Suite
# ==============================================================================
class TestDynamicFullStackContracts:
    @classmethod
    def setup_class(cls):
        # Mint authentic test tokens
        cls.shopper_token = create_access_token({
            "sub": f"usr_test_{uuid.uuid4().hex[:8]}",
            "email": "dynamic_shopper@test.internal",
            "role": "shopper",
            "tier": "standard"
        })
        cls.auth_headers = {"Authorization": f"Bearer {cls.shopper_token}"}

    def test_catalog_contract_and_schema_shape(self):
        # 1. Query catalog dynamically
        res = client.get("/api/v1/commerce/catalog?category=all&limit=10")
        assert res.status_code == 200
        data = res.json()
        assert "items" in data
        assert isinstance(data["items"], list)
        assert len(data["items"]) > 0

        # Validate contract for every item in catalog
        required_keys = {"id", "sku", "title", "price_inr", "category", "in_stock"}
        for item in data["items"]:
            assert required_keys.issubset(set(item.keys())), f"Missing keys in item: {item}"
            assert isinstance(item["price_inr"], (int, float))
            assert item["price_inr"] >= 0
            assert isinstance(item["in_stock"], bool)

    def test_dynamic_product_detail_contract(self):
        # Retrieve catalog first to get an active product dynamically
        cat_res = client.get("/api/v1/commerce/catalog?category=all&limit=5")
        assert cat_res.status_code == 200
        items = cat_res.json().get("items", [])
        assert len(items) > 0
        sample_prod = items[0]
        prod_id = sample_prod["id"]

        # Call product detail (singular /product/{product_id})
        detail_res = client.get(f"/api/v1/commerce/product/{prod_id}")
        assert detail_res.status_code == 200
        res_json = detail_res.json()
        assert res_json["status"] == "success"
        assert "agent_confidence" in res_json
        p = res_json["product"]
        assert p["id"] == prod_id
        assert p["title"] == sample_prod["title"]
        assert p["price_inr"] == sample_prod["price_inr"]
        assert "hsn_code" in p
        assert "gst_rate" in p

    def test_dynamic_tax_breakdown_contract(self):
        # Retrieve a product dynamically
        cat_res = client.get("/api/v1/commerce/catalog?category=all&limit=5")
        item = cat_res.json()["items"][0]
        base_price = float(item["price_inr"])
        category = item["category"]

        breakdown = tax_engine.calculate_invoice_breakdown(
            base_amount_inr=base_price,
            category=category,
            buyer_state="KA",
            seller_state="KA"
        )
        assert breakdown["gross_payable_inr"] == base_price
        assert breakdown["base_price_inr"] <= base_price
        assert round(breakdown["base_price_inr"] + breakdown["total_tax_inr"], 2) == breakdown["gross_payable_inr"]
        assert breakdown["seller_gstin"] == "29AAACG0548P1Z8"
        assert breakdown["cgst_inr"] + breakdown["sgst_inr"] == pytest.approx(breakdown["total_tax_inr"], 0.02)

    def test_dynamic_profile_contract(self):
        res = client.get("/api/v1/auth/profile", headers=self.auth_headers)
        assert res.status_code == 200
        data = res.json()
        assert "user_id" in data
        assert "loyalty_tier" in data
        assert "single_limit_inr" in data
        assert "daily_cap_inr" in data
        assert data["loyalty_tier"] in ("BRONZE", "SILVER", "GOLD", "PLATINUM")

    def test_dynamic_retrieval_query_contract(self):
        # Dynamically sample a query from live products
        cat_res = client.get("/api/v1/commerce/catalog?category=all&limit=5")
        first_title = cat_res.json()["items"][0]["title"]
        search_words = first_title.split()[:2]
        query_str = " ".join(search_words)

        results = chroma_catalog_store.query_inventory(query_str, top_k=5)
        assert isinstance(results, list)
        for r in results:
            assert "similarity_score" in r
            assert r["similarity_score"] >= 0.60, f"Retrieved item score < 0.60: {r['similarity_score']}"
