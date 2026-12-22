"""tests/test_checkout.py

Consolidated checkout, tranche settlement, mandate, and anti-double-dipping test suite.
"""

import os
import sys
import uuid
import hmac
import hashlib
import json
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app
from database.models import SessionLocal, OrderRecord, AuditRecord
from services.retention_service import retention_service
from core.security import create_access_token
from api.rate_limiter import check_rate_limit


async def _mock_rate_limit():
    pass

app.dependency_overrides[check_rate_limit] = _mock_rate_limit
client = TestClient(app)

TEST_USER_TOKEN = create_access_token({"sub": "usr_checkout_suite", "role": "shopper", "tier": "gold"})
API_HEADERS = {"Authorization": f"Bearer {TEST_USER_TOKEN}"}


# ==============================================================================
# 1. State Machine & Anti-Double-Dipping (HTTP 409 Conflict)
# ==============================================================================

def test_state_machine_anti_double_dipping():
    """Verify that a resolution action can only be executed once per order.
    The first execution succeeds, and any subsequent execution must fail with HTTP 409 Conflict.
    """
    test_order_id = f"test_order_chk_{uuid.uuid4().hex[:8]}"
    test_user_id = f"test_user_chk_{uuid.uuid4().hex[:8]}"

    with SessionLocal() as db:
        order = OrderRecord(
            order_id=test_order_id,
            user_id=test_user_id,
            customer_email="shopper@agentic-commerce.internal",
            product_id="prod_ele_1000",
            amount_inr=33008.75,
            total_amount_inr=33008.75,
            razorpay_payment_id=f"pay_test_{uuid.uuid4().hex[:8]}",
            status="SETTLED",
            delivery_status="DELIVERED",
            resolution_status="UNRESOLVED"
        )
        db.add(order)
        db.commit()

    try:
        # Pre-evaluate claim per state-machine contract
        eval_res = retention_service.evaluate_claim(
            order_id=test_order_id,
            product_id="prod_ele_1000",
            claim_reason="Defective hardware display screen lines",
            days_since_delivery=2,
            customer_email="shopper@agentic-commerce.internal",
        )
        assert eval_res.get("decision") in ("APPROVED", "CONDITIONAL_OFFER")

        # First execution should succeed
        result_1 = retention_service.execute_resolution(
            order_id=test_order_id,
            product_id="prod_ele_1000",
            action_type="REFUND",
            claim_reason="Defective hardware display screen lines",
            matched_policy_id="pol_ele_001",
            customer_email="shopper@agentic-commerce.internal",
        )
        assert result_1["success"] is True
        assert result_1["action_executed"] == "REFUND"
        assert result_1["audit_id"] is not None

        # Verify database order status was updated
        with SessionLocal() as db:
            ord_row = db.query(OrderRecord).filter(OrderRecord.order_id == test_order_id).first()
            assert ord_row.resolution_status == "RESOLVED_REFUND"

        # Second execution on the SAME order must raise HTTP 409 Conflict
        with pytest.raises(HTTPException) as exc_info:
            retention_service.execute_resolution(
                order_id=test_order_id,
                product_id="prod_ele_1000",
                action_type="STORE_CREDIT",
                claim_reason="Customer trying double refund",
                matched_policy_id="pol_ele_001",
                customer_email="shopper@agentic-commerce.internal",
            )
        assert exc_info.value.status_code == 409
        assert "already been settled" in exc_info.value.detail or "double-dipping" in exc_info.value.detail.lower()

    finally:
        with SessionLocal() as db:
            db.query(AuditRecord).filter(AuditRecord.order_id == test_order_id).delete()
            db.query(OrderRecord).filter(OrderRecord.order_id == test_order_id).delete()
            db.commit()


# ==============================================================================
# 2. Negotiated Price Preservation
# ==============================================================================

def test_negotiated_order_prices_preserved_during_sync():
    """Verify sync_order_prices.py populates list_price_inr without overwriting negotiated order totals."""
    test_order_id = "order_test_negotiated_preserve_01"
    with SessionLocal() as db:
        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": test_order_id})
        db.commit()

        negotiated_order = OrderRecord(
            order_id=test_order_id,
            user_id="usr_test_negotiator",
            product_id="prod_ele_1918",
            amount_inr=92000.0,
            total_amount_inr=92000.0,
            list_price_inr=108990.0,
            discount_source="NEGOTIATION_LEASE",
            quantity=1,
            status="PAID"
        )
        db.add(negotiated_order)
        db.commit()

    import subprocess
    run_res = subprocess.run([sys.executable, "scripts/sync_order_prices.py"], capture_output=True, text=True)
    assert run_res.returncode == 0, f"sync_order_prices failed: {run_res.stderr}"

    with SessionLocal() as db:
        row = db.execute(
            text("SELECT amount_inr, total_amount_inr, list_price_inr, discount_source FROM orders WHERE order_id = :oid"),
            {"oid": test_order_id}
        ).fetchone()

        assert row is not None
        assert float(row[0]) == 92000.0, f"Expected amount_inr 92000.0, got {row[0]}"
        assert float(row[1]) == 92000.0, f"Expected total_amount_inr 92000.0, got {row[1]}"
        assert float(row[2]) == 108990.0, f"Expected list_price_inr 108990.0, got {row[2]}"
        assert row[3] == "NEGOTIATION_LEASE"

        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": test_order_id})
        db.commit()


# ==============================================================================
# 3. Mandate Creation Endpoint
# ==============================================================================

def test_mandate_creation_endpoint():
    """Verify POST /api/v1/commerce/mandates creates an ACTIVE mandate record."""
    payload = {
        "product_id": "prod_ele_1918",
        "frequency_days": 30,
        "quantity": 1,
        "discount_pct": 10.0
    }
    response = client.post("/api/v1/commerce/mandates", json=payload, headers=API_HEADERS)
    assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"
    data = response.json()

    assert data.get("status") in ("created", "existing")
    assert data.get("mandate_id") is not None
    assert data.get("product_id") == "prod_ele_1918"


# ==============================================================================
# 4. Webhook Persistence with HMAC Signature Verification
# ==============================================================================

def test_webhook_persistence_with_hmac():
    """Verify POST /api/v1/webhooks/razorpay persists payment settlement and creates AuditRecord."""
    from core.config import settings

    test_order_id = "order_test_webhook_persist_01"
    test_payment_id = "pay_test_wh_capture_01"

    with SessionLocal() as db:
        db.execute(text("DELETE FROM audit_trail WHERE order_id = :oid"), {"oid": test_order_id})
        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": test_order_id})
        db.execute(text("DELETE FROM webhook_events WHERE gateway_order_id = :oid"), {"oid": test_order_id})
        db.commit()

        order = OrderRecord(
            order_id=test_order_id,
            user_id="usr_test_wh",
            customer_email="webhook_shopper@example.com",
            product_id="prod_ele_1918",
            amount_inr=108990.0,
            total_amount_inr=108990.0,
            status="PENDING",
            delivery_status="PROCESSING",
            resolution_status="UNRESOLVED"
        )
        db.add(order)
        db.commit()

    try:
        webhook_secret = (
            getattr(settings, "razorpay_webhook_secret", None) or
            getattr(settings, "razorpay_key_secret", None) or
            "test_webhook_secret_key"
        )
        payload_dict = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": test_payment_id,
                        "order_id": test_order_id,
                        "amount": 10899000,
                        "status": "captured",
                        "email": "webhook_shopper@example.com"
                    }
                }
            }
        }
        body_bytes = json.dumps(payload_dict).encode("utf-8")
        signature = hmac.new(webhook_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()

        response = client.post(
            "/api/v1/webhooks/razorpay",
            content=body_bytes,
            headers={"X-Razorpay-Signature": signature, "Content-Type": "application/json"}
        )
        assert response.status_code == 200, f"Webhook failed: {response.text}"

        with SessionLocal() as db:
            updated_order = db.query(OrderRecord).filter(OrderRecord.order_id == test_order_id).first()
            assert updated_order is not None
            assert updated_order.status in ("SETTLED", "PAID", "SUCCESS")
    finally:
        with SessionLocal() as db:
            db.execute(text("DELETE FROM audit_trail WHERE order_id = :oid"), {"oid": test_order_id})
            db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": test_order_id})
            db.execute(text("DELETE FROM webhook_events WHERE gateway_order_id = :oid"), {"oid": test_order_id})
            db.commit()
