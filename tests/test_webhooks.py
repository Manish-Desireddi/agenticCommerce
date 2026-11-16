import hmac
import hashlib
import json
import pytest
from fastapi.testclient import TestClient
from main import app
from core.config import settings
from database.models import SessionLocal, OrderRecord, AuditRecord
from sqlalchemy import text

client = TestClient(app)
API_HEADERS = {"X-API-Key": "test_api_key"}

def test_webhook_settlement_and_paise_verification():
    """Verify webhook settlement transitions order to SETTLED and PROCESSING, verifies paise amount, and handles idempotency."""
    test_order_id = "order_test_wh_settled_01"
    test_payment_id = "pay_test_wh_settled_01"
    order_amount_inr = 2500.50
    expected_paise = 250050

    secret_raw = getattr(settings, "razorpay_webhook_secret", None) or getattr(settings, "razorpay_key_secret", None) or "test_webhook_secret_key"
    secret = secret_raw.encode("utf-8")

    # 1. Setup pending order
    with SessionLocal() as db:
        db.execute(text("DELETE FROM audit_trail WHERE order_id = :oid"), {"oid": test_order_id})
        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": test_order_id})
        db.commit()

        pending_order = OrderRecord(
            order_id=test_order_id,
            user_id="usr_test_wh_settled",
            product_id="prod_ele_1000",
            amount_inr=order_amount_inr,
            total_amount_inr=order_amount_inr,
            status="PENDING",
            delivery_status="PENDING"
        )
        db.add(pending_order)
        db.commit()

    # 2. Test Mismatched Paise Amount -> HTTP 400
    mismatch_payload = {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": test_payment_id,
                    "order_id": test_order_id,
                    "amount": 100000,  # 1000 INR instead of 2500.50 INR
                    "status": "captured"
                }
            }
        }
    }
    raw_mismatch = json.dumps(mismatch_payload).encode("utf-8")
    sig_mismatch = hmac.new(secret, raw_mismatch, hashlib.sha256).hexdigest()
    res_mismatch = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_mismatch,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig_mismatch}
    )
    assert res_mismatch.status_code == 400
    assert "Webhook amount mismatch" in res_mismatch.json()["detail"]

    # 3. Test Valid Capture -> Sets SETTLED and PROCESSING (Never DELIVERED)
    valid_payload = {
        "event": "payment.captured",
        "payload": {
            "payment": {
                "entity": {
                    "id": test_payment_id,
                    "order_id": test_order_id,
                    "amount": expected_paise,
                    "status": "captured"
                }
            }
        }
    }
    raw_valid = json.dumps(valid_payload).encode("utf-8")
    sig_valid = hmac.new(secret, raw_valid, hashlib.sha256).hexdigest()
    res_valid = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_valid,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig_valid}
    )
    assert res_valid.status_code == 200
    res_json = res_valid.json()
    assert res_json["db_updated"] is True
    assert res_json["audit_persisted"] is True

    # Check DB state
    with SessionLocal() as db:
        ord_row = db.execute(
            text("SELECT status, delivery_status, razorpay_payment_id FROM orders WHERE order_id = :oid"),
            {"oid": test_order_id}
        ).fetchone()
        assert ord_row is not None
        assert ord_row[0] == "SETTLED"  # Loyalty tier queries count SETTLED
        assert ord_row[1] == "PROCESSING"  # Never teleported to DELIVERED
        assert ord_row[2] == test_payment_id

        audit_row = db.execute(
            text("SELECT action, gate_decision FROM audit_trail WHERE order_id = :oid"),
            {"oid": test_order_id}
        ).fetchone()
        assert audit_row is not None
        assert audit_row[0] == "razorpay_webhook_settlement"
        assert audit_row[1] == "APPROVED"

    # 4. Idempotency Test: replaying the same payload returns already_settled
    res_replay = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_valid,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig_valid}
    )
    assert res_replay.status_code == 200
    assert res_replay.json()["status"] == "already_settled"

    # Cleanup
    with SessionLocal() as db:
        db.execute(text("DELETE FROM audit_trail WHERE order_id = :oid"), {"oid": test_order_id})
        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": test_order_id})
        db.commit()


def test_webhook_signature_validation():
    """Verify missing and invalid HMAC signatures are rejected with 400 Bad Request."""
    payload = {"event": "payment.captured", "payload": {}}
    raw_json = json.dumps(payload).encode("utf-8")

    # Missing signature
    res_missing = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_json,
        headers={"Content-Type": "application/json"}
    )
    assert res_missing.status_code == 400
    assert "Missing" in res_missing.json()["detail"]

    # Invalid signature
    res_invalid = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_json,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": "invalid_sig_digest"}
    )
    assert res_invalid.status_code == 400
    assert "Invalid" in res_invalid.json()["detail"]
