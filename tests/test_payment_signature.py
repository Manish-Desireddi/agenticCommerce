import hashlib
import hmac

from services.payment_provider import payment_provider


def _gateway_signature(gateway_order_id: str, payment_id: str) -> str:
    return hmac.new(payment_provider.key_secret.encode("utf-8"), f"{gateway_order_id}|{payment_id}".encode("utf-8"), hashlib.sha256).hexdigest()


def test_gateway_signature_is_checked_against_the_gateway_order_id():
    gateway_order_id, payment_id = "order_RzpOrder123", "pay_RzpPayment456"
    signature = _gateway_signature(gateway_order_id, payment_id)

    assert payment_provider.verify_payment_signature(
        order_id="ORD-20261208-ABC123",
        payment_id=payment_id,
        signature=signature,
        gateway_order_id=gateway_order_id,
    )


def test_gateway_signature_is_rejected_when_checked_against_the_app_order_id():
    gateway_order_id, payment_id = "order_RzpOrder123", "pay_RzpPayment456"
    signature = _gateway_signature(gateway_order_id, payment_id)

    assert not payment_provider.verify_payment_signature(
        order_id="ORD-20261208-ABC123",
        payment_id=payment_id,
        signature=signature,
    )


def test_gateway_signature_is_bound_to_the_payment_id():
    gateway_order_id = "order_RzpOrder123"
    signature = _gateway_signature(gateway_order_id, "pay_RzpPayment456")

    assert not payment_provider.verify_payment_signature(
        order_id="ORD-20261208-ABC123",
        payment_id="pay_SomeoneElse",
        signature=signature,
        gateway_order_id=gateway_order_id,
    )
