"""POST /commerce/negotiate end to end: cost-derived floor, LLM-crafted deals bounded by code,
confidential figures kept out of customer responses, fail-closed behavior, admin cost loading."""
import asyncio
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.security import create_access_token  # noqa: E402
from main import app  # noqa: E402

import agents.deal_negotiator as dn  # noqa: E402

client = TestClient(app)

LIST_PRICE = 33008.75  # prod_ele_1000
PID = "prod_ele_1000"
MSG = "Thanks for reaching out about the team rollout. Here is the best price we can offer you today."


def _headers(role="shopper", sub="test_shopper_neg"):
    token = create_access_token({"sub": sub, "role": role, "tier": "standard"})
    return {"Authorization": f"Bearer {token}"}


class _Resp:
    def __init__(self, content):
        self.content = content
        self.model_profile = "scripted"


class ScriptedLLM:
    def __init__(self, scripted):
        self.scripted = list(scripted)
        self.calls = []

    async def generate(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        item = self.scripted.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return await item()
        return _Resp(item)


class _Normal:
    def get_active_tier(self, user_id=None):
        from core.cost_killswitch import DegradationTier
        return DegradationTier.TIER_0_NORMAL


def _install(monkeypatch, scripted, timeout_s=1.8):
    llm = ScriptedLLM(scripted)
    monkeypatch.setattr(dn, "_default", dn.DealNegotiator(llm=llm, killswitch=_Normal(), timeout_s=timeout_s))
    return llm


def _proposal(price, accepted=False, offers=None, message=MSG):
    return json.dumps({
        "accepted": accepted, "unit_price_inr": price, "quantity": 1,
        "customer_message": message, "offers": offers or [],
    })


def _admin_floor(offer):
    """Reservation floor as seen by a merchant admin (full swarm trace)."""
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": offer}, headers=_headers("merchant_admin", "adm_neg"))
    assert res.status_code == 200, res.text
    return float(res.json()["swarm_trace"]["margin_optimizer"]["reservation_price_inr"])


@pytest.fixture
def costed(seed_product_costs):
    seed_product_costs({PID: 24000.0})


def test_llm_counter_is_bounded_and_floor_never_reaches_customer(monkeypatch, costed):
    _install(monkeypatch, [RuntimeError("warm-up for admin call"), _proposal(30000.0, accepted=True)])
    floor = _admin_floor(30000.0)
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": 30000.0}, headers=_headers())
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["accepted"] is True and data["decision"] == "ACCEPTED"
    assert data["proposed_price"] == 30000.0
    assert data["reasoning"] == MSG
    body = json.dumps(data)
    for secret in (f"{floor:.2f}", f"{floor:,.2f}", "24000"):
        assert secret not in body, f"confidential figure {secret} leaked to customer response"
    assert "reservation" not in body and "cogs" not in body.lower()
    assert set(data["swarm_trace"]) == {"negotiator"}


def test_llm_price_below_floor_is_clamped_in_the_live_response(monkeypatch, costed):
    _install(monkeypatch, [RuntimeError("admin"), _proposal(100.0)])
    floor = _admin_floor(28000.0)
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": 20000.0}, headers=_headers())
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["proposed_price"] >= floor
    assert data["accepted"] is False
    assert data["total_bundle_price_inr"] == round(data["proposed_price"] * data["quantity"], 2)


def test_sku_without_cost_row_holds_list_price_and_never_calls_llm(monkeypatch):
    llm = _install(monkeypatch, [_proposal(100.0)])
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": "prod_ele_1918", "unit_offer": 80000.0}, headers=_headers())
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["proposed_price"] == 108990.0
    assert data["accepted"] is False and data["decision"] == "COUNTER_OFFER"
    assert llm.calls == []
    assert data["total_savings_inr"] == 0.0


def test_llm_timeout_fails_closed_at_list_price(monkeypatch, costed):
    async def slow():
        await asyncio.sleep(1)
        return _Resp(_proposal(30000.0))

    _install(monkeypatch, [RuntimeError("admin"), slow], timeout_s=0.05)
    floor = _admin_floor(25000.0)
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": 20000.0}, headers=_headers())
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["proposed_price"] == LIST_PRICE
    assert data["accepted"] is False
    assert data["total_savings_inr"] == 0.0


def test_llm_offers_become_customer_cards_with_bounded_numbers(monkeypatch, costed):
    offers = [
        {"kind": "VOLUME_STEP_UP", "unit_price_inr": 100.0, "quantity": 5},
        {"kind": "TRANCHE_SPLIT", "unit_price_inr": 29000.0, "quantity": 1, "tranche_count": 3},
    ]
    _install(monkeypatch, [RuntimeError("admin"), _proposal(29500.0, offers=offers)])
    floor = _admin_floor(20000.0)
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": 20000.0}, headers=_headers())
    assert res.status_code == 200, res.text
    cards = {c["type"]: c for c in res.json()["alternative_solutions"]}
    assert cards["VOLUME_STEP_UP"]["unit_price_inr"] >= floor
    assert cards["VOLUME_STEP_UP"]["quantity"] == 5
    sched = cards["TRANCHE_SPLIT"]["tranche_schedule"]
    assert len(sched) == 3
    assert round(sum(t["amount_inr"] for t in sched), 2) <= 40000.0


def test_attempt_cap_blocks_floor_extraction_by_repeated_offers(monkeypatch, costed):
    _install(monkeypatch, [_proposal(30000.0)])
    counts = {}

    class _Pipe:
        def __init__(self):
            self.ops = []

        def incr(self, key):
            self.ops.append(("incr", key))

        def expire(self, key, ttl):
            self.ops.append(("expire", key))

        async def execute(self):
            out = []
            for op, key in self.ops:
                if op == "incr":
                    counts[key] = counts.get(key, 0) + 1
                    out.append(counts[key])
                else:
                    out.append(True)
            return out

    class _Redis:
        def pipeline(self):
            return _Pipe()

    async def fake_redis():
        return _Redis()

    import core.redis_client as rc
    from core.config import settings
    monkeypatch.setattr(settings, "environment", "production")  # the cap is bypassed only in the test environment
    monkeypatch.setattr(rc, "get_async_redis_client", fake_redis)
    key = "neg_attempts:test_shopper_neg:" + PID
    counts[key] = 12  # 12 attempts already used this hour
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": 20000.0}, headers=_headers())
    assert res.status_code == 429
    assert counts[key] == 13


def test_attempt_cap_fails_closed_when_redis_is_unreachable_outside_tests(monkeypatch, costed):
    _install(monkeypatch, [_proposal(30000.0)])

    async def no_redis():
        return None

    import core.redis_client as rc
    from core.config import settings
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(rc, "get_async_redis_client", no_redis)
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": 20000.0}, headers=_headers())
    assert res.status_code == 503


def test_internal_failure_is_503_not_a_signed_lease_at_an_invented_floor(monkeypatch, costed):
    _install(monkeypatch, [_proposal(30000.0)])
    import agents.swarm as swarm

    async def boom(self, params):
        raise RuntimeError("redis down")

    monkeypatch.setattr(swarm.MarginOptimizerAgent, "handle_reserve_floor", boom)
    res = client.post("/api/v1/commerce/negotiate", json={"product_id": PID, "unit_offer": 20000.0}, headers=_headers())
    assert res.status_code == 503
    assert "lease_id" not in res.json() and "deal_token" not in res.json()


# ── admin cost loading ──────────────────────────────────────────────────────

def test_cost_load_requires_merchant_admin():
    res = client.put("/api/v1/commerce/admin/product-costs", json={"costs": [{"product_id": PID, "cost_inr": 24000.0}]}, headers=_headers())
    assert res.status_code == 403


def test_cost_load_validates_and_enables_negotiation(monkeypatch, seed_product_costs):
    seed_product_costs({})  # registers cleanup fixture state
    admin = _headers("merchant_admin", "adm_neg")
    url = "/api/v1/commerce/admin/product-costs"
    assert client.put(url, json={"costs": [{"product_id": "prod_nope", "cost_inr": 10.0}]}, headers=admin).status_code == 404
    assert client.put(url, json={"costs": [{"product_id": PID, "cost_inr": LIST_PRICE * 2}]}, headers=admin).status_code == 422
    assert client.put(url, json={"costs": [{"product_id": PID, "cost_inr": 0}]}, headers=admin).status_code == 422
    dup = {"costs": [{"product_id": PID, "cost_inr": 24000.0}, {"product_id": PID, "cost_inr": 25000.0}]}
    assert client.put(url, json=dup, headers=admin).status_code == 422
    ok = client.put(url, json={"costs": [{"product_id": PID, "cost_inr": 24000.0}]}, headers=admin)
    try:
        assert ok.status_code == 200, ok.text
        assert ok.json()["updated"][PID] in ("created", "updated")
        _install(monkeypatch, [RuntimeError("x")])
        floor = _admin_floor(30000.0)
        assert 24000.0 <= floor < LIST_PRICE
    finally:
        from database.models import SessionLocal, ProductCostRecord
        with SessionLocal() as db:
            rec = db.get(ProductCostRecord, PID)
            if rec is not None:
                db.delete(rec)
            db.commit()
