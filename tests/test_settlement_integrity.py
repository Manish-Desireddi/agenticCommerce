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
