import pytest
import math
import json
import time
from datetime import timedelta
from services.tax_engine import tax_engine, GSTTaxEngine, GST_SLABS, HSN_CODES
from core.llm_provider import parse_llm_json
from core.security import create_access_token, AuthenticatedIdentity, JWT_SECRET_KEY, JWT_ALGORITHM
import jwt
from retrieval.policy_store import policy_vector_store
from retrieval.user_memory import user_memory_store, UserMemoryStore
from services.fraud_detector import fraud_scorer
from services.inventory_lock import inventory_lock_manager
from services.cart_service import cart_service, CartItem, CartState


# ==============================================================================
# 1. Tax Engine & Statutory Invariants Unit Tests
# ==============================================================================
class TestGSTTaxEngineUnits:
    @pytest.mark.parametrize("category,expected_rate,expected_hsn", [
        ("Quick Commerce - Dairy", 0.05, "0401"),
        ("Dairy", 0.05, "0401"),
        ("Fashion Apparel", 0.12, "6109"),
        ("Apparel", 0.12, "6109"),
        ("Tech Accessories", 0.18, "8471"),
        ("Electronics", 0.18, "8471"),
        ("Uncategorized_Mystery_Category", 0.18, "8471"),
    ])
    def test_tax_slab_and_hsn_lookup(self, category, expected_rate, expected_hsn):
        breakdown = tax_engine.calculate_invoice_breakdown(
            base_amount_inr=1000.0,
            category=category,
            is_inter_state=False
        )
        assert breakdown["hsn_code"] == expected_hsn
        assert breakdown["gst_rate_percent"] == int(expected_rate * 100)
        assert breakdown["seller_gstin"] == "29AAACG0548P1Z8"

    def test_intra_state_vs_inter_state_split(self):
        # Intra-state: CGST + SGST
        intra = tax_engine.calculate_invoice_breakdown(
            base_amount_inr=2000.0,
            category="Tech Accessories",
            buyer_state="KA",
            seller_state="KA"
        )
        assert intra["is_inter_state"] is False
        assert intra["cgst_inr"] == intra["sgst_inr"]
        assert intra["cgst_inr"] + intra["sgst_inr"] == pytest.approx(intra["total_tax_inr"], 0.01)
        assert intra["igst_inr"] == 0.0

        # Inter-state: IGST only
        inter = tax_engine.calculate_invoice_breakdown(
            base_amount_inr=2000.0,
            category="Tech Accessories",
            buyer_state="MH",
            seller_state="KA"
        )
        assert inter["is_inter_state"] is True
        assert inter["cgst_inr"] == 0.0
        assert inter["sgst_inr"] == 0.0
        assert inter["igst_inr"] == pytest.approx(inter["total_tax_inr"], 0.01)

    @pytest.mark.parametrize("base_amount", [0.0, 1.0, 85.0, 1000.0, 150000.0])
    def test_gateway_mdr_fee_calculation(self, base_amount):
        breakdown = tax_engine.calculate_invoice_breakdown(
            base_amount_inr=base_amount,
            category="Tech Accessories"
        )
        gross = breakdown["gross_payable_inr"]
        fee = breakdown["agentic_commerce_fee_inr"]
        fee_gst = breakdown["agentic_commerce_gst_inr"]
        net = breakdown["net_merchant_settlement_inr"]

        expected_fee = round(gross * 0.02, 2)
        assert fee == pytest.approx(expected_fee, 0.02)
        assert fee_gst == pytest.approx(round(fee * 0.18, 2), 0.02)
        assert net == pytest.approx(round(gross - (fee + fee_gst), 2), 0.02)

    def test_mandate_tax_inclusive_discount_no_double_taxation(self):
        # 1. Product retail ₹1,000 (GST included, 18%) with 10% mandate discount
        retail_1k = 1000.0
        discounted_1k = round(retail_1k * 0.90, 2)  # ₹900.00
        bd_1k = tax_engine.calculate_invoice_breakdown(
            total_amount_inr=discounted_1k,
            tax_inclusive=True,
            category="Electronics"
        )
        assert bd_1k["gross_payable_inr"] == 900.00
        assert bd_1k["base_price_inr"] == 762.71
        assert bd_1k["total_tax_inr"] == 137.29
        assert bd_1k["gross_payable_inr"] != 1062.00

        # 2. Product retail ₹10,000 (GST included, 18%) with 10% mandate discount
        retail_10k = 10000.0
        discounted_10k = round(retail_10k * 0.90, 2)  # ₹9,000.00
        bd_10k = tax_engine.calculate_invoice_breakdown(
            total_amount_inr=discounted_10k,
            tax_inclusive=True,
            category="Electronics"
        )
        assert bd_10k["gross_payable_inr"] == 9000.00
        assert bd_10k["base_price_inr"] == 7627.12
        assert bd_10k["total_tax_inr"] == 1372.88
        assert bd_10k["gross_payable_inr"] != 10620.00


# ==============================================================================
# 1B. Quantity-Aware Inventory Lock & Fraud Scorer Unit Tests
# ==============================================================================
class TestInventoryAndFraudUnits:
    def test_multi_buyer_quantity_aware_reservation(self):
        sku = "test_sku_gate2_concurrent"
        # User 1 holds 1 unit
        r1 = inventory_lock_manager.acquire_lock(sku, quantity=1, holder_id="buyer_01", available_stock=15)
        assert r1["acquired"] is True
        assert r1["available_remaining"] == 14

        # User 2 holds 1 unit concurrently
        r2 = inventory_lock_manager.acquire_lock(sku, quantity=1, holder_id="buyer_02", available_stock=15)
        assert r2["acquired"] is True
        assert r2["available_remaining"] == 13

        # User 3 tries to reserve 14 units (only 13 remaining)
        r3_fail = inventory_lock_manager.acquire_lock(sku, quantity=14, holder_id="buyer_03", available_stock=15)
        assert r3_fail["acquired"] is False

        # User 3 reserves remaining 13 units
        r3_ok = inventory_lock_manager.acquire_lock(sku, quantity=13, holder_id="buyer_03", available_stock=15)
        assert r3_ok["acquired"] is True
        assert r3_ok["available_remaining"] == 0

        # Release user 1
        assert inventory_lock_manager.release_lock(sku, holder_id="buyer_01") is True
        # Now buyer 4 can reserve 1 unit
        r4 = inventory_lock_manager.acquire_lock(sku, quantity=1, holder_id="buyer_04", available_stock=15)
        assert r4["acquired"] is True

        # Cleanup
        inventory_lock_manager.release_lock(sku, holder_id="buyer_02")
        inventory_lock_manager.release_lock(sku, holder_id="buyer_03")
        inventory_lock_manager.release_lock(sku, holder_id="buyer_04")

    def test_fraud_scorer_calibrated_monitor_purchase_no_phone(self):
        # High-ticket monitor purchase without phone across 3 checkout gating attempts
        for _ in range(3):
            res = fraud_scorer.evaluate_risk(
                customer_email="shopper_monitor@example.com",
                customer_phone="",
                amount_inr=144900.0,
                user_intent="Checkout Studio Display 27-inch",
                record_attempt=False
            )
            assert res["risk_score"] <= 0.15
            assert res["recommendation"] == "APPROVE"
            assert res["is_fraud_flagged"] is False

    def test_user_memory_no_gold_fallback_and_no_mock_client(self):
        # 1. Verify UserMemoryStore has no mock client or mock system
        mem = UserMemoryStore()
        assert not hasattr(mem, "client") or mem.client is None or not hasattr(mem.client, "_system")

        # 2. Querying an unknown / unindexed user returns standard baseline
        profile = mem.query_profile("unindexed_shopper_404@corp.com", "Need fast gpu")
        assert profile["tier"] == "standard"
        assert profile["ltv_score"] == 0.0
        assert profile["user_id"] != "buyer@example.com"
        assert profile["tier"] != "gold"

    def test_cart_bundle_discount_penny_item_protection(self):
        # 1. Two ₹85 milk cartons + One ₹144,900 studio monitor
        cart = CartState(session_id="test_penny_sess")
        cart.items = [
            CartItem(product_id="prod_dai_01", title="Fresh Milk 1L", price_inr=85.0, quantity=2, category="Dairy"),
            CartItem(product_id="prod_mon_01", title="Studio Display 27-inch", price_inr=144900.0, quantity=1, category="Electronics")
        ]
        cart_service._recalculate(cart)
        # Total units is 3, but discount MUST NOT slash 10% of monitor (₹14,507)
        assert cart.discount_inr < 100.0
        assert cart.discount_inr != 14507.0
        assert cart.final_payable_inr > 144900.0

        # 2. Multi-unit purchase: 3 units of a single SKU receives bundle savings capped at ₹1,500
        cart_bulk = CartState(session_id="test_bulk_sess")
        cart_bulk.items = [
            CartItem(product_id="prod_app_01", title="Cotton Oxford Shirt", price_inr=1500.0, quantity=3, category="Apparel")
        ]
        cart_service._recalculate(cart_bulk)
        assert cart_bulk.discount_inr == 450.0  # 10% of 4,500
        assert cart_bulk.final_payable_inr == 4050.0


# ==============================================================================
# 2. Resilient LLM JSON Parser Unit Tests
# ==============================================================================
class TestLLMJSONParserUnits:
    def test_parse_valid_clean_json(self):
        payload = '{"decision": "APPROVED", "refund_amount": 150.0}'
        res = parse_llm_json(payload)
        assert res == {"decision": "APPROVED", "refund_amount": 150.0}

    def test_parse_markdown_fenced_json(self):
        fenced_1 = "```json\n{\"action\": \"REFUND\", \"score\": 0.95}\n```"
        assert parse_llm_json(fenced_1) == {"action": "REFUND", "score": 0.95}

        fenced_2 = "```\n{\"status\": \"OK\"}\n```"
        assert parse_llm_json(fenced_2) == {"status": "OK"}

    def test_parse_conversational_wrapped_json(self):
        raw = "Based on our return policies, here is the decision:\n\n```json\n{\"eligible\": true, \"bonus_pct\": 10}\n```\nPlease let me know if you need changes."
        res = parse_llm_json(raw)
        assert res.get("eligible") is True
        assert res.get("bonus_pct") == 10

    def test_parse_deepseek_reasoning_block(self):
        raw = "<think>The customer has presented a valid warranty claim under 7 days.</think>{\"decision\": \"REPLACEMENT_APPROVED\"}"
        res = parse_llm_json(raw)
        assert res == {"decision": "REPLACEMENT_APPROVED"}

    @pytest.mark.parametrize("invalid_input", [
        "",
        "   ",
        None,
        "Here is text without any JSON whatsoever.",
        "{\"broken_json\": true,",
    ])
    def test_parse_malformed_inputs_fallback_to_empty_dict(self, invalid_input):
        res = parse_llm_json(invalid_input)
        assert isinstance(res, dict)
        assert len(res) == 0

    def test_parse_json_array_wraps_in_items_key(self):
        # Testing specific parser resilience: lists are wrapped into {"items": [...]}
        res = parse_llm_json("[1, 2, 3]")
        assert isinstance(res, dict)
        assert res == {"items": [1, 2, 3]}


# ==============================================================================
# 3. Security, Token Generation & Identity Unit Tests
# ==============================================================================
class TestSecurityAndIdentityUnits:
    def test_token_creation_and_claims(self):
        claims = {
            "sub": "cust_test_uuid_123",
            "email": "cust@agentic.internal",
            "role": "shopper",
            "tier": "gold"
        }
        token = create_access_token(claims)
        assert isinstance(token, str)
        assert len(token.split(".")) == 3

        # Decode directly with secret
        decoded = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        assert decoded["sub"] == "cust_test_uuid_123"
        assert decoded["email"] == "cust@agentic.internal"
        assert decoded["role"] == "shopper"
        assert decoded["tier"] == "gold"
        assert "exp" in decoded
        assert "iat" in decoded
        assert decoded["exp"] > decoded["iat"]

    def test_expired_token_rejection(self):
        claims = {"sub": "cust_expired"}
        # Create expired token (-10 minutes)
        token = create_access_token(claims, expires_delta=timedelta(minutes=-10))
        with pytest.raises(jwt.ExpiredSignatureError):
            jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])

    def test_tampered_token_signature_rejection(self):
        claims = {"sub": "cust_valid"}
        token = create_access_token(claims)
        parts = token.split(".")
        # Tamper payload
        tampered_token = f"{parts[0]}.eyJhZG1pbiI6IHRydWV9.{parts[2]}"
        with pytest.raises(jwt.InvalidSignatureError):
            jwt.decode(tampered_token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])

    def test_authenticated_identity_model_post_init(self):
        ident = AuthenticatedIdentity(
            sub="user_abc_789",
            email="shopper@test.com"
        )
        assert ident.user_id == "user_abc_789"
        assert ident.tier == "standard"
        assert ident.role == "shopper"
        ctx = ident.to_context()
        assert ctx["authenticated"] is True
        assert ctx["user_id"] == "user_abc_789"


# ==============================================================================
# 4. Mathematical Cross-Encoder Sigmoid Properties
# ==============================================================================
class TestSigmoidCalibrationUnits:
    @staticmethod
    def sigmoid(z: float) -> float:
        return 1.0 / (1.0 + math.exp(-z))

    def test_sigmoid_symmetry_at_zero(self):
        assert self.sigmoid(0.0) == 0.5

    @pytest.mark.parametrize("z", [-10.0, -5.0, -1.0, 0.0, 1.0, 5.0, 10.0])
    def test_sigmoid_strictly_bounded_between_zero_and_one(self, z):
        s = self.sigmoid(z)
        assert 0.0 < s < 1.0

    def test_sigmoid_monotonicity(self):
        vals = [-10.0, -3.0, -0.5, 0.0, 0.5, 3.0, 10.0]
        sigmoid_outputs = [self.sigmoid(v) for v in vals]
        for i in range(len(sigmoid_outputs) - 1):
            assert sigmoid_outputs[i] < sigmoid_outputs[i + 1]


# ==============================================================================
# 5. Category Isolation & Upgrade Sanity Units
# ==============================================================================
class TestPolicyAndUpgradeSanityUnits:
    def test_dairy_query_policy_isolation(self):
        # Query policy search for spoiled milk under Dairy category (synchronous)
        policies = policy_vector_store.search_policies(
            claim_query="Milk arrived sour and curdled",
            top_k=5,
            product_category="Dairy"
        )
        assert len(policies) > 0
        for p in policies:
            # Must strictly be dairy/perishable or universal general policy
            cat = p.get("category", "")
            pid = p.get("id", "")
            is_valid = ("dairy" in cat.lower() or "perishable" in cat.lower() or pid in ("pol_dai_011", "pol_crd_007", "pol_dis_008", "pol_mis_010"))
            assert is_valid, f"Policy violation: non-dairy policy returned for dairy query: {p}"

    def test_electronics_query_policy_isolation(self):
        # Query policy search for GPU hardware fault under Electronics (synchronous)
        policies = policy_vector_store.search_policies(
            claim_query="GPU cooling fan bearing failed with rattle noise",
            top_k=5,
            product_category="Electronics"
        )
        assert len(policies) > 0
        for p in policies:
            # Must never return dairy or perishable freshness policies
            assert p.get("id") != "pol_dai_011"
            assert "dairy" not in str(p.get("category", "")).lower()


# ==============================================================================
# 6. Stream Ticket Authentication Invariants
# ==============================================================================
class TestStreamTicketUnits:
    @pytest.mark.asyncio
    async def test_stream_ticket_generation_and_single_use_consumption(self):
        from api.v1.endpoints.stream import issue_stream_ticket, a2a_stream
        from unittest.mock import MagicMock
        from fastapi import HTTPException

        identity = AuthenticatedIdentity(
            sub="usr_ticket_test_42",
            email="ticket_user@example.com",
            role="shopper",
            tier="standard"
        )
        res = await issue_stream_ticket(caller=identity)
        ticket = res["ticket"]
        assert ticket.startswith("tkt_")
        assert res["user_id"] == "usr_ticket_test_42"

        # 1. First invocation consumes ticket successfully
        mock_req = MagicMock()
        stream_res = await a2a_stream(request=mock_req, ticket=ticket)
        assert stream_res.status_code == 200

        # 2. Second invocation with same ticket is rejected (single-use consumed)
        with pytest.raises(HTTPException) as exc_info:
            await a2a_stream(request=mock_req, ticket=ticket)
        assert exc_info.value.status_code == 401


# ==============================================================================
# 7. Meta-Prompt Context Isolation & Security RBAC Invariants
# ==============================================================================
class TestMetaPromptAndSecurityInvariants:
    @pytest.mark.asyncio
    async def test_meta_prompt_engine_zero_context_poisoning(self):
        """Verify that two users with identical roles and user_intent never share context_snippets."""
        from agents.meta_prompting import DynamicMetaPromptEngine

        engine = DynamicMetaPromptEngine()
        role = "negotiator"
        user_intent = "I want to negotiate the price of a high-end gaming monitor"
        constraints = {"max_discount_pct": 15, "min_margin": 0.20}

        user_a_snippets = ["User A secret order ord_AAA", "Credit card ending in 4242"]
        user_b_snippets = ["User B secret order ord_BBB", "Voucher code SECRET_B"]

        prompt_a = await engine.generate_subagent_prompt(
            role=role,
            user_intent=user_intent,
            active_constraints=constraints,
            context_snippets=user_a_snippets
        )

        prompt_b = await engine.generate_subagent_prompt(
            role=role,
            user_intent=user_intent,
            active_constraints=constraints,
            context_snippets=user_b_snippets
        )

        assert "ord_AAA" in prompt_a
        assert "ord_BBB" not in prompt_a
        assert "ord_BBB" in prompt_b
        assert "ord_AAA" not in prompt_b
        assert "4242" not in prompt_b
        assert "SECRET_B" not in prompt_a

    @pytest.mark.asyncio
    async def test_architecture_telemetry_shopper_rbac_rejection(self):
        """Verify that shopper JWTs received from /auth/demo receive 403 Forbidden on /architecture routes."""
        from api.v1.endpoints.architecture import require_admin_or_api_key
        from fastapi import HTTPException

        shopper_identity = AuthenticatedIdentity(
            sub="user_demo_shopper_001",
            email="shopper@agentic-commerce.internal",
            role="shopper",
            tier="gold"
        )
        with pytest.raises(HTTPException) as exc_info:
            await require_admin_or_api_key(caller=shopper_identity)
        assert exc_info.value.status_code == 403

        # Admin identity succeeds
        admin_identity = AuthenticatedIdentity(
            sub="user_demo_merchant_001",
            email="admin@agentic-commerce.internal",
            role="merchant_admin",
            tier="enterprise"
        )
        approved = await require_admin_or_api_key(caller=admin_identity)
        assert approved.role == "merchant_admin"

    @pytest.mark.asyncio
    async def test_stream_a2a_rejects_query_token_and_accepts_ticket(self):
        from httpx import AsyncClient, ASGITransport
        from main import app
        from core.security import create_access_token
        from api.v1.endpoints.stream import a2a_stream, event_generator
        from starlette.requests import Request

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            token = create_access_token({"sub": "user_stream_test", "role": "shopper"})

            # 1. Reject token in query string with HTTP 400
            res_query_token = await ac.get(f"/api/v1/stream/a2a?token={token}")
            assert res_query_token.status_code == 400
            assert "Bearer token in URL query string is forbidden" in res_query_token.json()["detail"]

            # 2. Reject unauthenticated request with HTTP 401
            res_anon = await ac.get("/api/v1/stream/a2a")
            assert res_anon.status_code == 401

            # 3. Reject invalid or expired ticket with HTTP 401
            res_bad_ticket = await ac.get("/api/v1/stream/a2a?ticket=tkt_nonexistent_999")
            assert res_bad_ticket.status_code == 401

            # 4. Issue ticket via POST /api/v1/stream/ticket
            res_ticket = await ac.post(
                "/api/v1/stream/ticket",
                headers={"Authorization": f"Bearer {token}"}
            )
            assert res_ticket.status_code == 200
            ticket_data = res_ticket.json()
            assert "ticket" in ticket_data
            ticket = ticket_data["ticket"]

            # 5. Verify direct endpoint ticket validation and consumption
            scope = {
                "type": "http",
                "method": "GET",
                "path": "/api/v1/stream/a2a",
                "headers": [],
                "query_string": f"ticket={ticket}".encode("utf-8")
            }
            req = Request(scope)
            resp = await a2a_stream(request=req, ticket=ticket, token=None, credentials=None)
            assert resp.status_code == 200
            assert resp.media_type == "text/event-stream"

            # 6. Verify ticket is single-use and consumed
            with pytest.raises(Exception):
                await a2a_stream(request=req, ticket=ticket, token=None, credentials=None)

            # 7. Verify handshake payload from event_generator
            gen = event_generator(req, "user_stream_test")
            handshake = await gen.__anext__()
            assert "swarm.handshake" in handshake
            assert "user_stream_test" in handshake

    def test_idempotency_engine_in_memory_fallback_and_release(self, monkeypatch):
        from services.idempotency import IdempotencyEngine
        from fastapi import HTTPException

        # 1. Verify fail-closed 503 when Redis is unavailable
        monkeypatch.setattr("services.idempotency.get_sync_redis_client", lambda: None)
        engine = IdempotencyEngine()
        assert not hasattr(engine, "_local_locks"), "IdempotencyEngine must not maintain process-local _local_locks"

        key = "test_order_idem_key_123"
        hash_val = "sha256_mock_hash_val"

        with pytest.raises(HTTPException) as exc_info:
            engine.check_and_set(key, hash_val)
        assert exc_info.value.status_code == 503
        assert "Distributed idempotency store unavailable" in exc_info.value.detail

        # 2. Verify atomic Redis operations with active Redis client
        redis_store = {}
        redis_ttls = {}

        class MockSyncRedis:
            def get(self, k):
                return redis_store.get(k)
            def set(self, k, val, nx=False, ex=None):
                if nx and k in redis_store:
                    return False
                redis_store[k] = val
                redis_ttls[k] = ex
                return True
            def delete(self, k):
                redis_store.pop(k, None)

        mock_redis = MockSyncRedis()
        monkeypatch.setattr("services.idempotency.get_sync_redis_client", lambda: mock_redis)

        # 3. First acquire succeeds
        res1 = engine.check_and_set(key, hash_val)
        assert res1["status"] == "acquired"
        assert f"idempotency:{key}" in redis_store
        assert redis_ttls[f"idempotency:{key}"] == engine.in_progress_ttl_seconds == 300

        # 4. Concurrent check returns in_progress
        res2 = engine.check_and_set(key, hash_val)
        assert res2["status"] == "in_progress"

        # 5. Release removes lock immediately from Redis
        engine.release(key)
        assert f"idempotency:{key}" not in redis_store

        # 6. Re-acquire after release succeeds
        res3 = engine.check_and_set(key, hash_val)
        assert res3["status"] == "acquired"

        # 7. Commit response and verify cached retrieval
        engine.commit(key, {"order_id": "ord_999", "status": "APPROVED_AND_READY"})
        # A completed result must survive day-long client and webhook retries.
        assert redis_ttls[f"idempotency:{key}"] == engine.completed_ttl_seconds == 86400
        res4 = engine.check_and_set(key, hash_val)
        assert res4["status"] == "cached"
        assert res4["response"]["order_id"] == "ord_999"

    @pytest.mark.asyncio
    async def test_commerce_agent_accurate_error_classification(self, monkeypatch):
        from agents.commerce_agent import commerce_agent
        from agents.base import AgentTask

        # 1. Out of stock error classification
        def mock_checkout_stock(*args, **kwargs):
            raise Exception("Product prod_gpu_4090 is out of stock in warehouse")

        monkeypatch.setattr("agents.commerce_agent.checkout_tool.execute_bounded_checkout", mock_checkout_stock)

        task_stock = AgentTask(
            task_id="task_stock_fail",
            instruction="Purchase RTX 4090",
            parameters={"action": "checkout", "product_id": "prod_gpu_4090", "email": "shopper@domain.com"}
        )
        res_stock = await commerce_agent.execute(task_stock)
        assert res_stock.status == "error"
        assert "out of stock or reserved" in res_stock.output["checkout"]["explanation"]
        assert res_stock.output["checkout"]["gating_status"] == "OUT_OF_STOCK"

        # 2. Spend mandate cap error classification
        def mock_checkout_mandate(*args, **kwargs):
            raise Exception("Order exceeds user daily spend cap and mandate limit")

        monkeypatch.setattr("agents.commerce_agent.checkout_tool.execute_bounded_checkout", mock_checkout_mandate)

        task_mandate = AgentTask(
            task_id="task_mandate_fail",
            instruction="Purchase server cluster",
            parameters={"action": "checkout", "product_id": "prod_server", "email": "shopper@domain.com"}
        )
        res_mandate = await commerce_agent.execute(task_mandate)
        assert res_mandate.status == "error"
        assert "spend limit" in res_mandate.output["checkout"]["explanation"]
        assert res_mandate.output["checkout"]["gating_status"] == "MANDATE_CAP_EXCEEDED"

        # 3. Temporary service issue classification
        def mock_checkout_temp(*args, **kwargs):
            raise Exception("Connection reset by peer: payment gateway timeout 504")

        monkeypatch.setattr("agents.commerce_agent.checkout_tool.execute_bounded_checkout", mock_checkout_temp)

        task_temp = AgentTask(
            task_id="task_temp_fail",
            instruction="Purchase headphones",
            parameters={"action": "checkout", "product_id": "prod_hp", "email": "shopper@domain.com"}
        )
        res_temp = await commerce_agent.execute(task_temp)
        assert res_temp.status == "error"
        assert "temporary service issue" in res_temp.output["checkout"]["explanation"]
        assert res_temp.output["checkout"]["gating_status"] == "SERVICE_UNAVAILABLE"


# ==============================================================================
# 11. Zero Import-Time Side Effects & Telemetry RBAC Invariants
# ==============================================================================
class TestImportSideEffectsAndTelemetryRBAC:
    def test_multimodal_store_zero_import_side_effects(self, monkeypatch):
        from retrieval.multimodal_store import OCRDocumentStore, MultimodalDocumentStore

        assert MultimodalDocumentStore is OCRDocumentStore
        monkeypatch.setenv("ENVIRONMENT", "production")
        store = OCRDocumentStore()
        assert len(store._documents) == 0

    @pytest.mark.asyncio
    async def test_architecture_telemetry_shopper_rbac(self):
        from core.security import AuthenticatedIdentity
        from api.v1.endpoints.architecture import require_shopper_or_admin, require_admin_or_api_key
        from fastapi import HTTPException

        shopper = AuthenticatedIdentity(sub="shopper_1", user_id="shopper_1", role="shopper", email="shopper@test.com")
        admin = AuthenticatedIdentity(sub="admin_1", user_id="admin_1", role="admin", email="admin@test.com")

        res_shopper = await require_shopper_or_admin(shopper)
        assert res_shopper.role == "shopper"

        res_admin = await require_shopper_or_admin(admin)
        assert res_admin.role == "admin"

        with pytest.raises(HTTPException) as exc:
            await require_admin_or_api_key(shopper)
        assert exc.value.status_code == 403
