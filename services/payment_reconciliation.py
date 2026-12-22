"""Gateway-to-ledger payment reconciliation.

Webhooks are best-effort: a shopper can pay and close the tab before verify-payment runs, a webhook can be
dropped, or two captures can land on one order. This job treats the gateway as the record of money moved
and makes the local ledger agree with it:

  CREATE_ORDER            captured, no local order, notes identify our checkout -> create the settled order
  SETTLE_EXISTING         captured, local order exists but is not settled       -> mark it settled
  REFUND_NO_STOCK         captured, no local order, stock gone since checkout   -> refund in full
  REFUND_DOUBLE_CAPTURE   captured, order already settled by another payment    -> refund the extra payment
  LINK_PAYMENT            settled order that predates stored payment ids        -> record the payment id on it
  REVIEW_*                needs a human (amount mismatch, store credit, incomplete notes); nothing is changed

Dry-run by default. Every applied action re-reads the gateway first, so two overlapping runs never refund twice,
and the order id primary key stops a second run from creating the same order.
"""
from __future__ import annotations

import asyncio
import datetime
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set
from uuid import uuid4

from core.telemetry import log_debug_telemetry

logger = logging.getLogger(__name__)

SETTLED_STATUSES = frozenset({"SETTLED", "PAID"})
OPEN_WEBHOOK_OUTCOMES = ("UNMATCHED", "DOUBLE_CAPTURE")
# verify-payment normally lands within seconds of capture; leave it room so the job never races a live checkout.
DEFAULT_GRACE_S = 30 * 60

CREATE_ORDER = "CREATE_ORDER"
SETTLE_EXISTING = "SETTLE_EXISTING"
REFUND_NO_STOCK = "REFUND_NO_STOCK"
REFUND_DOUBLE_CAPTURE = "REFUND_DOUBLE_CAPTURE"
REVIEW_AMOUNT_MISMATCH = "REVIEW_AMOUNT_MISMATCH"
REVIEW_STORE_CREDIT = "REVIEW_STORE_CREDIT"
REVIEW_INCOMPLETE_NOTES = "REVIEW_INCOMPLETE_NOTES"
REVIEW_POSSIBLE_DOUBLE_CAPTURE = "REVIEW_POSSIBLE_DOUBLE_CAPTURE"
LINK_PAYMENT = "LINK_PAYMENT"
# Instalment and mandate payments also carry an order_id note, pointing at the parent order or the mandate's cycle
# order. Read as checkout captures, every instalment would look like a second charge and be refunded.
NON_CHECKOUT_NOTE_KEYS = frozenset({"tranche_id", "tranche_index", "parent_order_id", "is_multi_tranche", "mandate_id"})
REFUND_KINDS = frozenset({REFUND_NO_STOCK, REFUND_DOUBLE_CAPTURE})


@dataclass
class Finding:
    kind: str
    payment_id: str
    gateway_order_id: Optional[str]
    order_id: Optional[str]
    amount_inr: float
    detail: str
    applied: bool = False
    result: Optional[str] = None
    notes: Dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass
class ReconciliationReport:
    window_from: int
    window_to: int
    payments_scanned: int = 0
    already_reconciled: int = 0
    not_from_checkout: int = 0
    findings: List[Finding] = field(default_factory=list)

    @property
    def needs_review(self) -> List[Finding]:
        return [f for f in self.findings if f.kind.startswith("REVIEW_") or f.result == "FAILED"]


def _notes(payment: Dict[str, Any]) -> Dict[str, Any]:
    raw = payment.get("notes")
    return raw if isinstance(raw, dict) else {}  # Razorpay sends [] for empty notes


def _open_capture(payment: Dict[str, Any]) -> bool:
    """Captured and not already (partly) refunded: the only payments that can still be out of step."""
    return payment.get("status") == "captured" and int(payment.get("amount_refunded") or 0) == 0


def _inr(paise: Any) -> float:
    return round(int(paise or 0) / 100.0, 2)


async def _gather_candidates(gateway: Any, from_ts: int, to_ts: int, report: ReconciliationReport) -> Dict[str, Dict[str, Any]]:
    def sweep() -> Dict[str, Dict[str, Any]]:
        found: Dict[str, Dict[str, Any]] = {}
        for p in gateway.iter_payments(from_ts, to_ts):
            report.payments_scanned += 1
            if _open_capture(p) and int(p.get("created_at") or 0) <= to_ts:
                found[str(p["id"])] = p
        return found

    candidates = await asyncio.to_thread(sweep)

    # Webhook rows outside the sweep window (older captures, or the window was narrowed) still get resolved.
    from database.models import AsyncSessionLocal, WebhookEventRecord
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(WebhookEventRecord.gateway_payment_id)
            .where(WebhookEventRecord.outcome.in_(OPEN_WEBHOOK_OUTCOMES), WebhookEventRecord.gateway_payment_id.isnot(None))
        )).scalars().all()
    for pid in set(rows) - set(candidates):
        p = await asyncio.to_thread(gateway.fetch_payment, pid)
        if _open_capture(p) and int(p.get("created_at") or 0) <= to_ts:
            candidates[str(pid)] = p
    await _attach_receipts(gateway, candidates)
    return candidates


def _is_checkout_payment(p: Dict[str, Any]) -> bool:
    """Single-order checkout captures (create-order and the agent checkout tool) are the only ones this job owns."""
    notes = _notes(p)
    return bool(notes.get("product_id")) and not (NON_CHECKOUT_NOTE_KEYS & notes.keys())


async def _attach_receipts(gateway: Any, candidates: Dict[str, Dict[str, Any]]) -> None:
    """Checkouts made before create-order put our order id in the notes can still be matched: checkout always
    used our order id as the gateway receipt. One fetch per distinct gateway order, only for payments that need it."""
    need = {str(p["order_id"]) for p in candidates.values()
            if _is_checkout_payment(p) and not _notes(p).get("order_id") and p.get("order_id")}
    receipts: Dict[str, Optional[str]] = {}
    for gw_order in need:
        order = await asyncio.to_thread(gateway.fetch_order, gw_order)
        receipts[gw_order] = str(order.get("receipt") or "") or None
    for p in candidates.values():
        receipt = receipts.get(str(p.get("order_id")))
        if receipt:
            p["_receipt"] = receipt


def _local_order_id(p: Dict[str, Any]) -> Optional[str]:
    return _notes(p).get("order_id") or p.get("_receipt")


async def _classify(candidates: Dict[str, Dict[str, Any]], report: ReconciliationReport) -> None:
    from database.models import AsyncSessionLocal, OrderRecord
    from sqlalchemy import select, or_

    if not candidates:
        return
    async with AsyncSessionLocal() as db:
        # Two set-based lookups instead of one query per payment.
        settled_ids: Set[str] = set((await db.execute(
            select(OrderRecord.razorpay_payment_id).where(OrderRecord.razorpay_payment_id.in_(list(candidates)))
        )).scalars().all())

        checkout = {pid: p for pid, p in candidates.items() if _is_checkout_payment(p)}
        report.not_from_checkout += len(candidates) - len(checkout)
        open_payments = {pid: p for pid, p in checkout.items() if pid not in settled_ids}
        report.already_reconciled += len(checkout) - len(open_payments)
        local_ids = {str(_local_order_id(p)) for p in open_payments.values() if _local_order_id(p)}
        gateway_ids = {str(p.get("order_id")) for p in open_payments.values() if p.get("order_id")}
        orders = (await db.execute(select(OrderRecord).where(or_(
            OrderRecord.order_id.in_(list(local_ids) or [""]),
            OrderRecord.razorpay_order_id.in_(list(gateway_ids) or [""]),
        )))).scalars().all()

    by_local = {o.order_id: o for o in orders}
    by_gateway = {o.razorpay_order_id: o for o in orders if o.razorpay_order_id}

    # Earliest payment first, so when legacy orders carry no payment id the first capture is the one linked.
    linked_orders: Set[str] = set()
    for pid, p in sorted(open_payments.items(), key=lambda kv: int(kv[1].get("created_at") or 0)):
        notes = _notes(p)
        gw_order = p.get("order_id")
        local_id = _local_order_id(p)
        amount = _inr(p.get("amount"))
        order = by_local.get(str(local_id)) if local_id else None
        order = order or (by_gateway.get(str(gw_order)) if gw_order else None)

        def add(kind: str, detail: str) -> None:
            report.findings.append(Finding(kind, pid, gw_order, (order.order_id if order else local_id), amount, detail, notes=notes))

        if order is not None:
            expected = round(float(order.amount_inr or order.total_amount_inr or 0.0), 2)
            if order.status in SETTLED_STATUSES and order.razorpay_payment_id and order.razorpay_payment_id != pid:
                add(REFUND_DOUBLE_CAPTURE, f"order already settled by {order.razorpay_payment_id}")
            elif abs(expected - amount) > 0.01:
                add(REVIEW_AMOUNT_MISMATCH, f"captured {amount:.2f}, order expects {expected:.2f}")
            elif order.order_id in linked_orders:
                # Two unlinked captures on one legacy order: which one the order was settled with is unknowable
                # from the ledger, so a refund decision stays with a human.
                add(REVIEW_POSSIBLE_DOUBLE_CAPTURE, "another capture on this order was linked first in this run")
            elif order.status in SETTLED_STATUSES:
                add(LINK_PAYMENT, "settled order has no gateway payment id recorded")
            else:
                add(SETTLE_EXISTING, f"order is {order.status} but the gateway captured the payment")
            linked_orders.add(order.order_id)
            continue

        if not local_id:
            add(REVIEW_INCOMPLETE_NOTES, "checkout payment with neither an order_id note nor a gateway receipt")
            continue
        if float(notes.get("credit_inr") or 0.0) > 0:
            add(REVIEW_STORE_CREDIT, "checkout applied store credit; the credit debit cannot be replayed safely")
        elif not notes.get("user_id"):
            add(REVIEW_INCOMPLETE_NOTES, "gateway notes lack user_id")
        elif "quantity" not in notes or "credit_inr" not in notes:
            # Older checkouts did not record quantity or store credit; recreating the order would guess both.
            add(REVIEW_INCOMPLETE_NOTES, "checkout predates quantity/credit notes; order cannot be rebuilt safely")
        else:
            add(CREATE_ORDER, "captured payment has no local order")


def _audit(order_id: str, user_id: str, product_id: Optional[str], amount_inr: float, action: str, decision: str, reason: str, ref: str):
    from database.models import AuditRecord
    return AuditRecord(
        audit_id=f"aud_rec_{uuid4().hex[:10]}",
        user_id=user_id or "default_user",
        order_id=order_id,
        timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
        product_id=product_id,
        amount_inr=amount_inr,
        financial_amount_inr=amount_inr,
        decision=decision,
        action="payment_reconciliation",
        action_executed=action,
        gate_decision=decision,
        claim_reason=reason,
        agentic_commerce_reference_id=ref,
    )


async def _close_webhook_rows(db: Any, payment_id: str, outcome: str) -> None:
    from database.models import WebhookEventRecord
    from sqlalchemy import update
    await db.execute(
        update(WebhookEventRecord)
        .where(WebhookEventRecord.gateway_payment_id == payment_id, WebhookEventRecord.outcome.in_(OPEN_WEBHOOK_OUTCOMES))
        .values(outcome=outcome)
    )


async def _create_order(f: Finding) -> str:
    """Returns CREATED, or NO_STOCK when the units are gone (the caller then refunds)."""
    from database.models import AsyncSessionLocal, OrderRecord, ProductRecord
    from sqlalchemy import select, update

    qty = max(1, int(f.notes.get("quantity") or 1))
    product_id = str(f.notes["product_id"])
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            update(ProductRecord)
            .where(ProductRecord.id == product_id, ProductRecord.stock_quantity >= qty)
            .values(stock_quantity=ProductRecord.stock_quantity - qty)
        )
        if res.rowcount == 0:
            await db.rollback()
            return "NO_STOCK"
        await db.execute(update(ProductRecord).where(ProductRecord.id == product_id, ProductRecord.stock_quantity <= 0).values(in_stock=False))
        list_price = (await db.execute(select(ProductRecord.price_inr).where(ProductRecord.id == product_id))).scalar()
        db.add(OrderRecord(
            order_id=str(f.order_id),
            user_id=str(f.notes["user_id"]),
            product_id=product_id,
            amount_inr=f.amount_inr,
            total_amount_inr=f.amount_inr,
            list_price_inr=round(float(list_price) * qty, 2) if list_price is not None else None,
            discount_source="RECONCILED",
            quantity=qty,
            status="SETTLED",
            delivery_status="PROCESSING",
            resolution_status="UNRESOLVED",
            razorpay_payment_id=f.payment_id,
            razorpay_order_id=f.gateway_order_id,
        ))
        db.add(_audit(str(f.order_id), str(f.notes["user_id"]), product_id, f.amount_inr, "RECONCILED_ORDER_CREATED", "APPROVED",
                      "Gateway captured payment with no local order; order created from gateway notes", f.payment_id))
        await _close_webhook_rows(db, f.payment_id, "RECONCILED")
        await db.commit()
    return "CREATED"


async def _settle_existing(f: Finding) -> str:
    from database.models import AsyncSessionLocal, OrderRecord
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        order = (await db.execute(select(OrderRecord).where(OrderRecord.order_id == f.order_id).with_for_update())).scalars().first()
        if order is None or (order.status in SETTLED_STATUSES and order.razorpay_payment_id):
            await db.rollback()
            return "SKIPPED_CHANGED"
        if order.status in SETTLED_STATUSES:
            # Settled before payment ids were stored: link the payment so later runs and refunds can find it.
            order.razorpay_payment_id = f.payment_id
            order.razorpay_order_id = order.razorpay_order_id or f.gateway_order_id
            await _close_webhook_rows(db, f.payment_id, "RECONCILED")
            await db.commit()
            return "LINKED"
        order.status = "SETTLED"
        order.razorpay_payment_id = f.payment_id
        order.razorpay_order_id = order.razorpay_order_id or f.gateway_order_id
        if order.delivery_status not in ("DELIVERED", "RESOLVED_STORE_CREDIT", "RESOLVED_REFUND", "RESOLVED_EXCHANGE"):
            order.delivery_status = "PROCESSING"
        db.add(_audit(order.order_id, order.user_id, order.product_id, f.amount_inr, "RECONCILED_ORDER_SETTLED", "APPROVED",
                      "Gateway captured payment for an order the ledger had not settled", f.payment_id))
        await _close_webhook_rows(db, f.payment_id, "RECONCILED")
        await db.commit()
    return "SETTLED"


async def _refund(gateway: Any, f: Finding, reason: str) -> str:
    from database.models import AsyncSessionLocal
    # Re-read the gateway: if another run or an operator refunded meanwhile, do nothing.
    live = await asyncio.to_thread(gateway.fetch_payment, f.payment_id)
    if not _open_capture(live):
        return "SKIPPED_ALREADY_REFUNDED"
    refund = await gateway.issue_refund_async(
        f.payment_id, f.amount_inr, notes={"reason": f"reconciliation_{f.kind.lower()}", "order_id": str(f.order_id or "")}
    )
    async with AsyncSessionLocal() as db:
        if f.order_id:
            db.add(_audit(str(f.order_id), str(f.notes.get("user_id") or "default_user"), f.notes.get("product_id"), f.amount_inr,
                          f"RECONCILED_{f.kind}", "APPROVED", reason, str(refund.get("id") or f.payment_id)))
        await _close_webhook_rows(db, f.payment_id, "REFUNDED")
        await db.commit()
    return "REFUNDED"


async def _apply(gateway: Any, f: Finding) -> None:
    try:
        if f.kind == CREATE_ORDER:
            outcome = await _create_order(f)
            if outcome == "NO_STOCK":
                f.kind = REFUND_NO_STOCK
                f.detail = "stock sold out between checkout and reconciliation"
                outcome = await _refund(gateway, f, "Captured payment could not be fulfilled: item sold out; refunded in full")
        elif f.kind in (SETTLE_EXISTING, LINK_PAYMENT):
            outcome = await _settle_existing(f)
        elif f.kind == REFUND_DOUBLE_CAPTURE:
            outcome = await _refund(gateway, f, "Second capture on an already settled order; refunded in full")
        else:
            return
        f.applied, f.result = True, outcome
    except Exception as exc:
        # One bad payment must not stop the rest of the run; it is reported for review instead.
        f.result = "FAILED"
        f.detail = f"{f.detail}; apply failed: {type(exc).__name__}: {exc}"
        logger.warning("reconciliation of %s failed: %s", f.payment_id, exc)


async def reconcile_payments(
    gateway: Any,
    lookback_s: int = 48 * 3600,
    grace_s: int = DEFAULT_GRACE_S,
    apply: bool = False,
    now: Optional[float] = None,
) -> ReconciliationReport:
    from database.models import AsyncSessionLocal
    if AsyncSessionLocal is None:
        raise RuntimeError("No database session factory configured.")

    t0 = time.perf_counter()
    to_ts = int((now or time.time()) - grace_s)
    from_ts = to_ts - int(lookback_s)
    report = ReconciliationReport(window_from=from_ts, window_to=to_ts)

    candidates = await _gather_candidates(gateway, from_ts, to_ts, report)
    await _classify(candidates, report)
    if apply:
        # Sequential on purpose: each action is a gateway call plus a row lock, and volume is a handful per run.
        for f in report.findings:
            await _apply(gateway, f)

    log_debug_telemetry("payment_reconciliation_run", {
        "apply": apply,
        "scanned": report.payments_scanned,
        "candidates": len(candidates),
        "findings": {k: sum(1 for f in report.findings if f.kind == k) for k in {f.kind for f in report.findings}},
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
    })
    return report


def summarise(report: ReconciliationReport) -> Iterable[str]:
    fmt = lambda ts: datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    yield f"Window: {fmt(report.window_from)} to {fmt(report.window_to)}"
    yield (f"Payments scanned: {report.payments_scanned} | already in ledger: {report.already_reconciled} | "
           f"not from checkout: {report.not_from_checkout} | findings: {len(report.findings)}")
    for f in report.findings:
        state = f.result or "pending"
        yield f"  {f.kind:<24} {f.payment_id:<22} order={f.order_id or '-':<22} INR {f.amount_inr:>10,.2f}  [{state}] {f.detail}"
