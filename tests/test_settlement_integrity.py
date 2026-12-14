"""verify-payment must not believe the client: policy signature binds the approved order, a gateway signature
proves payment, store credit draws down by the signed amount, and an order settles once. Only the Razorpay
network capture is replaced (external boundary)."""
import hashlib
import hmac
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.rate_limiter import check_rate_limit
from api.v1.endpoints.commerce.payments import _policy_signature
from core.security import create_access_token
from database.models import AsyncSessionLocal, OrderRecord, UserSettingRecord
from main import app
from services.payment_provider import payment_provider

PRODUCT_ID = "prod_dai_1122"


async def _no_rate_limit():
    pass


app.dependency_overrides[check_rate_limit] = _no_rate_limit
client = TestClient(app)


def _caller():
    uid = f"usr_settle_{uuid.uuid4().hex[:8]}"
    token = create_access_token({"sub": uid, "role": "shopper", "tier": "gold"})
    return uid, {"Authorization": f"Bearer {token}"}


def _gateway_sig(rzp_order: str, pay_id: str) -> str:
    return hmac.new(payment_provider.key_secret.encode(), f"{rzp_order}|{pay_id}".encode(), hashlib.sha256).hexdigest()


def _body(uid, net, credit=0.0, rzp_order="order_RzpX1", pay_id="pay_RzpX1", order_id=None, **over):
    order_id = order_id or f"ORD-T-{uuid.uuid4().hex[:6].upper()}"
    body = {
        "audit_id": f"aud_{uuid.uuid4().hex[:8]}", "order_id": order_id, "payment_id": pay_id,
        "amount_inr": net, "credit_applied_inr": credit, "product_id": PRODUCT_ID, "quantity": 1,
        "razorpay_order_id": rzp_order if net > 0 else None,
        "gating_signature": _policy_signature(order_id, net, credit, rzp_order if net > 0 else None, PRODUCT_ID, 1, uid),
        "signature": _gateway_sig(rzp_order, pay_id) if net > 0 else None,
    }
    body.update(over)
    return body


def _post(headers, body):
    with patch("services.payment_provider.payment_provider.capture_payment_async",
               AsyncMock(return_value={"id": body["payment_id"], "status": "captured"})):
        return client.post("/api/v1/commerce/verify-payment", json=body, headers=headers)


def test_policy_signature_alone_is_not_proof_of_payment():
    uid, h = _caller()
    res = _post(h, _body(uid, 250.0, signature=None))
    assert res.status_code == 400


def test_gateway_signature_for_a_different_gateway_order_is_rejected():
    uid, h = _caller()
    body = _body(uid, 250.0)
    body["signature"] = _gateway_sig("order_SomeOtherOrder", body["payment_id"])
    assert _post(h, body).status_code == 400


def test_tampered_amount_breaks_the_policy_signature():
    uid, h = _caller()
    body = _body(uid, 250.0)
    body["amount_inr"] = 1.0
    assert _post(h, body).status_code == 400


def test_another_users_policy_signature_is_rejected():
    uid, h = _caller()
    other_uid, _ = _caller()
    body = _body(other_uid, 250.0)
    assert _post(h, body).status_code == 400


@pytest.mark.asyncio
async def test_paid_order_settles_once_and_replay_is_rejected():
    uid, h = _caller()
    body = _body(uid, 250.0)
    first = _post(h, body)
    assert first.status_code == 200, first.text
    async with AsyncSessionLocal() as db:
        order = (await db.execute(select(OrderRecord).filter_by(order_id=body["order_id"]))).scalars().first()
    assert order is not None and order.user_id == uid
    assert _post(h, body).status_code == 409


@pytest.mark.asyncio
async def test_credit_covered_order_draws_the_balance_down_by_the_signed_credit():
    uid, h = _caller()
    async with AsyncSessionLocal() as db:
        db.add(UserSettingRecord(user_id=uid, store_credit_balance_inr=500.0))
        await db.commit()
    body = _body(uid, 0.0, credit=200.0, pay_id=f"credit_{uuid.uuid4().hex[:8]}", apply_store_credit=True)
    res = _post(h, body)
    assert res.status_code == 200, res.text
    async with AsyncSessionLocal() as db:
        rec = (await db.execute(select(UserSettingRecord).filter_by(user_id=uid))).scalars().first()
    assert rec.store_credit_balance_inr == 300.0


@pytest.mark.asyncio
async def test_credit_larger_than_balance_cannot_settle():
    uid, h = _caller()
    async with AsyncSessionLocal() as db:
        db.add(UserSettingRecord(user_id=uid, store_credit_balance_inr=50.0))
        await db.commit()
    body = _body(uid, 0.0, credit=200.0, pay_id=f"credit_{uuid.uuid4().hex[:8]}", apply_store_credit=True)
    assert _post(h, body).status_code >= 400
    async with AsyncSessionLocal() as db:
        rec = (await db.execute(select(UserSettingRecord).filter_by(user_id=uid))).scalars().first()
    assert rec.store_credit_balance_inr == 50.0


def test_cart_with_unknown_product_is_rejected_not_priced_by_the_client():
    uid, h = _caller()
    res = client.post("/api/v1/commerce/create-order", headers=h, json={
        "items": [{"product_id": "prod_does_not_exist_zz", "quantity": 1, "price_inr": 1.0}],
    })
    assert res.status_code == 404


def test_negotiated_deal_is_stored_only_under_the_shoppers_own_key():
    import inspect
    from api.v1.endpoints.commerce import negotiation
    src = inspect.getsource(negotiation.negotiate_price)
    assert 'f"nego:{req.product_id}"' not in src and "nego:test_session" not in src and 'f"nego:{session_id}"' not in src


# ── step-up, config scope, guest identity, claims, leases ──────────────────

class _TokenStore:
    """In-memory stand-in for the Redis step-up token store (external boundary)."""
    def __init__(self, data=None):
        self.data = data or {}

    def get(self, key):
        return self.data.get(key)


def _step_up_ok(token, user, store):
    from services.transaction_gating import transaction_gating
    with patch("services.transaction_gating.get_sync_redis_client", return_value=store):
        res = transaction_gating.evaluate_checkout_intent(
            amount_inr=150000.0, product_id=PRODUCT_ID, user_intent="big purchase", user_id=user,
            step_up_verified=True, hitl_confirmed=True, step_up_pin="123456", step_up_token=token,
        )
    return res["approved"]


def test_client_flags_pin_and_token_lookalikes_do_not_clear_step_up():
    assert not _step_up_ok("step_tok_forged", "u1", _TokenStore())
    assert not _step_up_ok(None, "u1", _TokenStore())


def test_server_issued_step_up_token_is_bound_to_its_user():
    import json
    store = _TokenStore({"stepup:token:step_tok_real": json.dumps({"user_id": "u1"})})
    assert _step_up_ok("step_tok_real", "u1", store)
    assert not _step_up_ok("step_tok_real", "u2", store)


def test_shopper_cannot_change_shared_runtime_config_but_can_set_own_limits():
    uid, h = _caller()
    denied = client.patch("/api/v1/config", json={"temperature": 1.9, "active_model_id": "x/y"}, headers=h)
    assert denied.status_code == 403
    ok = client.patch("/api/v1/config", json={"transaction_single_limit_inr": 5000.0}, headers=h)
    assert ok.status_code == 200
    from core.config import settings
    assert settings.transaction_single_limit_inr != 5000.0


def test_guest_id_is_reused_only_with_its_server_issued_key():
    first = client.post("/api/v1/auth/guest", json={}).json()
    gid, key = first["user_id"], first["guest_key"]
    assert client.post("/api/v1/auth/guest", json={"guest_id": gid, "guest_key": key}).json()["user_id"] == gid
    assert client.post("/api/v1/auth/guest", json={"guest_id": gid}).json()["user_id"] != gid
    assert client.post("/api/v1/auth/guest", json={"guest_id": gid, "guest_key": "0" * 64}).json()["user_id"] != gid


def test_claim_on_unknown_order_is_404_outside_test_env():
    from core.config import settings
    uid, h = _caller()
    with patch.object(settings, "environment", "development"):
        res = client.post("/api/v1/commerce/resolution/evaluate-claim", headers=h, json={
            "order_id": f"ord_never_existed_{uuid.uuid4().hex[:6]}", "product_id": PRODUCT_ID,
            "claim_reason": "arrived broken", "days_since_delivery": 1,
        })
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_lease_prices_only_its_negotiated_quantity_user_and_product():
    import json, time
    from api.v1.endpoints.commerce.payments import _lease_unit_price

    class _Redis:
        def __init__(self, lease): self.lease = lease
        async def get(self, key): return json.dumps(self.lease)

    lease = {"lease_id": "lease_a", "user_id": "u1", "product_id": "p1", "accepted": True,
             "quantity": 3, "agreed_price_inr": 80.0, "expires_at": time.time() + 60}
    r = _Redis(lease)
    assert await _lease_unit_price(r, "lease_a", "u1", "p1", 3) == 80.0
    assert await _lease_unit_price(r, "lease_a", "u1", "p1", 1) is None
    assert await _lease_unit_price(r, "lease_a", "u2", "p1", 3) is None
    assert await _lease_unit_price(r, "lease_a", "u1", "p2", 3) is None
    assert await _lease_unit_price(_Redis({**lease, "accepted": False}), "lease_a", "u1", "p1", 3) is None
    assert await _lease_unit_price(_Redis({**lease, "expires_at": time.time() - 1}), "lease_a", "u1", "p1", 3) is None


# ── order lifecycle, stock, installments ───────────────────────────────────

def test_paid_order_walks_the_delivery_clock_and_is_never_instantly_delivered():
    import datetime
    from types import SimpleNamespace
    from core.config import settings
    from services.order_lifecycle import advance_order, expected_status

    t0 = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
    span = settings.demo_delivery_minutes * 60
    at = lambda f: t0 + datetime.timedelta(seconds=span * f)
    assert expected_status(t0, t0) == "PROCESSING"
    assert expected_status(t0, at(0.3)) == "SHIPPED"
    assert expected_status(t0, at(0.7)) == "OUT_FOR_DELIVERY"
    assert expected_status(t0, at(1.0)) == "DELIVERED"

    order = SimpleNamespace(delivery_status="PROCESSING", order_date=t0, delivered_at=None)
    assert advance_order(order, at(1.2)) and order.delivery_status == "DELIVERED"
    assert order.delivered_at == at(1.0)


def test_lifecycle_never_overwrites_refunds_or_resolutions():
    import datetime
    from types import SimpleNamespace
    from services.order_lifecycle import advance_order
    t0 = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
    for status in ("REFUNDED", "ROLLED_BACK", "RESOLVED_REFUND", "DELIVERED"):
        order = SimpleNamespace(delivery_status=status, order_date=t0, delivered_at=None)
        assert advance_order(order) is False and order.delivery_status == status


@pytest.mark.asyncio
async def test_settlement_decrements_stock_and_oversell_is_refused_before_capture():
    from database.models import ProductRecord
    sku = f"prod_stock_{uuid.uuid4().hex[:6]}"
    async with AsyncSessionLocal() as db:
        db.add(ProductRecord(id=sku, sku=sku, title="Stock test", category="Tech Accessories", price_inr=100.0, stock_quantity=1, in_stock=True))
        await db.commit()
    uid, h = _caller()

    def body(order_id):
        net, pay = 100.0, f"pay_{uuid.uuid4().hex[:8]}"
        b = _body(uid, net, order_id=order_id, pay_id=pay, rzp_order=f"order_{uuid.uuid4().hex[:8]}", product_id=sku)
        b["gating_signature"] = _policy_signature(order_id, net, 0.0, b["razorpay_order_id"], sku, 1, uid)
        return b

    first_id, second_id = f"ORD-S-{uuid.uuid4().hex[:6]}", f"ORD-S-{uuid.uuid4().hex[:6]}"
    assert _post(h, body(first_id)).status_code == 200
    async with AsyncSessionLocal() as db:
        rec = (await db.execute(select(ProductRecord).filter_by(id=sku))).scalars().first()
    assert rec.stock_quantity == 0 and rec.in_stock is False
    second = _post(h, body(second_id))
    assert second.status_code >= 400
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(OrderRecord).filter_by(order_id=second_id))).scalars().first() is None


def test_tranches_are_labelled_as_payments_not_fulfilment_stages():
    from api.v1.endpoints.checkout import compute_tranches
    names = [t.milestone_name for t in compute_tranches(95000.0)]
    assert names == ["Payment 1 of 3", "Payment 2 of 3", "Payment 3 of 3"]


def test_mandate_list_is_scoped_to_the_caller():
    uid, h = _caller()
    res = client.get("/api/v1/commerce/mandates", headers=h)
    assert res.status_code == 200 and res.json() == {"mandates": []}


def test_every_frontend_endpoint_has_a_backend_route_and_method():
    """Guards the 404/405 console errors: the profile page called a GET that only existed as POST."""
    spec = client.get("/openapi.json").json()["paths"]
    have = {(p.replace("/api/v1", ""), m.upper()) for p, ops in spec.items() for m in ops}
    needed = [("/commerce/mandates", "GET"), ("/auth/profile", "GET"), ("/stream/ticket", "POST"), ("/commerce/swarm-stats", "GET")]
    assert [n for n in needed if n not in have] == []


# ── secrets at rest and shared-setting access ──────────────────────────────

def test_secret_box_round_trips_and_never_stores_plaintext():
    from core.secret_box import decrypt_secret, encrypt_secret
    sealed = encrypt_secret("sk-or-v1-abcdef123456")
    assert sealed.startswith("enc:v1:") and "abcdef123456" not in sealed
    assert decrypt_secret(sealed) == "sk-or-v1-abcdef123456"
    assert encrypt_secret("sk-or-v1-abcdef123456") != sealed  # fresh nonce each time


def test_secret_box_reads_legacy_plaintext_and_rejects_tampering():
    from core.secret_box import decrypt_secret, encrypt_secret
    assert decrypt_secret("sk-legacy-plain") == "sk-legacy-plain"
    sealed = encrypt_secret("secret-value")
    tampered = sealed[:-4] + ("AAAA" if not sealed.endswith("AAAA") else "BBBB")
    assert decrypt_secret(tampered) is None
    assert decrypt_secret(None) is None


def test_config_never_describes_the_operator_key_to_shoppers():
    uid, h = _caller()
    body = client.get("/api/v1/config", headers=h).json()
    assert body.get("masked_key") in (None, "")
    anon = client.get("/api/v1/config").json()
    assert anon.get("masked_key") in (None, "")


def test_shopper_cannot_switch_the_shared_model():
    uid, h = _caller()
    res = client.patch("/api/v1/models/active", json={"model_id": "openrouter/free"}, headers=h)
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_saved_user_key_is_stored_encrypted_and_used_server_side():
    from api.v1.endpoints.resolution import aget_user_openrouter_api_key, _USER_KEY_CACHE
    from core.secret_box import encrypt_secret
    from core.security import AuthenticatedIdentity
    uid = f"usr_key_{uuid.uuid4().hex[:8]}"
    async with AsyncSessionLocal() as db:
        db.add(UserSettingRecord(user_id=uid, openrouter_api_key=encrypt_secret("sk-or-v1-mine")))
        await db.commit()
    _USER_KEY_CACHE.pop(uid, None)
    ident = AuthenticatedIdentity(sub=uid, user_id=uid, email=f"{uid}@test.internal", role="shopper")
    # A key in a request header is ignored; only the stored, decrypted key is used.
    assert await aget_user_openrouter_api_key(ident, "sk-or-v1-from-header") == "sk-or-v1-mine"
    async with AsyncSessionLocal() as db:
        raw = (await db.execute(select(UserSettingRecord.openrouter_api_key).filter_by(user_id=uid))).scalar()
    assert raw.startswith("enc:v1:")
