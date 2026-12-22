"""Money-path agent invariants: fail-closed gateway, idempotent reversal, honest tranche/mandate settlement,
and durable-queue crash recovery. The Razorpay network client is the only thing replaced (external boundary)."""
import asyncio
import datetime
import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from database.models import (
    AsyncSessionLocal, MandateRecord, OrderRecord, OrderTrancheRecord, Base,
)
from services.payment_provider import PaymentProviderService

UTC = datetime.timezone.utc
SEED_USER = "u_money"


def _aw(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _provider(client=None) -> PaymentProviderService:
    svc = PaymentProviderService.__new__(PaymentProviderService)
    svc._client = client
    svc.key_id = svc.key_secret = "k"
    svc.currency = "INR"
    return svc


async def _purge_seeded_orders():
    from sqlalchemy import delete
    async with AsyncSessionLocal() as db:
        seeded = select(OrderRecord.order_id).where(OrderRecord.user_id == SEED_USER)
        await db.execute(delete(OrderTrancheRecord).where(OrderTrancheRecord.order_id.in_(seeded)))
        await db.execute(delete(OrderRecord).where(OrderRecord.user_id == SEED_USER))
        await db.commit()


@pytest.fixture(autouse=True)
async def _isolated_seed_orders():
    # The tranche job processes every due tranche in the database. Orders left by an earlier run become overdue
    # days later and send the job to the real gateway for refunds, so each test starts and ends without them.
    await _purge_seeded_orders()
    yield
    await _purge_seeded_orders()


# ── gateway fail-closed ─────────────────────────────────────────────────────

@pytest.mark.parametrize("pid", ["pay_test_x", "order_123", "", "mock_pay"])
def test_capture_without_real_gateway_is_rejected(pid):
    svc = _provider(client=None)
    with pytest.raises(HTTPException) as exc:
        svc.capture_payment(pid, 100.0)
    assert exc.value.status_code in (400, 502)


def test_capture_error_without_gateway_confirmation_is_502():
    client = MagicMock()
    client.payment.capture.side_effect = RuntimeError("already captured?")
    client.payment.fetch.return_value = {"status": "authorized", "amount": 10000}
    with pytest.raises(HTTPException) as exc:
        _provider(client).capture_payment("pay_abc", 100.0)
    assert exc.value.status_code == 502


def test_capture_accepts_gateway_confirmed_auto_capture_for_same_amount_only():
    client = MagicMock()
    client.payment.capture.side_effect = RuntimeError("already captured")
    client.payment.fetch.return_value = {"status": "captured", "amount": 10000}
    assert _provider(client).capture_payment("pay_abc", 100.0)["status"] == "captured"
    client.payment.fetch.return_value = {"status": "captured", "amount": 5000}
    with pytest.raises(HTTPException):
        _provider(client).capture_payment("pay_abc", 100.0)


def test_refund_never_fabricates_a_ledger_refund():
    with pytest.raises(HTTPException) as exc:
        _provider(MagicMock()).issue_refund("order_not_a_payment", 10.0)
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        _provider(None).issue_refund("pay_abc", 10.0)
    assert exc.value.status_code == 502


# ── saga reversal ───────────────────────────────────────────────────────────

async def _seed_order(order_id, status="PAID", pay_id=None, tranches=()):
    async with AsyncSessionLocal() as db:
        db.add(OrderRecord(order_id=order_id, user_id=SEED_USER, product_id="p1", amount_inr=300.0,
                           status=status, delivery_status="PROCESSING", razorpay_payment_id=pay_id))
        await db.flush()
        for idx, (st, pid, amt) in enumerate(tranches, start=1):
            db.add(OrderTrancheRecord(id=f"tr_{order_id}_{idx}", order_id=order_id, tranche_index=idx,
                                      amount_inr=amt, status=st, razorpay_payment_id=pid,
                                      due_date=datetime.datetime.now(UTC) - datetime.timedelta(days=1)))
        await db.commit()


async def test_reversal_refunds_only_collected_tranches_once():
    from services.saga_rollback import reverse_order_payments
    oid = f"ord_rev_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, tranches=[("SETTLED", "pay_real1", 100.0), ("PENDING", None, 100.0), ("PENDING", None, 100.0)])
    refund = AsyncMock(return_value={"id": "rfnd_1"})
    with patch("services.payment_provider.payment_provider.issue_refund_async", refund):
        first = await reverse_order_payments(oid)
        second = await reverse_order_payments(oid)
    assert first["status"] == "reversed" and first["amount_inr"] == 100.0
    assert second["status"] == "already_reversed"
    refund.assert_awaited_once()
    assert refund.await_args.args[0] == "pay_real1" and refund.await_args.args[1] == 100.0
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(OrderTrancheRecord).where(OrderTrancheRecord.order_id == oid))).scalars().all()
    assert sorted(r.status for r in rows) == ["CANCELLED", "CANCELLED", "REFUNDED"]


async def test_reversal_fails_closed_when_paid_order_has_no_gateway_payment():
    from services.saga_rollback import reverse_order_payments
    oid = f"ord_rev_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, status="PAID", pay_id="order_fake_not_pay")
    refund = AsyncMock()
    with patch("services.payment_provider.payment_provider.issue_refund_async", refund):
        res = await reverse_order_payments(oid)
    assert res["status"] == "compensation_failed" and res["error"] == "no_gateway_payment_to_refund"
    refund.assert_not_called()
    async with AsyncSessionLocal() as db:
        order = (await db.execute(select(OrderRecord).where(OrderRecord.order_id == oid))).scalars().first()
    assert order.status == "PAID"


async def test_reversal_gateway_failure_keeps_order_open_and_retry_succeeds():
    from services.saga_rollback import reverse_order_payments
    oid = f"ord_rev_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, status="PAID", pay_id="pay_ok1")
    failing = AsyncMock(side_effect=HTTPException(status_code=502, detail="gateway down"))
    with patch("services.payment_provider.payment_provider.issue_refund_async", failing):
        res = await reverse_order_payments(oid)
    assert res["status"] == "compensation_failed"
    working = AsyncMock(return_value={"id": "rfnd_2"})
    with patch("services.payment_provider.payment_provider.issue_refund_async", working):
        res2 = await reverse_order_payments(oid)
    assert res2["status"] == "reversed" and res2["amount_inr"] == 300.0
    working.assert_awaited_once()


# ── tranche job ─────────────────────────────────────────────────────────────

async def test_tranche_job_never_settles_without_customer_payment():
    from core.tasks import execute_due_tranches_job
    oid = f"ord_tj_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, tranches=[("SETTLED", "pay_t1", 100.0), ("PENDING", None, 100.0)])
    with patch("services.payment_provider.payment_provider.create_order_async",
               AsyncMock(return_value={"id": "order_gw_1"})):
        summary = await execute_due_tranches_job.func()
    async with AsyncSessionLocal() as db:
        t2 = (await db.execute(select(OrderTrancheRecord).where(
            OrderTrancheRecord.order_id == oid, OrderTrancheRecord.tranche_index == 2))).scalars().first()
    assert t2.status == "PENDING" and t2.razorpay_order_id == "order_gw_1" and t2.razorpay_payment_id is None
    assert summary["failed_count"] == 0


async def test_tranche_job_gateway_outage_leaves_tranche_pending():
    from core.tasks import execute_due_tranches_job
    oid = f"ord_tj_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, tranches=[("SETTLED", "pay_t1", 100.0), ("PENDING", None, 100.0)])
    with patch("services.payment_provider.payment_provider.create_order_async",
               AsyncMock(side_effect=HTTPException(status_code=502, detail="down"))):
        await execute_due_tranches_job.func()
    async with AsyncSessionLocal() as db:
        t2 = (await db.execute(select(OrderTrancheRecord).where(
            OrderTrancheRecord.order_id == oid, OrderTrancheRecord.tranche_index == 2))).scalars().first()
    assert t2.status == "PENDING" and t2.razorpay_order_id is None


async def test_tranche_unpaid_past_grace_fails_and_refunds_only_collected():
    from core.tasks import execute_due_tranches_job
    oid = f"ord_tj_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, tranches=[("SETTLED", "pay_t1", 100.0), ("PENDING", None, 100.0)])
    async with AsyncSessionLocal() as db:
        t2 = (await db.execute(select(OrderTrancheRecord).where(
            OrderTrancheRecord.order_id == oid, OrderTrancheRecord.tranche_index == 2))).scalars().first()
        t2.due_date = datetime.datetime.now(UTC) - datetime.timedelta(days=30)
        await db.commit()
    refund = AsyncMock(return_value={"id": "rfnd_3"})
    with patch("services.payment_provider.payment_provider.issue_refund_async", refund), \
         patch("services.transaction_gating.transaction_gating.record_completed_transaction"):
        summary = await execute_due_tranches_job.func()
    assert summary["failed_count"] >= 1
    refund.assert_awaited_once()
    assert refund.await_args.args[:2] == ("pay_t1", 100.0)


# ── mandate executor ────────────────────────────────────────────────────────

async def _seed_mandate():
    mid = f"man_{uuid.uuid4().hex[:10]}"
    async with AsyncSessionLocal() as db:
        db.add(MandateRecord(
            mandate_id=mid, user_id="u_mandate", product_id="p_m", quantity=1, frequency_days=30,
            unit_price_inr=500.0, discount_pct=10.0, max_amount_inr=450.0,
            idempotency_hash=uuid.uuid4().hex, status="ACTIVE",
            next_execution_at=datetime.datetime.now(UTC) - datetime.timedelta(minutes=5)))
        await db.commit()
    return mid


async def test_mandate_cycle_executes_once_under_concurrency_and_never_claims_payment():
    from core.tasks import execute_due_mandates_job
    mid = await _seed_mandate()
    gw = AsyncMock(return_value={"id": "order_man_gw"})
    with patch("services.payment_provider.payment_provider.create_order_async", gw), \
         patch("services.transaction_gating.transaction_gating.evaluate_checkout_intent", return_value={"approved": True}):
        a, b = await asyncio.gather(execute_due_mandates_job(), execute_due_mandates_job())
    mine = [e for e in a + b if e["mandate_id"] == mid]
    assert len(mine) == 1
    async with AsyncSessionLocal() as db:
        orders = (await db.execute(select(OrderRecord).where(OrderRecord.order_id.like(f"ord_man_{mid}_%")))).scalars().all()
        m = (await db.execute(select(MandateRecord).where(MandateRecord.mandate_id == mid))).scalars().first()
    assert len(orders) == 1
    assert orders[0].status == "PENDING_PAYMENT" and orders[0].razorpay_payment_id is None
    assert _aw(m.next_execution_at) > datetime.datetime.now(UTC)


async def test_mandate_gateway_failure_does_not_advance_or_create_order():
    from core.tasks import execute_due_mandates_job
    mid = await _seed_mandate()
    with patch("services.payment_provider.payment_provider.create_order_async",
               AsyncMock(side_effect=HTTPException(status_code=502, detail="down"))), \
         patch("services.transaction_gating.transaction_gating.evaluate_checkout_intent", return_value={"approved": True}):
        done = await execute_due_mandates_job()
    assert not [e for e in done if e["mandate_id"] == mid]
    async with AsyncSessionLocal() as db:
        orders = (await db.execute(select(OrderRecord).where(OrderRecord.order_id.like(f"ord_man_{mid}_%")))).scalars().all()
        m = (await db.execute(select(MandateRecord).where(MandateRecord.mandate_id == mid))).scalars().first()
    assert orders == []
    assert _aw(m.next_execution_at) <= datetime.datetime.now(UTC)


# ── durable queue ───────────────────────────────────────────────────────────

async def test_queue_unavailable_task_is_not_executed():
    from core.tasks import BackgroundTaskWrapper, durable_queue
    ran = []

    async def job():
        ran.append(1)

    wrapped = BackgroundTaskWrapper(job)
    with patch.object(durable_queue, "_get_redis", AsyncMock(return_value=None)):
        assert await wrapped.delay() is None
    assert ran == []


async def test_recover_orphans_reruns_unacked_task_and_acks():
    from core.tasks import _TASK_REGISTRY, BackgroundTaskWrapper, durable_queue
    ran = []

    async def orphan_job(x):
        ran.append(x)

    BackgroundTaskWrapper(orphan_job)
    payload = {"task_id": "task_orphan1", "task_name": "orphan_job", "args": json.dumps([7]),
               "kwargs": json.dumps({}), "max_retries": 0, "retry_delay": 0}
    client = MagicMock()
    client.xreadgroup = AsyncMock(return_value=[])
    client.xautoclaim = AsyncMock(return_value=("0-0", [("1-1", {"data": json.dumps(payload)})], []))
    client.xack = AsyncMock()
    client.xgroup_create = AsyncMock()
    with patch.object(durable_queue, "_get_redis", AsyncMock(return_value=client)):
        durable_queue._is_redis_available = True
        n = await durable_queue.recover_orphans(min_idle_ms=0)
    assert n == 1 and ran == [7]
    client.xack.assert_awaited_once()
    _TASK_REGISTRY.pop("orphan_job", None)


# ── high findings: saga status, recovery, lifo idempotence, refund endpoint, mandate task ──

from database.models import SagaStateRecord, StoreCreditLedgerRecord, UserSettingRecord, AuditRecord  # noqa: E402


async def test_saga_reports_compensation_failed_when_a_compensation_keeps_failing():
    from services.saga_rollback import SagaTransactionCoordinator
    saga = SagaTransactionCoordinator(user_id="u_saga")
    attempts = {"n": 0}

    async def act(**_):
        return {}

    async def bad_comp(**_):
        attempts["n"] += 1
        raise RuntimeError("gateway down")

    async def boom(**_):
        raise RuntimeError("step failed")

    saga.add_step("one", act, bad_comp)
    saga.add_step("two", boom, act)
    with patch("asyncio.sleep", AsyncMock()):
        res = await saga.execute()
    assert res["status"] == "compensation_failed"
    assert attempts["n"] == 3
    assert res["receipt"]["status"] == "COMPENSATION_FAILED"
    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(SagaStateRecord).where(SagaStateRecord.saga_id == saga.saga_id))).scalars().first()
    assert row.status == "COMPENSATION_FAILED"


async def test_stuck_saga_recovery_reverses_collected_money_and_flags_unrecoverable():
    from services.saga_rollback import recover_stuck_sagas
    oid = f"ord_stuck_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, status="PAID", pay_id="pay_stuck1")
    old = datetime.datetime.now(UTC) - datetime.timedelta(hours=1)
    ok_id, bad_id = f"saga_ok_{uuid.uuid4().hex[:6]}", f"saga_bad_{uuid.uuid4().hex[:6]}"
    async with AsyncSessionLocal() as db:
        db.add(SagaStateRecord(saga_id=ok_id, order_id=oid, user_id="u_money", status="RUNNING", updated_at=old))
        db.add(SagaStateRecord(saga_id=bad_id, order_id=None, user_id="u_money", status="COMPENSATING", updated_at=old))
        await db.commit()
    with patch("services.payment_provider.payment_provider.issue_refund_async", AsyncMock(return_value={"id": "rfnd_s"})):
        await recover_stuck_sagas()
    async with AsyncSessionLocal() as db:
        ok = (await db.execute(select(SagaStateRecord).where(SagaStateRecord.saga_id == ok_id))).scalars().first()
        bad = (await db.execute(select(SagaStateRecord).where(SagaStateRecord.saga_id == bad_id))).scalars().first()
    assert ok.status == "COMPENSATED_ROLLED_BACK"
    assert bad.status == "COMPENSATION_FAILED"


async def _seed_credit_order(order_id, user, debit):
    async with AsyncSessionLocal() as db:
        db.add(OrderRecord(order_id=order_id, user_id=user, product_id="p1", amount_inr=500.0, status="PENDING", delivery_status="PENDING"))
        db.add(UserSettingRecord(user_id=user, store_credit_balance_inr=0.0))
        await db.flush()
        db.add(StoreCreditLedgerRecord(id=f"sc_deb_{uuid.uuid4().hex[:8]}", user_id=user, amount_inr=debit,
                                       transaction_type="DEBIT", reference_id=order_id, notes="debit"))
        await db.commit()


async def test_abort_recredits_ledger_amount_once_and_ignores_client_amount():
    from services.saga_rollback import SagaTransactionCoordinator
    user, oid = f"u_abort_{uuid.uuid4().hex[:6]}", f"ord_ab_{uuid.uuid4().hex[:8]}"
    await _seed_credit_order(oid, user, 120.0)
    first = await SagaTransactionCoordinator(order_id=oid, user_id=user).execute_lifo_compensation(
        reason="USER_ABORTED", debited_store_credit_inr=999999.0)
    second = await SagaTransactionCoordinator(order_id=oid, user_id=user).execute_lifo_compensation(
        reason="USER_ABORTED", debited_store_credit_inr=999999.0)
    assert second == first
    async with AsyncSessionLocal() as db:
        bal = (await db.execute(select(UserSettingRecord).where(UserSettingRecord.user_id == user))).scalars().first()
        credits = (await db.execute(select(StoreCreditLedgerRecord).where(
            StoreCreditLedgerRecord.reference_id == oid, StoreCreditLedgerRecord.transaction_type == "CREDIT"))).scalars().all()
        order = (await db.execute(select(OrderRecord).where(OrderRecord.order_id == oid))).scalars().first()
    assert bal.store_credit_balance_inr == 120.0
    assert len(credits) == 1 and credits[0].amount_inr == 120.0
    assert order.status == "ABORTED_COMPENSATED"


async def test_abort_rejects_other_users_order_and_settled_orders():
    from services.saga_rollback import SagaTransactionCoordinator
    oid = f"ord_ab_{uuid.uuid4().hex[:8]}"
    owner = f"owner_{uuid.uuid4().hex[:6]}"
    await _seed_credit_order(oid, owner, 50.0)
    with pytest.raises(HTTPException) as exc:
        await SagaTransactionCoordinator(order_id=oid, user_id="attacker_u").execute_lifo_compensation(reason="x")
    assert exc.value.status_code == 403
    sid = f"ord_settled_{uuid.uuid4().hex[:8]}"
    await _seed_order(sid, status="PAID", pay_id="pay_x")
    with pytest.raises(HTTPException) as exc:
        await SagaTransactionCoordinator(order_id=sid, user_id="u_money").execute_lifo_compensation(reason="x")
    assert exc.value.status_code == 409


async def test_refund_is_owner_bound_capped_and_not_repeatable():
    from services.refund_service import refund_service
    oid = f"ord_rf_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, status="PAID", pay_id="pay_rf1")
    gw = AsyncMock(return_value={"id": "rfnd_x"})
    with patch("services.payment_provider.payment_provider.issue_refund_async", gw):
        with pytest.raises(HTTPException) as exc:
            await refund_service.process_owned_refund(oid, 10.0, "r", caller_user_id="someone_else")
        assert exc.value.status_code == 404
        ok = await refund_service.process_owned_refund(oid, 200.0, "r", caller_user_id="u_money")
        assert ok["refundable_remaining_inr"] == 100.0
        with pytest.raises(HTTPException) as exc:
            await refund_service.process_owned_refund(oid, 150.0, "r", caller_user_id="u_money")
        assert exc.value.status_code == 400
        await refund_service.process_owned_refund(oid, 100.0, "r", caller_user_id="u_money")
        with pytest.raises(HTTPException):
            await refund_service.process_owned_refund(oid, 1.0, "r", caller_user_id="u_money")
    assert gw.await_count == 2
    assert gw.await_args_list[0].kwargs["payment_id"] == "pay_rf1"


async def test_mandate_task_requires_real_payment_and_raises_on_gateway_failure():
    from core.tasks import process_agentic_commerce_mandate as task
    data = {"user_id": "u_mt", "product_id": "p1", "price_inr": 100.0, "discount": 0.0}
    with patch("services.transaction_gating.transaction_gating.record_completed_transaction"):
        res = await task.func(f"ord_mt_{uuid.uuid4().hex[:6]}", data, "idem1")
        assert res["status"] == "mandate_failed" and "payment id" in res["error"]
        data["razorpay_payment_id"] = "pay_mt1"
        with patch("services.transaction_gating.transaction_gating.evaluate_checkout_intent", return_value={"approved": True}), \
             patch("services.payment_provider.payment_provider.capture_payment_async",
                   AsyncMock(side_effect=HTTPException(status_code=502, detail="down"))):
            with pytest.raises(HTTPException):
                await task.func(f"ord_mt_{uuid.uuid4().hex[:6]}", data, "idem2")


def test_signing_secret_has_no_hardcoded_fallback():
    from core.security import require_signing_secret
    from core.config import settings
    with patch.object(settings, "jwt_secret_key", ""):
        with pytest.raises(HTTPException) as exc:
            require_signing_secret()
    assert exc.value.status_code == 503


# ── API-key auth: no built-in keys, role separation ──

def _ident(key, env):
    from core.security import identity_for_api_key
    with patch.dict("os.environ", env, clear=False):
        return identity_for_api_key(key)


def test_old_hardcoded_keys_are_rejected_outside_test_env():
    env = {"ENVIRONMENT": "production", "API_KEY": "", "MERCHANT_API_KEY": ""}
    for k in ("rzp_agentic_demo_key", "rzp_agentic_live_key", "agentic_commerce_secret_key", "test_key"):
        assert _ident(k, env) is None


def test_storefront_key_is_never_admin_and_merchant_key_is_admin():
    env = {"ENVIRONMENT": "production", "API_KEY": "store-key-123", "MERCHANT_API_KEY": "merchant-key-456"}
    assert _ident("store-key-123", env).role == "shopper"
    assert _ident("merchant-key-456", env).role == "merchant_admin"
    assert _ident("merchant-key-45", env) is None
    assert _ident("", env) is None


def test_development_env_does_not_grant_admin_to_any_key():
    env = {"ENVIRONMENT": "development", "API_KEY": "", "MERCHANT_API_KEY": ""}
    assert _ident("anything", env) is None


# ── findings 13-16 ──

def test_loyalty_cache_is_bounded_and_expires():
    import agents.swarm as sw
    sw._LOYALTY_CACHE.clear()
    for i in range(sw._LOYALTY_CACHE_MAX + 50):
        sw._loyalty_cache_put(f"u{i}", ("BRONZE", 0.0, 0.0, 0))
    assert len(sw._LOYALTY_CACHE) == sw._LOYALTY_CACHE_MAX
    assert sw._loyalty_cache_get("u0") is None
    sw._loyalty_cache_put("fresh", ("GOLD", 0.05, 20000.0, 6))
    with patch("agents.swarm.time.monotonic", return_value=sw._LOYALTY_CACHE["fresh"][0] + sw._LOYALTY_TTL_S + 1):
        assert sw._loyalty_cache_get("fresh") is None
    sw._LOYALTY_CACHE.clear()


async def test_loyalty_counts_only_collected_orders_and_does_not_cache_failures():
    import agents.swarm as sw
    sw._LOYALTY_CACHE.clear()
    uid = f"u_loy_{uuid.uuid4().hex[:6]}"
    async with AsyncSessionLocal() as db:
        for i, (st, dl) in enumerate([("PAID", "DELIVERED"), ("PAID", "DELIVERED"), ("PENDING_PAYMENT", "PENDING_PAYMENT"),
                                      ("ROLLED_BACK", "ROLLED_BACK"), ("ABORTED_COMPENSATED", "ABORTED")]):
            db.add(OrderRecord(order_id=f"ord_loy_{uid}_{i}", user_id=uid, product_id="p", amount_inr=3000.0, status=st, delivery_status=dl))
        await db.commit()
    tier, _, ltv, count = await sw.acompute_user_loyalty(uid)
    assert (count, ltv, tier) == (2, 6000.0, "SILVER")
    sw._LOYALTY_CACHE.clear()
    with patch("database.models.AsyncSessionLocal", side_effect=RuntimeError("db down")):
        assert (await sw.acompute_user_loyalty(uid))[0] == "BRONZE"
    assert uid not in sw._LOYALTY_CACHE


async def test_a2a_unknown_agent_is_an_error_not_a_reroute():
    from agents.swarm import route_a2a_message
    res = await route_a2a_message("does_not_exist", "propose_price", {})
    assert res == {"error": "Agent does_not_exist not found"}
    res = await route_a2a_message("gating", "propose_price", {})
    assert "does not expose" in res["error"]
    res = await route_a2a_message("orchestrator", "anything", {})
    assert "not found" in res["error"]


async def test_negotiator_refuses_a_session_owned_by_someone_else():
    from agents.swarm import NegotiatorAgent
    from core.a2a import NegotiationState
    state = NegotiationState(session_id="s_foreign", buyer_id="victim_user", product_id="p1")
    save = AsyncMock()
    with patch("agents.swarm.aget_negotiation_state", AsyncMock(return_value=state)), \
         patch("agents.swarm.asave_negotiation_state", save):
        res = await NegotiatorAgent().handle_propose_price({"session_id": "s_foreign", "user_id": "attacker", "price": 100.0})
    assert res == {"error": "session_not_owned", "accepted": False}
    save.assert_not_awaited()


async def test_refund_endpoint_is_merchant_only_and_links_the_adjudication():
    from services.refund_service import refund_service
    from core.security import require_merchant_admin, AuthenticatedIdentity
    shopper = AuthenticatedIdentity(sub="s1", user_id="s1", email="s@x.test", role="shopper")
    with pytest.raises(HTTPException) as exc:
        await require_merchant_admin(shopper)
    assert exc.value.status_code == 403
    oid = f"ord_adj_{uuid.uuid4().hex[:8]}"
    await _seed_order(oid, status="PAID", pay_id="pay_adj1")
    with patch("services.payment_provider.payment_provider.issue_refund_async", AsyncMock(return_value={"id": "rfnd_a"})):
        with pytest.raises(HTTPException) as exc:
            await refund_service.process_owned_refund(oid, 10.0, "r", caller_user_id="admin", is_admin=True, adjudication_audit_id="nope")
        assert exc.value.status_code == 400
        await refund_service.process_owned_refund(oid, 10.0, "r", caller_user_id="admin", is_admin=True)
    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(AuditRecord).where(AuditRecord.order_id == oid, AuditRecord.action_executed == "REFUND"))).scalars().first()
    assert row.decision == "MERCHANT_REFUND_ISSUED"
