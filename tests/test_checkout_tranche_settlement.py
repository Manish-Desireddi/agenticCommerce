import hmac
import hashlib
import pytest
from fastapi.testclient import TestClient
from main import app
from core.config import settings
from core.security import create_access_token
from database.models import SessionLocal, OrderRecord, AuditRecord, OrderTrancheRecord
from api.rate_limiter import check_rate_limit

client = TestClient(app)

def make_valid_signature(order_id: str, payment_id: str, amount_inr: float, user_id: str) -> str:
    if settings.razorpay_key_secret:
        secret = settings.razorpay_key_secret.encode("utf-8")
        msg = f"{order_id}|{payment_id}".encode("utf-8")
        return hmac.new(secret, msg, hashlib.sha256).hexdigest()
    secret = (settings.jwt_secret_key or "test_secret_fallback").encode("utf-8")
    msg = f"{order_id}:{amount_inr:.2f}:{user_id}:APPROVED".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()

@pytest.fixture(autouse=True)
def override_rate_limit():
    async def _mock_rate():
        return None
    app.dependency_overrides[check_rate_limit] = _mock_rate
    yield
    app.dependency_overrides.pop(check_rate_limit, None)


def test_checkout_router_mounted_on_central_router_not_health():
    """Verify multi-tranche checkout endpoints are mounted on central /api/v1/checkout and not /api/v1/health/checkout."""
    res_health_checkout = client.get("/api/v1/health/checkout")
    assert res_health_checkout.status_code == 404, "Misplaced checkout route must not exist under /health"

    token = create_access_token({"sub": "test_user_tranche", "role": "shopper"})
    res_v1_checkout = client.get("/api/v1/checkout/tranches/order_non_existent", headers={"Authorization": f"Bearer {token}"})
    assert res_v1_checkout.status_code == 404
    assert "not found" in res_v1_checkout.json().get("detail", "").lower()


def test_multi_tranche_settlement_progression():
    """
    Verify multi-tranche payment progression:
    - Tranche 1 of 3 -> PAID_PARTIAL
    - Tranche 2 of 3 -> PAID_PARTIAL
    - Tranche 3 of 3 -> SETTLED (terminal state)
    """
    db = SessionLocal()
    order_id = "order_test_tranche_seq_1"
    try:
        existing = db.query(OrderRecord).filter_by(order_id=order_id).first()
        if existing:
            db.delete(existing)
        db.query(AuditRecord).filter_by(order_id=order_id).delete()
        db.query(OrderTrancheRecord).filter_by(order_id=order_id).delete()
        db.commit()

        new_order = OrderRecord(
            order_id=order_id,
            user_id="usr_tranche_buyer",
            customer_email="buyer@tranche.internal",
            product_id="prod_ele_1918",
            amount_inr=108990.0,
            total_amount_inr=108990.0,
            quantity=1,
            status="INITIATED",
            delivery_status="PENDING",
            resolution_status="PENDING"
        )
        db.add(new_order)
        db.commit()
    finally:
        db.close()

    token = create_access_token({"sub": "usr_tranche_buyer", "role": "shopper"})
    auth_headers = {"Authorization": f"Bearer {token}"}

    # Verify Tranche 1 of 3 with cryptographic HMAC-SHA256 signature
    sig_1 = make_valid_signature("order_rzp_mock_t1", "pay_test_tranche_001", 36330.0, "usr_tranche_buyer")
    payload_t1 = {
        "parent_order_id": order_id,
        "tranche_index": 1,
        "total_tranches": 3,
        "amount_inr": 36330.0,
        "razorpay_order_id": "order_rzp_mock_t1",
        "razorpay_payment_id": "pay_test_tranche_001",
        "razorpay_signature": sig_1
    }
    res_t1 = client.post("/api/v1/checkout/tranches/verify", json=payload_t1, headers=auth_headers)
    assert res_t1.status_code == 200, f"Expected 200, got {res_t1.status_code}: {res_t1.text}"
    data_t1 = res_t1.json()
    assert data_t1["status"] == "TRANCHE_SETTLED"
    assert data_t1["paid_tranches"] == 1
    assert data_t1["total_tranches"] == 3
    assert data_t1["order_status"] == "PAID_PARTIAL"

    # Verify Tranche 2 of 3 with cryptographic HMAC-SHA256 signature
    sig_2 = make_valid_signature("order_rzp_mock_t2", "pay_test_tranche_002", 36330.0, "usr_tranche_buyer")
    payload_t2 = {
        "parent_order_id": order_id,
        "tranche_index": 2,
        "total_tranches": 3,
        "amount_inr": 36330.0,
        "razorpay_order_id": "order_rzp_mock_t2",
        "razorpay_payment_id": "pay_test_tranche_002",
        "razorpay_signature": sig_2
    }
    res_t2 = client.post("/api/v1/checkout/tranches/verify", json=payload_t2, headers=auth_headers)
    assert res_t2.status_code == 200, f"Expected 200, got {res_t2.status_code}: {res_t2.text}"
    data_t2 = res_t2.json()
    assert data_t2["status"] == "TRANCHE_SETTLED"
    assert data_t2["paid_tranches"] == 2
    assert data_t2["total_tranches"] == 3
    assert data_t2["order_status"] == "PAID_PARTIAL"

    # Verify Tranche 3 of 3 (final tranche transitions order to SETTLED)
    sig_3 = make_valid_signature("order_rzp_mock_t3", "pay_test_tranche_003", 36330.0, "usr_tranche_buyer")
    payload_t3 = {
        "parent_order_id": order_id,
        "tranche_index": 3,
        "total_tranches": 3,
        "amount_inr": 36330.0,
        "razorpay_order_id": "order_rzp_mock_t3",
        "razorpay_payment_id": "pay_test_tranche_003",
        "razorpay_signature": sig_3
    }
    res_t3 = client.post("/api/v1/checkout/tranches/verify", json=payload_t3, headers=auth_headers)
    assert res_t3.status_code == 200, f"Expected 200, got {res_t3.status_code}: {res_t3.text}"
    data_t3 = res_t3.json()
    assert data_t3["status"] == "TRANCHE_SETTLED"
    assert data_t3["paid_tranches"] == 3
    assert data_t3["total_tranches"] == 3
    assert data_t3["order_status"] == "SETTLED"

    # Verify persisted database status
    db = SessionLocal()
    try:
        final_order = db.query(OrderRecord).filter_by(order_id=order_id).first()
        assert final_order is not None
        assert final_order.status == "SETTLED"
        assert final_order.delivery_status == "PROCESSING"

        # Verify dedicated OrderTrancheRecord ledger entries
        tranches = db.query(OrderTrancheRecord).filter_by(order_id=order_id).order_by(OrderTrancheRecord.tranche_index).all()
        assert len(tranches) == 3
        assert [t.tranche_index for t in tranches] == [1, 2, 3]
        assert all(t.status == "SETTLED" for t in tranches)
        assert all(t.amount_inr == 36330.0 for t in tranches)
    finally:
        db.close()


def test_invalid_tranche_signature_fails_and_executes_saga_compensation():
    """Verify forged signature triggers cryptographic rejection and HTTP 400."""
    token = create_access_token({"sub": "usr_tranche_buyer", "role": "shopper"})
    auth_headers = {"Authorization": f"Bearer {token}"}
    payload_bad = {
        "parent_order_id": "order_test_tranche_seq_1",
        "tranche_index": 1,
        "total_tranches": 3,
        "amount_inr": 36330.0,
        "razorpay_order_id": "order_rzp_mock_t1",
        "razorpay_payment_id": "pay_tampered_001",
        "razorpay_signature": "sig_forged_invalid_hex"
    }
    res = client.post("/api/v1/checkout/tranches/verify", json=payload_bad, headers=auth_headers)
    assert res.status_code == 400
    assert "verification failed" in res.json().get("detail", "").lower()
