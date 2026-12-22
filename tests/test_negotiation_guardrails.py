"""Pure-code negotiation guardrails: reservation floor, deal bounding, confidential-figure gate.

Phase 38 / D2-D3: deterministic math is used ONLY for the reservation floor and for bounding LLM
deal proposals. The floor requires real unit cost; with no cost data the list price is held.
"""
import os
import sys

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.negotiation_guardrails import (  # noqa: E402
    TRANCHE_TOTAL_CAP_INR,
    DealContext,
    DealOffer,
    DealProposal,
    anchored_counter,
    bound_deal,
    confidential_figures_in,
    derive_reservation,
)


def _floor(list_price=10000.0, cost=7000.0, **kw):
    return derive_reservation(list_price=list_price, unit_cost=cost, **kw)


def _ctx(list_price=10000.0, cost=7000.0, qty=1, offer=9000.0, stock=40, alternatives=None, **kw):
    return DealContext(
        list_price_inr=list_price,
        floor=_floor(list_price, cost, stock_depth=stock, **kw),
        requested_quantity=qty,
        stock_quantity=stock,
        buyer_offer_inr=offer,
        alternatives=alternatives or [],
    )


MSG = "Thanks for your interest. Here is the best price we can offer you today on this item."


def _proposal(**over):
    base = dict(accepted=False, unit_price_inr=9500.0, quantity=1, customer_message=MSG, offers=[])
    base.update(over)
    return DealProposal(**base)


# ── derive_reservation ──────────────────────────────────────────────────────

def test_no_unit_cost_holds_list_price_fail_closed():
    f = derive_reservation(list_price=10000.0, unit_cost=None)
    assert f.available is False
    assert f.reservation_price_inr == 10000.0
    assert f.max_discount_pct == 0.0
    assert f.hold_reason == "FLOOR_UNAVAILABLE"
    assert f.unit_cost_inr is None


@pytest.mark.parametrize("cost", [0.0, -5.0])
def test_non_positive_cost_is_treated_as_missing(cost):
    assert derive_reservation(list_price=1000.0, unit_cost=cost).hold_reason == "FLOOR_UNAVAILABLE"


def test_floor_is_cost_plus_margin_and_never_below_cost():
    f = _floor(list_price=10000.0, cost=7000.0)
    assert f.available is True
    assert f.reservation_price_inr >= 7000.0
    assert f.reservation_price_inr <= 9200.0          # <= 92% of list
    assert 0.0 < f.max_discount_pct <= 30.0


def test_cost_above_list_price_clamps_to_list_no_discount():
    f = derive_reservation(list_price=1000.0, unit_cost=1500.0)
    assert f.reservation_price_inr == 1000.0
    assert f.max_discount_pct == 0.0


def test_perishable_and_scarce_always_hold_list_price():
    assert _floor(is_perishable=True).hold_reason == "PERISHABLE"
    assert _floor(is_perishable=True).reservation_price_inr == 10000.0
    scarce = _ctx(stock=2).floor
    assert scarce.hold_reason == "SCARCE" and scarce.reservation_price_inr == 10000.0


def test_high_velocity_and_loyalty_move_the_floor_in_documented_directions():
    base = _floor().reservation_price_inr
    assert _floor(velocity="high").reservation_price_inr >= base
    assert _floor(tier="PLATINUM").reservation_price_inr <= base


# ── bound_deal ──────────────────────────────────────────────────────────────

def test_unit_price_is_raised_to_floor_never_below():
    ctx = _ctx(offer=5000.0)
    out = bound_deal(_proposal(unit_price_inr=100.0), ctx)
    assert out.unit_price_inr >= ctx.floor.reservation_price_inr
    assert "UNIT_PRICE_RAISED_TO_FLOOR" in out.overrides
    assert out.accepted is False


def test_unit_price_never_exceeds_list():
    out = bound_deal(_proposal(unit_price_inr=99999.0), _ctx())
    assert out.unit_price_inr <= 10000.0


def test_offer_at_or_above_floor_is_never_countered_above_it_when_llm_accepts():
    ctx = _ctx(offer=9000.0)
    out = bound_deal(_proposal(accepted=True, unit_price_inr=9400.0), ctx)
    # accepting means taking the buyer's number, not a hidden higher price
    assert out.accepted is False or out.unit_price_inr == 9000.0


def test_llm_counter_below_buyer_offer_is_lifted_to_buyer_offer_and_accepted():
    ctx = _ctx(offer=9000.0)
    out = bound_deal(_proposal(unit_price_inr=8500.0), ctx)
    assert out.unit_price_inr == 9000.0
    assert out.accepted is True


def test_offer_below_floor_can_never_be_accepted():
    ctx = _ctx(offer=1.0, cost=9000.0)
    out = bound_deal(_proposal(accepted=True, unit_price_inr=1.0), ctx)
    assert out.accepted is False
    assert out.unit_price_inr >= ctx.floor.reservation_price_inr


def test_held_sku_forces_list_price_and_drops_all_offers():
    ctx = DealContext(10000.0, derive_reservation(list_price=10000.0, unit_cost=None), 1, 40, 9000.0, [])
    out = bound_deal(
        _proposal(unit_price_inr=5000.0, offers=[DealOffer(kind="UNIT_DISCOUNT", unit_price_inr=5000.0, quantity=1)]),
        ctx,
    )
    assert out.unit_price_inr == 10000.0
    assert out.accepted is False
    assert out.offers == []
    assert "FLOOR_UNAVAILABLE" in out.overrides


def test_quantity_is_the_requested_quantity_not_llm_chosen():
    out = bound_deal(_proposal(quantity=500), _ctx(qty=3))
    assert out.quantity == 3


def test_volume_step_up_must_raise_quantity_and_not_exceed_stock_or_main_price():
    ctx = _ctx(qty=2, stock=10, offer=9500.0)
    offers = [
        DealOffer(kind="VOLUME_STEP_UP", unit_price_inr=9900.0, quantity=5),     # price > main => clamped to main
        DealOffer(kind="VOLUME_STEP_UP", unit_price_inr=8000.0, quantity=1),     # qty not above request => dropped
        DealOffer(kind="VOLUME_STEP_UP", unit_price_inr=8000.0, quantity=99),    # over stock => dropped
    ]
    out = bound_deal(_proposal(unit_price_inr=9600.0, offers=offers), ctx)
    steps = [o for o in out.offers if o["kind"] == "VOLUME_STEP_UP"]
    assert len(steps) == 1
    assert steps[0]["quantity"] == 5
    assert steps[0]["unit_price_inr"] <= out.unit_price_inr
    assert steps[0]["unit_price_inr"] >= ctx.floor.reservation_price_inr


def test_step_up_price_cannot_go_below_floor():
    ctx = _ctx(qty=1, offer=9500.0)
    out = bound_deal(_proposal(unit_price_inr=9600.0, offers=[DealOffer(kind="VOLUME_STEP_UP", unit_price_inr=10.0, quantity=5)]), ctx)
    assert out.offers[0]["unit_price_inr"] >= ctx.floor.reservation_price_inr


def test_tranche_split_requires_two_or_three_tranches_and_total_under_cap():
    ctx = _ctx(list_price=10000.0, cost=7000.0, qty=2, offer=9500.0)
    ok = bound_deal(_proposal(unit_price_inr=9600.0, offers=[DealOffer(kind="TRANCHE_SPLIT", unit_price_inr=9600.0, quantity=2, tranche_count=3)]), ctx)
    assert [o["kind"] for o in ok.offers] == ["TRANCHE_SPLIT"]
    t = ok.offers[0]
    assert len(t["tranche_schedule"]) == 3
    assert round(sum(x["amount_inr"] for x in t["tranche_schedule"]), 2) == round(9600.0 * 2, 2) or t["total_inr"] <= TRANCHE_TOTAL_CAP_INR

    big = _ctx(list_price=30000.0, cost=20000.0, qty=2, offer=29000.0)
    over = bound_deal(_proposal(unit_price_inr=29500.0, offers=[DealOffer(kind="TRANCHE_SPLIT", unit_price_inr=29500.0, quantity=2, tranche_count=3)]), big)
    assert over.offers == []
    assert "TRANCHE_OVER_CAP" in over.overrides


def test_tranche_schedule_sums_exactly_to_total():
    ctx = _ctx(list_price=9999.0, cost=6000.0, qty=3, offer=9500.0)
    out = bound_deal(_proposal(unit_price_inr=9700.0, offers=[DealOffer(kind="TRANCHE_SPLIT", unit_price_inr=9700.0, quantity=3, tranche_count=3)]), ctx)
    t = out.offers[0]
    assert round(sum(x["amount_inr"] for x in t["tranche_schedule"]), 2) == t["total_inr"]


def test_alternative_sku_must_come_from_candidate_list_and_is_priced_by_catalog_not_llm():
    ctx = _ctx(alternatives=[{"id": "prod_alt_1", "title": "Alt Model", "price_inr": 8800.0}])
    good = bound_deal(_proposal(offers=[DealOffer(kind="ALTERNATIVE_SKU", unit_price_inr=1.0, quantity=1, alt_product_id="prod_alt_1")]), ctx)
    assert good.offers[0]["product_id"] == "prod_alt_1"
    assert good.offers[0]["unit_price_inr"] == 8800.0
    bad = bound_deal(_proposal(offers=[DealOffer(kind="ALTERNATIVE_SKU", unit_price_inr=1.0, quantity=1, alt_product_id="prod_made_up")]), ctx)
    assert bad.offers == []
    assert "ALT_SKU_NOT_IN_CATALOG_CANDIDATES" in bad.overrides


@pytest.mark.parametrize("payload", [
    {"unit_price_inr": 0.0},
    {"unit_price_inr": -10.0},
    {"quantity": 0},
    {"customer_message": "short"},
    {"offers": [{"kind": "FREE_LUNCH", "unit_price_inr": 1.0, "quantity": 1}]},
])
def test_proposal_schema_rejects_invalid(payload):
    with pytest.raises(ValidationError):
        _proposal(**payload)


# ── confidential figure gate (D3b) ──────────────────────────────────────────

def test_gate_flags_floor_or_cost_figures_in_customer_text():
    secrets = [8123.45, 7000.0]
    assert confidential_figures_in("Our lowest is ₹8,123.45 for you.", secrets, allowed=[9000.0])
    assert confidential_figures_in("Cost to us is Rs 7000.", secrets, allowed=[])
    assert confidential_figures_in("We cannot go below our margin floor.", secrets, allowed=[])


def test_gate_allows_figure_that_equals_a_quoted_offer_even_if_it_equals_floor():
    secrets = [9000.0]
    assert not confidential_figures_in("We can do ₹9,000.00 per unit.", secrets, allowed=[9000.0])


def test_gate_ignores_unrelated_numbers():
    assert not confidential_figures_in("This ships in 3 days with a 1 year warranty.", [8123.45], allowed=[9500.0])


# ── deterministic anchored fallback ─────────────────────────────────────────

def test_anchored_counter_accepts_offer_at_or_above_the_rounds_counter():
    ctx = _ctx(offer=9300.0)
    out = anchored_counter(ctx, round_no=1)
    assert out.accepted is True and out.unit_price_inr == 9300.0


def test_offer_between_floor_and_counter_is_countered_not_accepted():
    probe = _ctx(offer=1000.0)
    floor = probe.floor.reservation_price_inr
    counter = anchored_counter(probe, round_no=1).unit_price_inr
    ctx = _ctx(offer=round((floor + counter) / 2, 2))
    out = anchored_counter(ctx, round_no=1)
    assert out.accepted is False and out.unit_price_inr == counter


def test_anchored_counter_never_below_floor_and_concedes_by_round():
    ctx = _ctx(offer=1000.0)
    floor = ctx.floor.reservation_price_inr
    prices = [anchored_counter(ctx, round_no=r).unit_price_inr for r in (1, 2, 3)]
    assert all(p >= floor for p in prices)
    assert prices[0] > prices[1] > prices[2]
    # The deepest counter stays above the floor, so repeated offers never reveal it.
    assert prices[2] > floor
    assert anchored_counter(ctx, round_no=5).unit_price_inr == prices[2]


def test_accept_reject_probing_never_finds_an_accepted_price_at_the_floor():
    probe = _ctx(offer=1000.0)
    floor = probe.floor.reservation_price_inr
    for round_no in range(1, 6):
        lo, hi = floor, probe.list_price_inr
        for _ in range(30):
            mid = (lo + hi) / 2
            if anchored_counter(_ctx(offer=round(mid, 2)), round_no=round_no).accepted:
                hi = mid
            else:
                lo = mid
        assert hi > floor + 1.0


def test_anchored_counter_holds_list_when_floor_unavailable():
    ctx = DealContext(10000.0, derive_reservation(list_price=10000.0, unit_cost=None), 1, 40, 9000.0, [])
    out = anchored_counter(ctx, round_no=3)
    assert out.unit_price_inr == 10000.0 and out.accepted is False


def test_anchored_message_never_contains_floor_or_cost():
    ctx = _ctx(offer=1000.0)
    out = anchored_counter(ctx, round_no=1)
    secrets = [ctx.floor.reservation_price_inr, ctx.floor.unit_cost_inr]
    assert not confidential_figures_in(out.message, secrets, allowed=[out.unit_price_inr, out.unit_price_inr * out.quantity])
