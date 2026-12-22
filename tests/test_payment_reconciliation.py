"""Reconciliation brings the order ledger in line with what the gateway actually captured."""
import os
import sys

import pytest
from sqlalchemy import text

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from database.models import SessionLocal, OrderRecord, ProductRecord, WebhookEventRecord  # noqa: E402
from services.payment_reconciliation import (  # noqa: E402
    CREATE_ORDER, LINK_PAYMENT, REFUND_DOUBLE_CAPTURE, REFUND_NO_STOCK, REVIEW_INCOMPLETE_NOTES,
    REVIEW_POSSIBLE_DOUBLE_CAPTURE, REVIEW_STORE_CREDIT, SETTLE_EXISTING, reconcile_payments,
)

NOW = 1_800_000_000
PRODUCT = "prod_recon_test_01"
USER = "usr_recon_test"
ORDER_IDS = ["ORD-RECON-A", "ORD-RECON-B", "ORD-RECON-C", "ORD-RECON-D"]


class RazorpayLedger:
    """Holds payment entities in Razorpay's shape and applies refunds to them, as the gateway would."""

    def __init__(self, payments, orders=None):
        self.payments = {p["id"]: dict(p) for p in payments}
        self.orders = dict(orders or {})
        self.refunds = []
        self.order_fetches = []

    def fetch_order(self, gateway_order_id):
        self.order_fetches.append(gateway_order_id)
        return {"id": gateway_order_id, "entity": "order", "receipt": self.orders.get(gateway_order_id), "status": "paid"}

    def iter_payments(self, from_ts, to_ts):
        return (dict(p) for p in self.payments.values() if from_ts <= p["created_at"] <= to_ts)

    def fetch_payment(self, payment_id):
        return dict(self.payments[payment_id])

    async def issue_refund_async(self, payment_id, amount_inr, notes=None):
        p = self.payments[payment_id]
        p["amount_refunded"] = int(round(amount_inr * 100))
        p["refund_status"] = "full"
        self.refunds.append((payment_id, amount_inr, notes))
        return {"id": f"rfnd_{payment_id}", "payment_id": payment_id}


def _payment(pid, order_id, amount_inr=999.0, created_at=NOW - 7200, **notes):
    base_notes = {"order_id": order_id, "product_id": PRODUCT, "user_id": USER, "quantity": "1", "credit_inr": "0.00"}
    base_notes.update(notes)
    return {"id": pid, "entity": "payment", "status": "captured", "amount": int(amount_inr * 100), "amount_refunded": 0,
            "currency": "INR", "order_id": f"order_gw_{pid}", "created_at": created_at, "notes": base_notes}


def _cleanup(db):
    for oid in ORDER_IDS:
        db.execute(text("DELETE FROM audit_trail WHERE order_id = :o"), {"o": oid})
        db.execute(text("DELETE FROM orders WHERE order_id = :o"), {"o": oid})
    db.execute(text("DELETE FROM webhook_events WHERE event_id LIKE 'evt_recon_%'"))
    db.execute(text("DELETE FROM products WHERE id = :p"), {"p": PRODUCT})
    db.commit()


@pytest.fixture
def ledger():
    def _setup(stock=5, orders=()):
        with SessionLocal() as db:
            _cleanup(db)
            db.add(ProductRecord(id=PRODUCT, sku=PRODUCT, title="Reconciliation test kettle", category="Home",
                                 price_inr=999.0, stock_quantity=stock, in_stock=stock > 0))
            for o in orders:
                db.add(o)
            db.commit()

    yield _setup
    with SessionLocal() as db:
        _cleanup(db)


def _stock():
    with SessionLocal() as db:
        return db.execute(text("SELECT stock_quantity FROM products WHERE id = :p"), {"p": PRODUCT}).scalar()


def _order(oid):
    with SessionLocal() as db:
        return db.execute(text("SELECT status, razorpay_payment_id, discount_source FROM orders WHERE order_id = :o"), {"o": oid}).fetchone()


async def test_dry_run_reports_a_missing_order_and_writes_nothing(ledger):
    ledger()
    gw = RazorpayLedger([_payment("pay_recon_a", "ORD-RECON-A")])
    report = await reconcile_payments(gw, now=NOW)
    assert [f.kind for f in report.findings] == [CREATE_ORDER]
    assert _order("ORD-RECON-A") is None and _stock() == 5 and gw.refunds == []


async def test_apply_creates_the_missing_order_and_takes_the_stock(ledger):
    ledger()
    with SessionLocal() as db:
        db.add(WebhookEventRecord(event_id="evt_recon_a", event_type="payment.captured", gateway_payment_id="pay_recon_a", outcome="UNMATCHED"))
        db.commit()
    gw = RazorpayLedger([_payment("pay_recon_a", "ORD-RECON-A")])
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert report.findings[0].result == "CREATED"
    assert tuple(_order("ORD-RECON-A")) == ("SETTLED", "pay_recon_a", "RECONCILED")
    assert _stock() == 4
    with SessionLocal() as db:
        assert db.execute(text("SELECT outcome FROM webhook_events WHERE event_id = 'evt_recon_a'")).scalar() == "RECONCILED"

    rerun = await reconcile_payments(gw, now=NOW, apply=True)
    assert rerun.findings == [] and rerun.already_reconciled == 1 and _stock() == 4


async def test_sold_out_capture_is_refunded_exactly_once(ledger):
    ledger(stock=0)
    gw = RazorpayLedger([_payment("pay_recon_b", "ORD-RECON-B")])
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert report.findings[0].kind == REFUND_NO_STOCK and report.findings[0].result == "REFUNDED"
    assert _order("ORD-RECON-B") is None
    assert [r[:2] for r in gw.refunds] == [("pay_recon_b", 999.0)]

    await reconcile_payments(gw, now=NOW, apply=True)
    assert len(gw.refunds) == 1


async def test_second_capture_on_a_settled_order_is_refunded(ledger):
    first = OrderRecord(order_id="ORD-RECON-C", user_id=USER, product_id=PRODUCT, amount_inr=999.0, total_amount_inr=999.0,
                        status="SETTLED", delivery_status="PROCESSING", razorpay_payment_id="pay_recon_c1")
    ledger(orders=[first])
    gw = RazorpayLedger([_payment("pay_recon_c1", "ORD-RECON-C"), _payment("pay_recon_c2", "ORD-RECON-C")])
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert [(f.kind, f.payment_id) for f in report.findings] == [(REFUND_DOUBLE_CAPTURE, "pay_recon_c2")]
    assert [r[0] for r in gw.refunds] == ["pay_recon_c2"]
    assert _order("ORD-RECON-C")[1] == "pay_recon_c1"


async def test_order_stuck_after_a_missed_webhook_is_settled(ledger):
    stuck = OrderRecord(order_id="ORD-RECON-D", user_id=USER, product_id=PRODUCT, amount_inr=999.0, total_amount_inr=999.0,
                        status="PAYMENT_FAILED", delivery_status="PROCESSING")
    ledger(orders=[stuck])
    gw = RazorpayLedger([_payment("pay_recon_d", "ORD-RECON-D")])
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert report.findings[0].kind == SETTLE_EXISTING and report.findings[0].result == "SETTLED"
    assert tuple(_order("ORD-RECON-D")[:2]) == ("SETTLED", "pay_recon_d")


async def test_store_credit_and_foreign_payments_are_left_for_a_human(ledger):
    ledger()
    foreign = _payment("pay_recon_link", "")
    foreign["notes"] = []  # payment links and dashboard payments carry no checkout notes
    gw = RazorpayLedger([_payment("pay_recon_credit", "ORD-RECON-A", credit_inr="200.00"), foreign])
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert [f.kind for f in report.findings] == [REVIEW_STORE_CREDIT]
    assert report.needs_review and report.not_from_checkout == 1
    assert gw.refunds == [] and _order("ORD-RECON-A") is None


async def test_payments_inside_the_grace_period_are_not_touched(ledger):
    ledger()
    gw = RazorpayLedger([_payment("pay_recon_live", "ORD-RECON-A", created_at=NOW - 60)])
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert report.findings == [] and _order("ORD-RECON-A") is None


def _legacy_payment(pid, gateway_order, created_at=NOW - 7200, amount_inr=999.0):
    # Shape create-order produced before it recorded order_id, quantity and credit in the notes.
    return {"id": pid, "entity": "payment", "status": "captured", "amount": int(amount_inr * 100), "amount_refunded": 0,
            "currency": "INR", "order_id": gateway_order, "created_at": created_at,
            "notes": {"product_id": PRODUCT, "user_id": USER, "audit_id": "aud_legacy"}}


def _settled_legacy_order(oid):
    return OrderRecord(order_id=oid, user_id=USER, product_id=PRODUCT, amount_inr=999.0, total_amount_inr=999.0,
                       status="PAID", delivery_status="PROCESSING")


async def test_legacy_payment_is_linked_to_its_order_through_the_gateway_receipt(ledger):
    ledger(orders=[_settled_legacy_order("ORD-RECON-A")])
    gw = RazorpayLedger([_legacy_payment("pay_recon_legacy", "order_gw_legacy")], orders={"order_gw_legacy": "ORD-RECON-A"})
    dry = await reconcile_payments(gw, now=NOW)
    assert [(f.kind, f.order_id) for f in dry.findings] == [(LINK_PAYMENT, "ORD-RECON-A")]
    assert _order("ORD-RECON-A")[1] is None

    applied = await reconcile_payments(gw, now=NOW, apply=True)
    assert applied.findings[0].result == "LINKED"
    assert tuple(_order("ORD-RECON-A")[:2]) == ("PAID", "pay_recon_legacy")
    assert (await reconcile_payments(gw, now=NOW)).already_reconciled == 1


async def test_legacy_payment_without_an_order_is_left_for_review(ledger):
    ledger()
    gw = RazorpayLedger([_legacy_payment("pay_recon_lost", "order_gw_lost")], orders={"order_gw_lost": "ORD-RECON-B"})
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert [f.kind for f in report.findings] == [REVIEW_INCOMPLETE_NOTES]
    assert _order("ORD-RECON-B") is None and gw.refunds == [] and _stock() == 5


async def test_instalment_and_mandate_payments_are_never_read_as_double_captures(ledger):
    settled = OrderRecord(order_id="ORD-RECON-C", user_id=USER, product_id=PRODUCT, amount_inr=999.0, total_amount_inr=999.0,
                          status="SETTLED", delivery_status="PROCESSING", razorpay_payment_id="pay_recon_parent")
    ledger(orders=[settled])
    tranche = _payment("pay_recon_tranche", "ORD-RECON-C", tranche_id="tr_1", tranche_index="2")
    mandate = _payment("pay_recon_mandate", "ORD-RECON-C", mandate_id="man_1")
    gw = RazorpayLedger([tranche, mandate])
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert report.findings == [] and report.not_from_checkout == 2 and gw.refunds == []


async def test_legacy_checkout_with_an_older_receipt_format_is_surfaced(ledger):
    ledger()
    gw = RazorpayLedger([_legacy_payment("pay_recon_old", "order_gw_old")], orders={"order_gw_old": "ord_109c7b8a9c1a"})
    report = await reconcile_payments(gw, now=NOW)
    assert [(f.kind, f.order_id) for f in report.findings] == [(REVIEW_INCOMPLETE_NOTES, "ord_109c7b8a9c1a")]


async def test_two_unlinked_captures_on_one_legacy_order_link_the_first_and_flag_the_second(ledger):
    ledger(orders=[_settled_legacy_order("ORD-RECON-C")])
    gw = RazorpayLedger(
        [_legacy_payment("pay_recon_dup2", "order_gw_dup", created_at=NOW - 3600),
         _legacy_payment("pay_recon_dup1", "order_gw_dup", created_at=NOW - 7200)],
        orders={"order_gw_dup": "ORD-RECON-C"},
    )
    report = await reconcile_payments(gw, now=NOW, apply=True)
    assert [(f.kind, f.payment_id) for f in report.findings] == [
        (LINK_PAYMENT, "pay_recon_dup1"), (REVIEW_POSSIBLE_DOUBLE_CAPTURE, "pay_recon_dup2"),
    ]
    assert gw.refunds == [] and gw.order_fetches == ["order_gw_dup"]
