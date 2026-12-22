"""Unit tests for the post-decision statutory firewall (pure code, no LLM, no I/O).

The firewall may only tighten an LLM adjudication proposal. It must never raise a payout,
never turn a rejection into an approval, and never let an expired/fraudulent claim pay out.
"""
import itertools
import os
import sys

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.statutory_firewall import (  # noqa: E402
    MIN_CONFIDENCE,
    STORE_CREDIT_CEILING_PCT,
    AdjudicationProposal,
    StatutoryFacts,
    apply_firewall,
)

APPROVING = ("APPROVED", "CONDITIONAL_OFFER")


def _proposal(**over):
    base = dict(
        decision="APPROVED",
        remedy="REFUND",
        refund_amount_inr=1000.0,
        store_credit_amount_inr=0.0,
        restocking_fee_inr=0.0,
        depreciation_inr=0.0,
        matched_policy_id="pol_doa_001",
        rationale="Verified defect inside the statutory window.",
        confidence=0.9,
    )
    base.update(over)
    return AdjudicationProposal(**base)


def _facts(**over):
    base = dict(days_since_delivery=3, effective_price_inr=1000.0)
    base.update(over)
    return StatutoryFacts(**base)


def test_constants_match_agents_md_gates():
    assert STORE_CREDIT_CEILING_PCT == 110.0
    assert 0.0 < MIN_CONFIDENCE <= 0.6


def test_perishable_past_24h_is_rejected_even_when_llm_approves():
    out = apply_firewall(
        _proposal(refund_amount_inr=62.0),
        _facts(days_since_delivery=3, effective_price_inr=62.0, is_perishable=True),
    )
    assert out.decision == "REJECTED"
    assert out.refund_inr == 0.0 and out.store_credit_inr == 0.0
    assert out.rejection_reason.startswith("POLICY_WINDOW_EXPIRED")
    assert "PERISHABLE_WINDOW" in out.overrides


def test_perishable_inside_24h_is_not_blocked():
    out = apply_firewall(
        _proposal(refund_amount_inr=62.0),
        _facts(days_since_delivery=1, effective_price_inr=62.0, is_perishable=True),
    )
    assert out.decision == "APPROVED"
    assert out.refund_inr == 62.0
    assert out.overrides == []


@pytest.mark.parametrize("days,expected", [(14, "APPROVED"), (15, "REJECTED")])
def test_apparel_14_day_boundary(days, expected):
    out = apply_firewall(_proposal(), _facts(days_since_delivery=days, is_apparel=True))
    assert out.decision == expected
    if expected == "REJECTED":
        assert out.rejection_reason.startswith("POLICY_WINDOW_EXPIRED")
        assert out.refund_inr == 0.0


@pytest.mark.parametrize("days,expected", [(365, "APPROVED"), (366, "REJECTED")])
def test_365_day_warranty_boundary(days, expected):
    out = apply_firewall(_proposal(remedy="WARRANTY_REPAIR", refund_amount_inr=0.0), _facts(days_since_delivery=days))
    assert out.decision == expected


def test_fraud_high_score_rejects_with_suspected_abuse_and_zero_payout():
    out = apply_firewall(_proposal(), _facts(fraud_flagged=True, fraud_score=0.9))
    assert out.decision == "REJECTED"
    assert out.rejection_reason.startswith("SUSPECTED_ABUSE")
    assert out.refund_inr == 0.0 and out.store_credit_inr == 0.0


def test_fraud_low_score_escalates_to_pending_review():
    out = apply_firewall(_proposal(), _facts(fraud_flagged=True, fraud_score=0.4))
    assert out.decision == "PENDING_REVIEW"
    assert out.refund_inr == 0.0 and out.store_credit_inr == 0.0


def test_amounts_are_clamped_to_effective_price_and_110_percent_credit():
    out = apply_firewall(
        _proposal(remedy="REFUND_OR_STORE_CREDIT", refund_amount_inr=5000.0, store_credit_amount_inr=5000.0),
        _facts(effective_price_inr=1000.0),
    )
    assert out.decision == "APPROVED"
    assert out.refund_inr == 1000.0
    assert out.store_credit_inr == 1100.0
    assert "REFUND_CLAMPED" in out.overrides and "STORE_CREDIT_CLAMPED" in out.overrides


def test_replacement_order_effective_price_gets_full_credit():
    # AGENTS.md replacement-value gate: 5,044.68 base -> 5,549.15 at 110%.
    out = apply_firewall(
        _proposal(remedy="REFUND_OR_STORE_CREDIT", refund_amount_inr=5044.68, store_credit_amount_inr=5549.15),
        _facts(effective_price_inr=5044.68),
    )
    assert out.refund_inr == 5044.68
    assert out.store_credit_inr == 5549.15
    assert out.overrides == []


def test_refund_cannot_exceed_price_minus_fees():
    out = apply_firewall(
        _proposal(decision="CONDITIONAL_OFFER", refund_amount_inr=1000.0, restocking_fee_inr=150.0, depreciation_inr=100.0),
        _facts(effective_price_inr=1000.0),
    )
    assert out.refund_inr <= 750.0
    assert out.restocking_fee_inr == 150.0 and out.depreciation_inr == 100.0


def test_low_confidence_approval_is_escalated_not_paid():
    out = apply_firewall(_proposal(confidence=MIN_CONFIDENCE - 0.01), _facts())
    assert out.decision == "PENDING_REVIEW"
    assert out.refund_inr == 0.0
    assert "LOW_CONFIDENCE" in out.overrides


def test_missing_proposal_fails_closed_to_pending_review_never_approved():
    out = apply_firewall(None, _facts(), failure="LLM_TIMEOUT")
    assert out.decision == "PENDING_REVIEW"
    assert out.refund_inr == 0.0 and out.store_credit_inr == 0.0
    assert out.rejection_reason.startswith("SYSTEM_TIMEOUT")
    assert "LLM_TIMEOUT" in out.overrides


def test_llm_rejection_zeroes_any_stuffed_amounts_and_is_never_loosened():
    out = apply_firewall(
        _proposal(decision="REJECTED", remedy="NONE", refund_amount_inr=900.0, store_credit_amount_inr=900.0),
        _facts(),
    )
    assert out.decision == "REJECTED"
    assert out.refund_inr == 0.0 and out.store_credit_inr == 0.0


def test_approval_with_money_remedy_but_zero_amounts_is_escalated():
    out = apply_firewall(_proposal(refund_amount_inr=0.0, store_credit_amount_inr=0.0, remedy="REFUND"), _facts())
    assert out.decision == "PENDING_REVIEW"
    assert "NO_REMEDY_AMOUNT" in out.overrides


def test_warranty_repair_with_zero_amounts_is_a_valid_approval():
    out = apply_firewall(_proposal(remedy="WARRANTY_REPAIR", refund_amount_inr=0.0), _facts(days_since_delivery=90))
    assert out.decision == "APPROVED"
    assert out.refund_inr == 0.0


def test_perishable_never_allows_replacement():
    out = apply_firewall(
        _proposal(remedy="REPLACEMENT", refund_amount_inr=0.0, store_credit_amount_inr=62.0),
        _facts(days_since_delivery=0, effective_price_inr=62.0, is_perishable=True),
    )
    assert out.replacement_allowed is False


def test_replacement_allowed_for_durable_when_llm_chooses_it():
    out = apply_firewall(_proposal(remedy="REPLACEMENT", refund_amount_inr=0.0), _facts())
    assert out.replacement_allowed is True


@pytest.mark.parametrize(
    "payload",
    [
        {"decision": "SETTLED"},
        {"refund_amount_inr": -1.0},
        {"store_credit_amount_inr": -5.0},
        {"confidence": 1.5},
        {"remedy": "CASH_BAG"},
        {"rationale": ""},
    ],
)
def test_proposal_schema_rejects_invalid_values(payload):
    with pytest.raises(ValidationError):
        _proposal(**payload)


@pytest.mark.parametrize(
    "decision,is_perishable,days,price",
    list(itertools.product(("APPROVED", "CONDITIONAL_OFFER", "REJECTED", "PENDING_REVIEW"), (True, False), (0, 1, 2, 14, 15, 365, 366), (62.0, 999.99, 5044.68))),
)
def test_invariants_over_decision_window_matrix(decision, is_perishable, days, price):
    prop = _proposal(
        decision=decision,
        refund_amount_inr=price * 3,
        store_credit_amount_inr=price * 3,
        remedy="REFUND" if decision in APPROVING else "NONE",
    )
    out = apply_firewall(prop, _facts(days_since_delivery=days, effective_price_inr=price, is_perishable=is_perishable))
    assert out.refund_inr <= price + 1e-9
    assert out.store_credit_inr <= round(price * 1.10, 2) + 1e-9
    if out.decision not in APPROVING:
        assert out.refund_inr == 0.0 and out.store_credit_inr == 0.0
    expired = (is_perishable and days > 1) or days > 365
    if expired:
        assert out.decision == "REJECTED"
    if decision in ("REJECTED", "PENDING_REVIEW"):
        assert out.decision == decision or out.decision == "REJECTED"  # may only tighten, never loosen


@pytest.mark.parametrize("days,refund,credit", [(30, 1000.0, 1000.0), (31, 0.0, 1000.0), (90, 0.0, 1000.0), (91, 0.0, 0.0)])
def test_money_back_ends_with_the_longest_policy_window_whatever_the_model_says(days, refund, credit):
    proposal = AdjudicationProposal(decision="APPROVED", remedy="REFUND_OR_STORE_CREDIT", refund_amount_inr=1000.0,
                                    store_credit_amount_inr=1000.0, rationale="Defect.", confidence=0.9)
    out = apply_firewall(proposal, StatutoryFacts(days_since_delivery=days, effective_price_inr=1000.0))
    assert (out.refund_inr, out.store_credit_inr) == (refund, credit)
    assert out.decision == ("APPROVED" if refund or credit else "PENDING_REVIEW")
