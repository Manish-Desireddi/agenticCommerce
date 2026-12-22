"""Negotiation guardrails: all pricing math in the negotiation path.

  * The reservation floor is derived from real per-SKU unit cost (public.product_costs). With no cost
    row the floor is unavailable and the LIST PRICE IS HELD (fail-closed). No category ratio guesses.
  * `price_deal` decides the deal (price, volume step-up, tranche split, alternative SKU) in code, so a
    busy or slow free model can never block or skew a price; the model only writes the reply.
  * `bound_deal` still clamps any model-proposed deal (kept for callers that let a model propose numbers):
    every number is clamped by code. Prices can never go below the floor or above
    list, quantity is the buyer's, alternatives must come from the retrieved candidate list and are
    priced by the catalog, tranche splits respect the INR 40,000 settlement ceiling.
  * `confidential_figures_in` is the output gate that keeps the floor/cost out of customer text.
No I/O, no LLM, no clock.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

MIN_MARGIN = 0.08
LIST_PRICE_FLOOR_CAP = 0.92
TRANCHE_TOTAL_CAP_INR = 40000.0
TRANCHE_DAYS = (0, 15, 30)
SCARCE_STOCK_MAX = 3
MAX_NEGOTIATION_ROUNDS = 5

_TIER_LTV_FACTOR = {"PLATINUM": 0.94, "GOLD": 0.96, "SILVER": 0.98}
_CONFIDENTIAL_WORDS = re.compile(
    r"\b(?:floor|margin|cogs|cost price|reservation|unit cost|wholesale cost|our cost)\b", re.IGNORECASE
)
_NUMBER_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_QUOTED_AMOUNT_RE = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)


@dataclass(frozen=True)
class ReservationFloor:
    available: bool
    reservation_price_inr: float
    unit_cost_inr: Optional[float]
    max_discount_pct: float
    hold_reason: Optional[str] = None


def derive_reservation(
    *,
    list_price: float,
    unit_cost: Optional[float],
    velocity: str = "normal",
    stock_depth: int = 15,
    tier: str = "BRONZE",
    is_perishable: bool = False,
) -> ReservationFloor:
    """Floor = clamp(cost x (1 + min margin) x velocity x loyalty, cost .. 92% of list), never above list.
    Missing/non-positive cost, perishables and scarce stock hold the list price."""
    list_price = max(0.0, float(list_price))

    def hold(reason: str, cost: Optional[float] = None) -> ReservationFloor:
        return ReservationFloor(False, round(list_price, 2), cost, 0.0, reason)

    if is_perishable:
        return hold("PERISHABLE", unit_cost if unit_cost and unit_cost > 0 else None)
    if stock_depth <= SCARCE_STOCK_MAX:
        return hold("SCARCE", unit_cost if unit_cost and unit_cost > 0 else None)
    if unit_cost is None or float(unit_cost) <= 0:
        return hold("FLOOR_UNAVAILABLE")

    cost = float(unit_cost)
    velocity_factor = 1.05 if velocity == "high" else (0.95 if stock_depth > 30 else 1.0)
    ltv_factor = _TIER_LTV_FACTOR.get(str(tier).upper(), 1.0)
    computed = round(cost * (1.0 + MIN_MARGIN) * velocity_factor * ltv_factor, 2)
    reservation = max(cost, min(round(list_price * LIST_PRICE_FLOOR_CAP, 2), computed))
    reservation = round(min(list_price, reservation), 2)
    if reservation >= list_price:
        return ReservationFloor(False, round(list_price, 2), cost, 0.0, "NO_MARGIN")
    return ReservationFloor(
        True,
        reservation,
        cost,
        round((list_price - reservation) / list_price * 100.0, 1) if list_price > 0 else 0.0,
        None,
    )


# ── LLM proposal schema ─────────────────────────────────────────────────────

class DealOffer(BaseModel):
    kind: Literal["UNIT_DISCOUNT", "VOLUME_STEP_UP", "TRANCHE_SPLIT", "ALTERNATIVE_SKU"]
    unit_price_inr: float = Field(gt=0)
    quantity: int = Field(ge=1, le=500)
    tranche_count: int = Field(default=1, ge=1, le=3)
    alt_product_id: Optional[str] = None
    rationale: str = Field(default="", max_length=300)


class DealProposal(BaseModel):
    accepted: bool
    unit_price_inr: float = Field(gt=0)
    quantity: int = Field(ge=1, le=500)
    customer_message: str = Field(min_length=20, max_length=500)
    offers: List[DealOffer] = Field(default_factory=list, max_length=4)


@dataclass(frozen=True)
class DealContext:
    list_price_inr: float
    floor: ReservationFloor
    requested_quantity: int
    stock_quantity: int
    buyer_offer_inr: Optional[float]
    alternatives: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class BoundedDeal:
    accepted: bool
    unit_price_inr: float
    quantity: int
    offers: List[Dict[str, Any]] = field(default_factory=list)
    overrides: List[str] = field(default_factory=list)
    message: str = ""


def _r(v: float) -> float:
    return round(float(v), 2)


def _tranche_schedule(total: float, n: int) -> List[Dict[str, Any]]:
    each = _r(total / n)
    amounts = [each] * (n - 1)
    amounts.append(_r(total - sum(amounts)))
    labels = ["Immediate", "Day 15", "Day 30"]
    return [
        {"tranche": i + 1, "label": f"Milestone {i + 1} ({labels[i]})", "amount_inr": a, "day": TRANCHE_DAYS[i]}
        for i, a in enumerate(amounts)
    ]


def bound_deal(proposal: DealProposal, ctx: DealContext) -> BoundedDeal:
    """Clamp an LLM deal proposal with code. Never raises a price above list or lowers it below floor."""
    floor = ctx.floor
    list_p = float(ctx.list_price_inr)
    qty = int(ctx.requested_quantity)
    overrides: List[str] = []

    if floor.hold_reason:
        overrides.append(floor.hold_reason)
        return BoundedDeal(False, _r(list_p), qty, [], overrides, proposal.customer_message)

    lo = floor.reservation_price_inr
    buyer = ctx.buyer_offer_inr
    price = min(float(proposal.unit_price_inr), list_p)
    if price < lo:
        price = lo
        overrides.append("UNIT_PRICE_RAISED_TO_FLOOR")
    buyer_ok = buyer is not None and buyer >= lo
    if buyer_ok and price < buyer:
        price = min(float(buyer), list_p)
        overrides.append("LIFTED_TO_BUYER_OFFER")
    price = _r(price)
    accepted = bool(buyer_ok and price <= float(buyer) + 0.005)

    offers: List[Dict[str, Any]] = []
    seen = set()
    for o in proposal.offers:
        if o.kind in seen:
            continue
        if o.kind == "UNIT_DISCOUNT":
            unit = _r(max(lo, min(o.unit_price_inr, list_p)))
            offers.append({"kind": o.kind, "unit_price_inr": unit, "quantity": qty, "rationale": o.rationale})
        elif o.kind == "VOLUME_STEP_UP":
            if o.quantity <= qty or o.quantity > ctx.stock_quantity:
                overrides.append("STEP_UP_QTY_INVALID")
                continue
            unit = _r(max(lo, min(o.unit_price_inr, price)))
            offers.append({
                "kind": o.kind,
                "unit_price_inr": unit,
                "quantity": o.quantity,
                "total_inr": _r(unit * o.quantity),
                "total_savings_inr": _r((list_p - unit) * o.quantity),
                "discount_pct": round((list_p - unit) / list_p * 100.0, 1) if list_p > 0 else 0.0,
                "rationale": o.rationale,
            })
        elif o.kind == "TRANCHE_SPLIT":
            n = min(3, max(2, o.tranche_count))
            t_qty = o.quantity if qty <= o.quantity <= ctx.stock_quantity else qty
            unit = _r(max(lo, min(o.unit_price_inr, price)))
            total = _r(unit * t_qty)
            if total > TRANCHE_TOTAL_CAP_INR:
                overrides.append("TRANCHE_OVER_CAP")
                continue
            offers.append({
                "kind": o.kind,
                "unit_price_inr": unit,
                "quantity": t_qty,
                "total_inr": total,
                "tranche_count": n,
                "tranche_schedule": _tranche_schedule(total, n),
                "rationale": o.rationale,
            })
        elif o.kind == "ALTERNATIVE_SKU":
            alt = next((a for a in ctx.alternatives if str(a.get("id")) == str(o.alt_product_id)), None)
            if alt is None:
                overrides.append("ALT_SKU_NOT_IN_CATALOG_CANDIDATES")
                continue
            alt_price = _r(float(alt.get("price_inr") or 0.0))
            limit = float(buyer) if buyer is not None else price
            if alt_price <= 0 or alt_price > limit:
                overrides.append("ALT_SKU_OVER_BUDGET")
                continue
            offers.append({
                "kind": o.kind,
                "product_id": str(alt.get("id")),
                "title": str(alt.get("title") or ""),
                "unit_price_inr": alt_price,
                "quantity": qty,
                "rationale": o.rationale,
            })
        else:  # pragma: no cover - Literal guards this
            continue
        seen.add(o.kind)

    return BoundedDeal(accepted, price, qty, offers, overrides, proposal.customer_message)


def confidential_figures_in(text: str, secrets: List[Optional[float]], allowed: List[float]) -> List[str]:
    """Return reasons the text leaks confidential figures; empty list means clean.
    A number equal to a secret is permitted only when it equals a price we are actually quoting."""
    reasons: List[str] = []
    live_secrets = [float(s) for s in secrets if s is not None]
    for raw in _NUMBER_RE.findall(text or ""):
        try:
            n = float(raw.replace(",", ""))
        except ValueError:
            continue
        if any(abs(n - s) < 0.5 for s in live_secrets) and not any(abs(n - a) < 0.5 for a in allowed):
            reasons.append(f"CONFIDENTIAL_FIGURE:{raw}")
    if _CONFIDENTIAL_WORDS.search(text or ""):
        reasons.append("CONFIDENTIAL_TERM")
    return reasons


def render_deal_message(unit_price: float, qty: int, list_price: float, accepted: bool) -> str:
    """Deterministic customer message quoting only prices we actually offer (no floor, cost or margin)."""
    price = _r(unit_price)
    if accepted:
        total_txt = f" (₹{price * qty:,.2f} for {qty} units)" if qty > 1 else ""
        return f"Good news, we can accept your offer of ₹{price:,.2f} per unit{total_txt}."
    savings = _r((list_price - price) * qty)
    if qty > 1:
        total_txt = f" (₹{price * qty:,.2f} for {qty} units, saving you ₹{savings:,.2f})"
    else:
        total_txt = f", saving you ₹{savings:,.2f}"
    return f"Thank you for your offer. The best price we can offer today is ₹{price:,.2f} per unit{total_txt}."


ROUND_CONCESSION = {1: 0.5, 2: 0.7}
MAX_CONCESSION = 0.85


def anchored_counter(ctx: DealContext, round_no: int = 1) -> BoundedDeal:
    """Deterministic, floor-anchored counter.
    Concedes 50% / 70% / 85% of the gap between list and floor over rounds 1 / 2 / 3+, and accepts an offer only
    at or above this round's counter. The deepest price stays above the floor, so neither repeated counters nor
    probing with accept/reject offers can reveal the floor."""
    list_p = float(ctx.list_price_inr)
    qty = int(ctx.requested_quantity)
    floor = ctx.floor
    if floor.hold_reason:
        return BoundedDeal(
            False, _r(list_p), qty, [], [floor.hold_reason],
            f"This item isn't open to price negotiation right now, so the listed price of ₹{list_p:,.2f} per unit applies.",
        )
    lo = floor.reservation_price_inr
    fraction = ROUND_CONCESSION.get(int(round_no), MAX_CONCESSION)
    counter = _r(max(lo, min(list_p, list_p - (list_p - lo) * fraction)))
    buyer = ctx.buyer_offer_inr
    if buyer is not None and buyer >= counter - 0.005:
        price = _r(min(float(buyer), list_p))
        return BoundedDeal(True, price, qty, [], [], render_deal_message(price, qty, list_p, True))
    return BoundedDeal(False, counter, qty, [], [], render_deal_message(counter, qty, list_p, False))


STEP_UP_CONCESSION = 0.5


def quoted_amounts_in(text: str) -> List[float]:
    """Rupee amounts a message quotes (numbers right after the rupee sign, Rs or INR)."""
    found: List[float] = []
    for raw in _QUOTED_AMOUNT_RE.findall(text or ""):
        try:
            found.append(float(raw.replace(",", "")))
        except ValueError:
            continue
    return found


def price_deal(ctx: DealContext, round_no: int = 1) -> BoundedDeal:
    """The whole deal, decided in code: the anchored counter plus the extra options that fit this buyer.
    No option goes below the floor or above list; the step-up never exceeds stock."""
    base = anchored_counter(ctx, round_no)
    if ctx.floor.hold_reason:
        return base
    lo = ctx.floor.reservation_price_inr
    list_p = float(ctx.list_price_inr)
    price = base.unit_price_inr
    qty = base.quantity
    offers: List[Dict[str, Any]] = []

    step_qty = min(int(ctx.stock_quantity), max(qty + 1, qty * 2))
    step_unit = _r(max(lo, price - (price - lo) * STEP_UP_CONCESSION))
    if step_qty > qty and step_unit <= price - 1.0:
        offers.append({
            "kind": "VOLUME_STEP_UP",
            "unit_price_inr": step_unit,
            "quantity": step_qty,
            "total_inr": _r(step_unit * step_qty),
            "total_savings_inr": _r((list_p - step_unit) * step_qty),
            "discount_pct": round((list_p - step_unit) / list_p * 100.0, 1) if list_p > 0 else 0.0,
            "rationale": "Lower unit price for a larger order.",
        })

    split = tranche_offer(price, qty)
    if split:
        split["rationale"] = "Same price, paid in interest-free parts."
        offers.append(split)

    budget = float(ctx.buyer_offer_inr) if ctx.buyer_offer_inr is not None else price
    in_budget = [a for a in ctx.alternatives if 0 < float(a.get("price_inr") or 0.0) <= budget]
    if not base.accepted and in_budget:
        alt = max(in_budget, key=lambda a: float(a.get("price_inr") or 0.0))
        offers.append({
            "kind": "ALTERNATIVE_SKU",
            "product_id": str(alt.get("id")),
            "title": str(alt.get("title") or ""),
            "unit_price_inr": _r(float(alt.get("price_inr") or 0.0)),
            "quantity": qty,
            "rationale": "A similar item within the buyer's budget.",
        })
    return BoundedDeal(base.accepted, price, qty, offers, list(base.overrides), base.message)


def tranche_offer(unit_price: float, quantity: int, tranche_count: int = 3) -> Optional[Dict[str, Any]]:
    """Deterministic interest-free milestone split, or None when the total exceeds the INR 40,000 ceiling."""
    total = _r(unit_price * quantity)
    if total <= 0 or total > TRANCHE_TOTAL_CAP_INR:
        return None
    n = min(3, max(2, tranche_count))
    return {
        "kind": "TRANCHE_SPLIT",
        "unit_price_inr": _r(unit_price),
        "quantity": quantity,
        "total_inr": total,
        "tranche_count": n,
        "tranche_schedule": _tranche_schedule(total, n),
    }
