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
        db.execute(text("DELETE FROM webhook_events WHERE gateway_order_id = :oid"), {"oid": test_order_id})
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

    # 4. Redelivery of the same event is a no-op recorded once in the event ledger
    res_replay = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_valid,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": sig_valid}
    )
    assert res_replay.status_code == 200
    assert res_replay.json()["status"] == "duplicate"

    # 5. A different event for the same payment (order.paid after payment.captured) changes nothing
    order_paid = dict(valid_payload, event="order.paid")
    raw_paid = json.dumps(order_paid).encode("utf-8")
    res_paid = client.post(
        "/api/v1/webhooks/razorpay",
        content=raw_paid,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": hmac.new(secret, raw_paid, hashlib.sha256).hexdigest()}
    )
    assert res_paid.status_code == 200
    assert res_paid.json()["status"] == "already_settled"

    # Cleanup
    with SessionLocal() as db:
        db.execute(text("DELETE FROM audit_trail WHERE order_id = :oid"), {"oid": test_order_id})
        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": test_order_id})
        db.execute(text("DELETE FROM webhook_events WHERE gateway_order_id = :oid"), {"oid": test_order_id})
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


# ── event ledger, failures, refunds, out-of-order delivery ─────────────────

LOCAL_ID = "ORD-20261222-WHTEST"
GATEWAY_ID = "order_gw_whtest_01"
USER_ID = "usr_test_wh_lifecycle"
AMOUNT_INR = 1499.0


def _secret():
    raw = getattr(settings, "razorpay_webhook_secret", None) or getattr(settings, "razorpay_key_secret", None) or "test_webhook_secret_key"
    return raw.encode("utf-8")


def _post(event, payment=None, refund=None, event_id=None):
    payload = {}
    if payment is not None:
        payload["payment"] = {"entity": payment}
    if refund is not None:
        payload["refund"] = {"entity": refund}
    raw = json.dumps({"event": event, "payload": payload}).encode("utf-8")
    headers = {"Content-Type": "application/json", "X-Razorpay-Signature": hmac.new(_secret(), raw, hashlib.sha256).hexdigest()}
    if event_id:
        headers["X-Razorpay-Event-Id"] = event_id
    return client.post("/api/v1/webhooks/razorpay", content=raw, headers=headers)


def _payment(pid, status_="captured", **extra):
    # Shape of a real Razorpay payment entity: gateway order id, plus the notes create-order attached.
    return {"id": pid, "order_id": GATEWAY_ID, "amount": int(AMOUNT_INR * 100), "status": status_,
            "notes": {"order_id": LOCAL_ID, "product_id": "prod_ele_1000", "user_id": USER_ID}, **extra}


@pytest.fixture
def local_order():
    def _reset(db):
        db.execute(text("DELETE FROM audit_trail WHERE order_id = :oid"), {"oid": LOCAL_ID})
        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": LOCAL_ID})
        db.execute(text("DELETE FROM webhook_events WHERE gateway_order_id = :g OR order_id = :oid"), {"g": GATEWAY_ID, "oid": LOCAL_ID})
        db.commit()

    def _create(status_="PENDING", payment_id=None):
        with SessionLocal() as db:
            _reset(db)
            db.add(OrderRecord(order_id=LOCAL_ID, user_id=USER_ID, product_id="prod_ele_1000", amount_inr=AMOUNT_INR,
                               total_amount_inr=AMOUNT_INR, status=status_, delivery_status="PROCESSING",
                               razorpay_order_id=GATEWAY_ID, razorpay_payment_id=payment_id))
            db.commit()

    yield _create
    with SessionLocal() as db:
        _reset(db)


def _order_row():
    with SessionLocal() as db:
        return db.execute(text("SELECT status, razorpay_payment_id, resolution_status FROM orders WHERE order_id = :oid"), {"oid": LOCAL_ID}).fetchone()


def _actions():
    with SessionLocal() as db:
        return [r[0] for r in db.execute(text("SELECT action_executed FROM audit_trail WHERE order_id = :oid"), {"oid": LOCAL_ID})]


def test_capture_matches_the_local_order_through_the_gateway_order_id(local_order):
    local_order()
    res = _post("payment.captured", _payment("pay_wh_match_01"), event_id="evt_wh_match_01")
    assert res.status_code == 200, res.text
    assert res.json()["outcome"] == "SETTLED" and res.json()["order_id"] == LOCAL_ID
    assert _order_row()[:2] == ("SETTLED", "pay_wh_match_01")


def test_redelivered_event_id_is_applied_once(local_order):
    local_order()
    first = _post("payment.captured", _payment("pay_wh_dup_01"), event_id="evt_wh_dup_01")
    again = _post("payment.captured", _payment("pay_wh_dup_01"), event_id="evt_wh_dup_01")
    assert first.json()["outcome"] == "SETTLED"
    assert again.json()["status"] == "duplicate"
    assert _actions().count("WEBHOOK_SETTLEMENT") == 1


def test_failed_payment_marks_the_order_and_releases_the_inventory_hold(local_order, monkeypatch):
    from services.inventory_lock import inventory_lock_manager
    released = []

    async def record_release(product_id, lock_id=None, holder_id=None):
        released.append((product_id, holder_id))
        return True

    monkeypatch.setattr(inventory_lock_manager, "release_lock_async", record_release)
    local_order()
    res = _post("payment.failed", _payment("pay_wh_fail_01", "failed", error_reason="payment_timed_out"), event_id="evt_wh_fail_01")
    assert res.status_code == 200, res.text
    assert res.json()["outcome"] == "PAYMENT_FAILED" and res.json()["hold_released"] is True
    assert _order_row()[0] == "PAYMENT_FAILED"
    assert released == [("prod_ele_1000", USER_ID)]


def test_late_failure_never_unsettles_a_paid_order(local_order):
    local_order()
    _post("payment.captured", _payment("pay_wh_ooo_ok"), event_id="evt_wh_ooo_cap")
    stale = _post("payment.failed", _payment("pay_wh_ooo_bad", "failed"), event_id="evt_wh_ooo_fail")
    assert stale.json()["outcome"] == "IGNORED_STALE"
    assert _order_row()[:2] == ("SETTLED", "pay_wh_ooo_ok")


def test_capture_after_a_failed_attempt_settles_the_order(local_order):
    local_order()
    _post("payment.failed", _payment("pay_wh_retry_1", "failed"), event_id="evt_wh_retry_fail")
    ok = _post("payment.captured", _payment("pay_wh_retry_2"), event_id="evt_wh_retry_cap")
    assert ok.json()["outcome"] == "SETTLED"
    assert _order_row()[:2] == ("SETTLED", "pay_wh_retry_2")


def test_second_capture_on_a_settled_order_is_flagged_for_refund(local_order):
    local_order(status_="SETTLED", payment_id="pay_wh_first")
    res = _post("payment.captured", _payment("pay_wh_second"), event_id="evt_wh_double")
    assert res.json()["outcome"] == "DOUBLE_CAPTURE"
    assert _order_row()[1] == "pay_wh_first"
    assert "WEBHOOK_DOUBLE_CAPTURE" in _actions()


def test_refund_events_reconcile_against_the_captured_payment(local_order):
    local_order(status_="SETTLED", payment_id="pay_wh_refund")
    ok = _post("refund.processed", refund={"id": "rfnd_wh_ok", "payment_id": "pay_wh_refund", "amount": 50000, "status": "processed"}, event_id="evt_wh_rf_ok")
    assert ok.json()["outcome"] == "REFUND_CONFIRMED"
    bad = _post("refund.failed", refund={"id": "rfnd_wh_bad", "payment_id": "pay_wh_refund", "amount": 50000, "status": "failed"}, event_id="evt_wh_rf_bad")
    assert bad.json()["outcome"] == "REFUND_FAILED"
    assert _order_row()[2] == "REFUND_FAILED"
    assert {"WEBHOOK_REFUND_CONFIRMED", "WEBHOOK_REFUND_FAILED"} <= set(_actions())


def test_capture_without_a_local_order_is_queued_for_reconciliation(local_order):
    local_order()
    with SessionLocal() as db:
        db.execute(text("DELETE FROM orders WHERE order_id = :oid"), {"oid": LOCAL_ID})
        db.commit()
    res = _post("payment.captured", _payment("pay_wh_orphan"), event_id="evt_wh_orphan")
    assert res.status_code == 200
    assert res.json()["outcome"] == "UNMATCHED"
    with SessionLocal() as db:
        row = db.execute(text("SELECT outcome, gateway_payment_id FROM webhook_events WHERE event_id = 'evt_wh_orphan'")).fetchone()
    assert tuple(row) == ("UNMATCHED", "pay_wh_orphan")
