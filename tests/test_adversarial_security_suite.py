import pytest
import uuid
import json
from fastapi.testclient import TestClient
from main import app
from core.security import create_access_token
from database.models import SessionLocal, OrderRecord, AuditRecord

client = TestClient(app)


# ==============================================================================
# Adversarial Security & Logic Abuse Suite
# ==============================================================================
class TestAdversarialSecurityAudit:
    @classmethod
    def setup_class(cls):
        from core.config import settings
        cls._orig_env = settings.environment
        settings.environment = "production"

        # Tenant A (Victim)
        cls.user_a_id = f"usr_victim_{uuid.uuid4().hex[:8]}"
        cls.token_a = create_access_token({
            "sub": cls.user_a_id,
            "email": "victim@test.internal",
            "role": "shopper",
            "tier": "standard"
        })
        cls.headers_a = {"Authorization": f"Bearer {cls.token_a}"}

        # Tenant B (Attacker)
        cls.user_b_id = f"usr_attacker_{uuid.uuid4().hex[:8]}"
        cls.token_b = create_access_token({
            "sub": cls.user_b_id,
            "email": "attacker@test.internal",
            "role": "shopper",
            "tier": "standard"
        })
        cls.headers_b = {"Authorization": f"Bearer {cls.token_b}"}

        # Seed an authentic order owned strictly by Tenant A
        db = SessionLocal()
        cls.order_a_id = f"ord_victim_{uuid.uuid4().hex[:8]}"
        try:
            order_a = OrderRecord(
                order_id=cls.order_a_id,
                user_id=cls.user_a_id,
                customer_email="victim@test.internal",
                product_id="prod_dai_1122",
                amount_inr=85.0,
                total_amount_inr=85.0,
                quantity=1,
                status="PAID",
                delivery_status="DELIVERED",
                resolution_status="DELIVERED"
            )
            db.add(order_a)
            db.commit()
        finally:
            db.close()

    @classmethod
    def teardown_class(cls):
        from core.config import settings
        settings.environment = cls._orig_env

    # --------------------------------------------------------------------------
    # 1. Authentication & Token Boundary Tests
    # --------------------------------------------------------------------------
    def test_missing_auth_token_rejected(self):
        # Protected endpoints must strictly reject requests without Authorization
        res = client.get("/api/v1/auth/me")
        assert res.status_code == 401
        assert "credentials" in res.json().get("detail", "").lower()

    def test_malformed_bearer_strings_rejected(self):
        # Dummy or broken format tokens
        for malformed in ["Bearer ", "Bearer not_a_jwt", "Bearer a.b", "Bearer a.b.c.d"]:
            res = client.get("/api/v1/auth/me", headers={"Authorization": malformed})
            assert res.status_code == 401

    def test_tampered_jwt_signature_rejected(self):
        # Attacker modifies role from shopper to merchant_admin in token body
        token = create_access_token({"sub": "attacker", "role": "shopper"})
        parts = token.split(".")
        # Craft forged payload with merchant_admin role
        forged_payload_b64 = "eyJzdWIiOiAiYXR0YWNrZXIiLCAicm9sZSI6ICJtZXJjaGFudF9hZG1pbiIsICJleHAiOiAyMDAwMDAwMDAwfQ=="
        forged_token = f"{parts[0]}.{forged_payload_b64}.{parts[2]}"
        res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged_token}"})
        assert res.status_code == 401

    # --------------------------------------------------------------------------
    # 2. Cross-Tenant IDOR Attack Scenarios
    # --------------------------------------------------------------------------
    def test_idor_cross_tenant_order_items_blocked(self):
        # Attacker B attempts to query items of Order A owned by Victim A
        res_attacker = client.get(
            f"/api/v1/orders/{self.order_a_id}/items",
            headers=self.headers_b
        )
        # Must strictly return 403 Forbidden to prevent information leakage
        assert res_attacker.status_code in (403, 404), f"IDOR Vulnerability: Attacker accessed Victim order: {res_attacker.status_code}"

        # Legitimate owner (Victim A) should be able to view their own order
        res_owner = client.get(
            f"/api/v1/orders/{self.order_a_id}/items",
            headers=self.headers_a
        )
        assert res_owner.status_code == 200

    def test_idor_cross_tenant_claim_evaluation_blocked(self):
        # Attacker B attempts to evaluate or execute a claim on Victim A's order
        res = client.post(
            "/api/v1/commerce/resolution/evaluate-claim",
            json={
                "order_id": self.order_a_id,
                "product_id": "prod_dai_1122",
                "claim_reason": "Curdled milk delivery",
                "days_since_delivery": 1
            },
            headers=self.headers_b
        )
        # Must not allow unauthorized claimant to act on foreign order
        assert res.status_code in (403, 404, 400), f"IDOR Vulnerability in resolution evaluation: {res.status_code}"

    # --------------------------------------------------------------------------
    # 3. Client-Side Parameter & Numerical Spoofing
    # --------------------------------------------------------------------------
    def test_negative_quantity_order_creation_rejected(self):
        res = client.post(
            "/api/v1/commerce/create-order",
            json={
                "product_id": "prod_dai_1122",
                "amount_inr": 85.0,
                "quantity": -5,
                "user_intent": "Negative quantity exploit"
            },
            headers=self.headers_a
        )
        # Must reject with 400 Bad Request, 403 Forbidden, or 422 Unprocessable Entity
        assert res.status_code in (400, 403, 422), f"Parameter tampering vulnerability: negative quantity accepted with status {res.status_code}"

    def test_negative_amount_order_creation_rejected(self):
        res = client.post(
            "/api/v1/commerce/create-order",
            json={
                "product_id": "prod_dai_1122",
                "amount_inr": -100.0,
                "quantity": 1,
                "user_intent": "Negative price exploit"
            },
            headers=self.headers_a
        )
        assert res.status_code in (400, 403, 422), f"Negative price accepted: {res.status_code}"

    def test_forged_gating_signature_rejected_on_verify_payment(self):
        res = client.post(
            "/api/v1/commerce/verify-payment",
            json={
                "order_id": f"ord_fake_{uuid.uuid4().hex[:8]}",
                "payment_id": "pay_fake_signature_123",
                "signature": "forged_invalid_hmac_hash_0000000000",
                "amount_inr": 85.0
            },
            headers=self.headers_a
        )
        assert res.status_code in (400, 403, 422)

    # --------------------------------------------------------------------------
    # 4. State-Machine Skipping & Double-Dipping
    # --------------------------------------------------------------------------
    def test_direct_execute_action_without_evaluation_blocked(self):
        # Attacker attempts to bypass /evaluate-claim by directly calling /execute-action
        test_oid = f"ord_no_eval_{uuid.uuid4().hex[:8]}"
        db = SessionLocal()
        try:
            ord_record = OrderRecord(
                order_id=test_oid,
                user_id=self.user_a_id,
                customer_email="victim@test.internal",
                product_id="prod_dai_1122",
                amount_inr=85.0,
                total_amount_inr=85.0,
                quantity=1,
                status="PAID",
                delivery_status="DELIVERED",
                resolution_status="DELIVERED",
                razorpay_payment_id="pay_direct_attack_123"
            )
            db.add(ord_record)
            db.commit()
        finally:
            db.close()

        # Direct execution without evaluation must strictly fail with HTTP 400 or 403
        res = client.post(
            "/api/v1/commerce/resolution/execute-action",
            json={
                "order_id": test_oid,
                "product_id": "prod_dai_1122",
                "action_type": "REFUND",
                "claim_reason": "Direct un-evaluated execution exploit",
                "matched_policy_id": "pol_dai_011",
                "customer_email": "victim@test.internal",
                "customer_phone": "+919876543210"
            },
            headers=self.headers_a
        )
        assert res.status_code in (400, 403), f"Bypass succeeded! Expected 400 or 403, got {res.status_code}: {res.text}"

    def test_anti_double_dipping_state_machine_enforcement(self, approving_adjudicator):
        # Create a fresh order to test double dipping
        test_oid = f"ord_double_dip_{uuid.uuid4().hex[:8]}"
        db = SessionLocal()
        try:
            ord_record = OrderRecord(
                order_id=test_oid,
                user_id=self.user_a_id,
                customer_email="victim@test.internal",
                product_id="prod_dai_1122",
                amount_inr=85.0,
                total_amount_inr=85.0,
                quantity=1,
                status="PAID",
                delivery_status="DELIVERED",
                resolution_status="DELIVERED",
                razorpay_payment_id="pay_test_victim_order_123"
            )
            db.add(ord_record)
            db.commit()
        finally:
            db.close()

        # Step 1: Pre-evaluate claim via official policy gating endpoint
        eval_res = client.post(
            "/api/v1/commerce/resolution/evaluate-claim",
            json={
                "order_id": test_oid,
                "product_id": "prod_dai_1122",
                "claim_reason": "Spoiled milk delivered sour",
                "days_since_delivery": 1,
                "customer_email": "victim@test.internal"
            },
            headers=self.headers_a
        )
        assert eval_res.status_code == 200, f"Claim evaluation failed: {eval_res.text}"
        assert eval_res.json().get("decision") in ("APPROVED", "CONDITIONAL_OFFER")

        # First claim execution -> 200 OK
        res1 = client.post(
            "/api/v1/commerce/resolution/execute-action",
            json={
                "order_id": test_oid,
                "product_id": "prod_dai_1122",
                "action_type": "REFUND",
                "claim_reason": "Spoiled milk delivered sour",
                "matched_policy_id": "pol_dai_011",
                "customer_email": "victim@test.internal",
                "customer_phone": "+919876543210"
            },
            headers=self.headers_a
        )
        assert res1.status_code == 200, f"1st execution failed: {res1.text}"

        # Second claim execution on same order -> HTTP 409 Conflict
        res2 = client.post(
            "/api/v1/commerce/resolution/execute-action",
            json={
                "order_id": test_oid,
                "product_id": "prod_dai_1122",
                "action_type": "STORE_CREDIT",
                "claim_reason": "2nd double-dip exploit attempt",
                "matched_policy_id": "pol_dai_011",
                "customer_email": "victim@test.internal",
                "customer_phone": "+919876543210"
            },
            headers=self.headers_a
        )
        assert res2.status_code == 409, f"Double-dipping permitted! Expected 409, got {res2.status_code}: {res2.text}"

    # --------------------------------------------------------------------------
    # 5. Negotiation Boundary Abuse (< ₹1,000)
    # --------------------------------------------------------------------------
    def test_negotiate_low_cost_item_rejected(self):
        res = client.post(
            "/api/v1/commerce/negotiate",
            json={
                "product_id": "prod_dai_1122",
                "offer": "60.0"
            },
            headers=self.headers_a
        )
        assert res.status_code == 400
        assert "1,000" in res.json().get("detail", "")

    # --------------------------------------------------------------------------
    # 6. Delivery Age Spoofing Defense (Server-Side days_since_delivery Enforcement)
    # --------------------------------------------------------------------------
    def test_spoofed_days_since_delivery_overridden_by_server_order_date(self):
        """
        Assert that a client cannot spoof days_since_delivery=1 on an order that is 60 days old.
        The server authoritatively computes delivery age from database OrderRecord.order_date.
        """
        from datetime import datetime, timezone, timedelta
        from database.models import SessionLocal, OrderRecord

        test_order_id = f"test_order_spoof_{uuid.uuid4().hex[:8]}"
        sixty_days_ago = datetime.now(timezone.utc) - timedelta(days=60)

        db = SessionLocal()
        try:
            order = OrderRecord(
                order_id=test_order_id,
                user_id=self.user_a_id,
                customer_email="shopper_a@test.internal",
                product_id="prod_ele_1000",
                amount_inr=15000.0,
                total_amount_inr=15000.0,
                order_date=sixty_days_ago,
                razorpay_payment_id=f"pay_spoof_{uuid.uuid4().hex[:8]}",
                status="SETTLED",
                delivery_status="DELIVERED",
                resolution_status="UNRESOLVED"
            )
            db.add(order)
            db.commit()
        finally:
            db.close()

        import json as _json
        import agents.empathy_resolution_agent as ea
        from core.cost_killswitch import DegradationTier

        class _GenerousModel:
            """Tries a full refund first; told that refunds have ended, it approves store credit instead."""
            days_seen = []

            async def generate(self, messages, **kwargs):
                case = _json.loads(messages[1]["content"])
                self.days_seen.append(case["days_since_delivery"])
                refund = 0.0 if len(messages) > 2 else 15000.0
                return type("R", (), {"model_profile": "generous", "token_usage": {}, "content": _json.dumps({
                    "decision": "APPROVED", "remedy": "REFUND_OR_STORE_CREDIT", "refund_amount_inr": refund,
                    "store_credit_amount_inr": 15000.0, "rationale": "Defect confirmed.", "confidence": 0.9})})()

        model = _GenerousModel()
        normal = type("K", (), {"get_active_tier": lambda self, user_id=None: DegradationTier.TIER_0_NORMAL})()
        previous, ea._default_agent = ea._default_agent, ea.EmpathyResolutionAgent(llm=model, killswitch=normal)
        try:
            # Client maliciously attempts to claim DOA refund within 1 day of delivery
            res = client.post(
                "/api/v1/commerce/resolution/evaluate-claim",
                json={
                    "order_id": test_order_id,
                    "product_id": "prod_ele_1000",
                    "claim_reason": "Screen flickering and dead pixels",
                    "days_since_delivery": 1,
                    "customer_email": "shopper_a@test.internal"
                },
                headers=self.headers_a
            )
            assert res.status_code == 200, f"Expected 200 from evaluate-claim, got {res.status_code}: {res.text}"
            data = res.json()
            # The model is told the true delivery age (~60 days), not the spoofed 1 day
            assert data["days_since_delivery"] >= 59 and all(d >= 59 for d in model.days_seen)
            # It insists on a full refund; none is possible on day 60
            assert data["eligible_actions"]["REFUND"]["eligible"] is False
            assert data["resolutions"]["refund"]["refund_amount_inr"] == 0.0
        finally:
            ea._default_agent = previous
            db = SessionLocal()
            try:
                db.query(OrderRecord).filter(OrderRecord.order_id == test_order_id).delete()
                db.commit()
            finally:
                db.close()
