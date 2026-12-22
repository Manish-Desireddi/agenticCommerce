"""Statutory firewall: pure-code bounds applied AFTER an LLM adjudication proposal.

Design contract (Phase 38 / D1):
  * The LLM proposes a remedy; this module disposes. It can only tighten a proposal
    (reduce amounts, flip to REJECTED or PENDING_REVIEW). It never raises a payout and never
    turns a rejection into an approval.
  * No I/O, no LLM, no clock: every rule is a deterministic function of (proposal, facts).
  * Money bounds: refund <= effective price (minus declared fees); store credit <= 110% of
    effective price. Effective price is resolved upstream as
    COALESCE(NULLIF(order.amount_inr, 0), order.list_price_inr, product.price_inr).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

STORE_CREDIT_CEILING_PCT = 110.0
MIN_CONFIDENCE = 0.50
FRAUD_REJECT_SCORE = 0.60
PERISHABLE_MAX_DAYS = 1
APPAREL_MAX_DAYS = 14
WARRANTY_MAX_DAYS = 365
# The longest windows any store policy gives for money back (pol_*: 30-day depreciated return) and for store credit
# (90-day credit policy). After them a defect is still covered by warranty, but with a repair or replacement.
REFUND_MAX_DAYS = 30
STORE_CREDIT_MAX_DAYS = 90

APPROVING_DECISIONS = frozenset({"APPROVED", "CONDITIONAL_OFFER"})
NON_MONETARY_REMEDIES = frozenset({"WARRANTY_REPAIR", "REPLACEMENT"})

_INVALID_INPUT_PREFIXES = ("Mandatory customer issue", "Security Alert", "Order ID not found")


class AdjudicationProposal(BaseModel):
    """Typed, schema-validated LLM output. Anything that fails validation is treated as no proposal."""

    decision: Literal["APPROVED", "CONDITIONAL_OFFER", "REJECTED", "PENDING_REVIEW"]
    remedy: Literal["REFUND", "STORE_CREDIT", "REFUND_OR_STORE_CREDIT", "REPLACEMENT", "WARRANTY_REPAIR", "NONE"]
    refund_amount_inr: float = Field(default=0.0, ge=0.0)
    store_credit_amount_inr: float = Field(default=0.0, ge=0.0)
    restocking_fee_inr: float = Field(default=0.0, ge=0.0)
    depreciation_inr: float = Field(default=0.0, ge=0.0)
    matched_policy_id: Optional[str] = None
    rationale: str = Field(min_length=1, max_length=600)
    confidence: float = Field(ge=0.0, le=1.0)


@dataclass(frozen=True)
class StatutoryFacts:
    days_since_delivery: int
    effective_price_inr: float
    is_perishable: bool = False
    is_apparel: bool = False
    fraud_flagged: bool = False
    fraud_score: float = 0.0
    already_settled: bool = False


@dataclass
class FirewallOutcome:
    decision: str
    refund_inr: float = 0.0
    store_credit_inr: float = 0.0
    restocking_fee_inr: float = 0.0
    depreciation_inr: float = 0.0
    rejection_reason: Optional[str] = None
    replacement_allowed: bool = False
    overrides: List[str] = field(default_factory=list)


def facts_from_baseline(baseline: Dict[str, Any]) -> StatutoryFacts:
    sf = baseline.get("statutory_facts") or {}
    return StatutoryFacts(
        days_since_delivery=int(baseline.get("days_since_delivery") or 0),
        effective_price_inr=float(baseline.get("original_price_inr") or 0.0),
        is_perishable=bool(sf.get("is_perishable")),
        is_apparel=bool(sf.get("is_apparel")),
        fraud_flagged=bool(sf.get("fraud_flagged")),
        fraud_score=float(sf.get("fraud_score") or 0.0),
        already_settled=str(baseline.get("decision") or "").upper() == "SETTLED",
    )


def passthrough_reason(baseline: Dict[str, Any]) -> Optional[str]:
    """Baseline results that are final and must never reach the LLM (settled order, invalid input)."""
    if str(baseline.get("decision") or "").upper() == "SETTLED":
        return "ALREADY_SETTLED"
    reason = str(baseline.get("rejection_reason") or "")
    if str(baseline.get("decision") or "").upper() == "REJECTED" and reason.startswith(_INVALID_INPUT_PREFIXES):
        return "INVALID_INPUT"
    return None


def short_circuit_reason(facts: StatutoryFacts) -> Optional[str]:
    """Pre-LLM short-circuit set (D1): only expired perishables and fraud-flagged claims."""
    if facts.is_perishable and facts.days_since_delivery > PERISHABLE_MAX_DAYS:
        return "PERISHABLE_EXPIRED"
    if facts.fraud_flagged:
        return "FRAUD_FLAGGED"
    return None


def _round(value: float) -> float:
    return round(float(value), 2)


def _window_violation(facts: StatutoryFacts) -> Optional[tuple]:
    d = facts.days_since_delivery
    if facts.is_perishable and d > PERISHABLE_MAX_DAYS:
        return (
            "PERISHABLE_WINDOW",
            "POLICY_WINDOW_EXPIRED: Perishable goods must be reported within 24 hours of delivery.",
        )
    if facts.is_apparel and d > APPAREL_MAX_DAYS:
        return (
            "APPAREL_WINDOW",
            "POLICY_WINDOW_EXPIRED: Apparel claims must be reported within 14 days of delivery.",
        )
    if d > WARRANTY_MAX_DAYS:
        return (
            "WARRANTY_WINDOW",
            "POLICY_WINDOW_EXPIRED: The 365-day manufacturer warranty window has ended.",
        )
    return None


def _closed(decision: str, reason: Optional[str], overrides: List[str]) -> FirewallOutcome:
    return FirewallOutcome(decision=decision, rejection_reason=reason, overrides=overrides)


def apply_firewall(
    proposal: Optional[AdjudicationProposal],
    facts: StatutoryFacts,
    failure: Optional[str] = None,
) -> FirewallOutcome:
    """Bound `proposal` by statutory facts. `proposal=None` (timeout, schema failure, killswitch,
    unsafe claim text) fails closed to PENDING_REVIEW with zero payout."""
    overrides: List[str] = []

    window = _window_violation(facts)
    if window is not None:
        overrides.append(window[0])
        return _closed("REJECTED", window[1], overrides)

    if facts.fraud_flagged:
        overrides.append("FRAUD_FLAGGED")
        if facts.fraud_score > FRAUD_REJECT_SCORE:
            return _closed(
                "REJECTED",
                f"SUSPECTED_ABUSE: Security review flagged this claim (risk {facts.fraud_score:.2f}).",
                overrides,
            )
        return _closed(
            "PENDING_REVIEW",
            "SUSPECTED_ABUSE: Claim routed to a specialist for manual verification.",
            overrides,
        )

    if proposal is None:
        overrides.append(failure or "NO_PROPOSAL")
        return _closed(
            "PENDING_REVIEW",
            "SYSTEM_TIMEOUT: Automated adjudication was unavailable; escalated to a specialist.",
            overrides,
        )

    if proposal.decision == "REJECTED":
        return _closed(
            "REJECTED",
            "CLAIM_NOT_COVERED: The reported issue is not covered under the applicable policy.",
            overrides,
        )

    if proposal.decision == "PENDING_REVIEW":
        return _closed("PENDING_REVIEW", "SPECIALIST_REVIEW: Claim routed to a specialist.", overrides)

    # Approving decisions from here.
    if proposal.remedy == "NONE":
        # An approval that names no remedy is self-contradictory; paying its amounts would let the
        # model grant money it did not commit to.
        overrides.append("APPROVAL_WITHOUT_REMEDY")
        return _closed(
            "PENDING_REVIEW",
            "SPECIALIST_REVIEW: Approval named no remedy; escalated for confirmation.",
            overrides,
        )

    if proposal.confidence < MIN_CONFIDENCE:
        overrides.append("LOW_CONFIDENCE")
        return _closed(
            "PENDING_REVIEW",
            "SPECIALIST_REVIEW: Adjudication confidence was below the automatic-approval threshold.",
            overrides,
        )

    price = max(0.0, facts.effective_price_inr)
    restock = min(max(0.0, proposal.restocking_fee_inr), price)
    deprec = min(max(0.0, proposal.depreciation_inr), max(0.0, price - restock))
    if restock != proposal.restocking_fee_inr or deprec != proposal.depreciation_inr:
        overrides.append("FEES_CLAMPED")

    refund_cap = _round(max(0.0, price - restock - deprec))
    credit_cap = _round(price * STORE_CREDIT_CEILING_PCT / 100.0)

    refund = _round(proposal.refund_amount_inr)
    if refund > refund_cap:
        refund = refund_cap
        overrides.append("REFUND_CLAMPED")
    credit = _round(proposal.store_credit_amount_inr)
    if credit > credit_cap:
        credit = credit_cap
        overrides.append("STORE_CREDIT_CLAMPED")

    if refund > 0.0 and facts.days_since_delivery > REFUND_MAX_DAYS:
        refund = 0.0
        overrides.append("REFUND_WINDOW")
    if credit > 0.0 and facts.days_since_delivery > STORE_CREDIT_MAX_DAYS:
        credit = 0.0
        overrides.append("STORE_CREDIT_WINDOW")

    # Tighten-only: an amount for a remedy the model did not name is money it did not commit to.
    if proposal.remedy == "REFUND" and credit > 0.0:
        credit = 0.0
        overrides.append("STORE_CREDIT_DROPPED_REMEDY_MISMATCH")
    elif proposal.remedy == "STORE_CREDIT" and refund > 0.0:
        refund = 0.0
        overrides.append("REFUND_DROPPED_REMEDY_MISMATCH")

    if refund == 0.0 and credit == 0.0 and proposal.remedy not in NON_MONETARY_REMEDIES:
        overrides.append("NO_REMEDY_AMOUNT")
        return _closed(
            "PENDING_REVIEW",
            "SPECIALIST_REVIEW: Approval carried no remedy amount; escalated for confirmation.",
            overrides,
        )

    replacement_allowed = proposal.remedy in {"REPLACEMENT", "REFUND_OR_STORE_CREDIT"} and not facts.is_perishable
    if proposal.remedy == "REPLACEMENT" and facts.is_perishable:
        overrides.append("REPLACEMENT_BLOCKED_PERISHABLE")

    return FirewallOutcome(
        decision=proposal.decision,
        refund_inr=refund,
        store_credit_inr=credit,
        restocking_fee_inr=_round(restock),
        depreciation_inr=_round(deprec),
        rejection_reason=None,
        replacement_allowed=replacement_allowed,
        overrides=overrides,
    )
