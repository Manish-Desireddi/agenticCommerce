"""Tests for single-pass defect-aware resolution messaging, deterministic rubric audit, and guardrail math."""
import asyncio
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from agents.empathy_resolution_agent import (
    AdjudicationProposal,
    EmpathyResolutionAgent,
    _build_messages,
    _extract_verdict,
    enrich_resolution_output,
    gate_message,
)
from services.negotiation_guardrails import DealContext, ReservationFloor, anchored_counter
from services.resolution_adjudication import (
    adjudicate_claim,
    build_deterministic_rubric_audit,
    merge_outcome,
)
from services.resolution_judge import resolution_judge
from services.statutory_firewall import FirewallOutcome


class _Resp:
    def __init__(self, content):
        self.content = content
        self.model_profile = "test-model"


class ScriptedLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def generate(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return _Resp(item)


def _base_envelope(price: float = 3000.0, decision: str = "APPROVED") -> dict:
    return {
        "evaluation_id": "eval_test_001",
        "order_id": "ORD-20261113-TEST01",
        "product_id": "prod_elec_1",
        "product_title": "Wireless Earbuds Pro",
        "original_price_inr": price,
        "days_since_delivery": 3,
        "matched_policy": {
            "id": "pol_doa_001",
            "title": "DOA Electronics Policy",
            "category": "Electronics",
            "citation": "DOA replacement within 7 days",
            "rule_summary": "Instant replacement or full refund",
        },
        "decision": decision,
        "rejection_reason": None,
        "payout_amount": price,
        "resolutions": {
            "refund": {
                "eligible": True,
                "refund_amount_inr": price,
                "restocking_fee_deducted_inr": 0.0,
                "depreciation_deducted_inr": 0.0,
                "method": "instant_ledger_reversal",
                "ineligible_reason": None,
            },
            "replacement": {
                "eligible": True,
                "product_id": "prod_elec_1",
                "title": "Wireless Earbuds Pro",
                "replacement_fee_inr": 0.0,
                "ineligible_reason": None,
            },
            "store_credit": {
                "eligible": True,
                "base_amount_inr": price,
                "bonus_pct": 0.0,
                "total_credit_inr": price,
                "voucher_type": "INSTANT_WALLET_CREDIT",
                "ineligible_reason": None,
            },
            "upsell_exchange": {"eligible": False, "options": [], "ineligible_reason": None},
        },
        "reasoning_summary": "baseline explanation",
        "empathic_response": "baseline empathic response",
        "evaluation_hmac": "seal_123",
        "statutory_facts": {
            "product_category": "Electronics",
            "is_perishable": False,
            "is_apparel": False,
            "fraud_flagged": False,
            "fraud_score": 0.05,
            "condition_opened": False,
        },
    }


def test_adjudication_proposal_customer_message_field():
    """AdjudicationProposal must accept an optional customer_message string."""
    prop = AdjudicationProposal(
        decision="APPROVED",
        remedy="REFUND",
        refund_amount_inr=2500.0,
        store_credit_amount_inr=2500.0,
        restocking_fee_inr=0.0,
        depreciation_inr=0.0,
        matched_policy_id="pol_doa_001",
        rationale="Item microphone does not work out of the box.",
        confidence=0.95,
        customer_message="We are very sorry your earbuds arrived with a faulty microphone. Your refund of ₹2,500 has been approved.",
    )
    assert prop.customer_message is not None
    assert "₹2,500" in prop.customer_message


def test_single_pass_valid_customer_message_accepted():
    """When LLM provides a valid, defect-aware message that matches the firewalled verdict, single_pass is True."""
    baseline = _base_envelope(3000.0, "APPROVED")
    outcome = FirewallOutcome(
        decision="APPROVED",
        refund_inr=3000.0,
        store_credit_inr=3000.0,
        replacement_allowed=True,
        restocking_fee_inr=0.0,
        depreciation_inr=0.0,
        rejection_reason=None,
        overrides=(),
    )
    valid_msg = "We understand how frustrating it is to receive earbuds with defective audio. Your claim has been approved for ₹3,000."
    proposal = AdjudicationProposal(
        decision="APPROVED",
        remedy="REFUND",
        refund_amount_inr=3000.0,
        store_credit_amount_inr=3000.0,
        restocking_fee_inr=0.0,
        depreciation_inr=0.0,
        rationale="Microphone dead on arrival.",
        confidence=0.95,
        customer_message=valid_msg,
    )
    attempt = type("Attempt", (), {"proposal": proposal, "failure": None, "rationale": proposal.rationale, "model_profile": "test", "latency_ms": 120.0})()

    merged = merge_outcome(baseline, outcome, attempt, short_circuit=None)
    assert merged["adjudication"]["single_pass"] is True
    assert merged["empathic_response"] == valid_msg
    assert merged["reasoning_summary"] == valid_msg


def test_single_pass_firewall_mutation_triggers_fallback():
    """If statutory firewall mutates the decision or amounts, proposal customer message is rejected."""
    baseline = _base_envelope(3000.0, "APPROVED")
    # LLM proposed full approval of ₹3000, but firewall tightened to CONDITIONAL_OFFER of ₹2000
    outcome = FirewallOutcome(
        decision="CONDITIONAL_OFFER",
        refund_inr=2000.0,
        store_credit_inr=2200.0,
        replacement_allowed=False,
        restocking_fee_inr=1000.0,
        depreciation_inr=0.0,
        rejection_reason="Restocking fee applied",
        overrides=("RESTOCKING_FEE_APPLIED",),
    )
    proposal = AdjudicationProposal(
        decision="APPROVED",
        remedy="REFUND",
        refund_amount_inr=3000.0,
        store_credit_amount_inr=3000.0,
        restocking_fee_inr=0.0,
        depreciation_inr=0.0,
        rationale="Approved",
        confidence=0.9,
        customer_message="Your claim has been approved in full for ₹3,000 refund.",
    )
    attempt = type("Attempt", (), {"proposal": proposal, "failure": None, "rationale": proposal.rationale, "model_profile": "test", "latency_ms": 100.0})()

    merged = merge_outcome(baseline, outcome, attempt, short_circuit=None)
    assert merged["adjudication"]["single_pass"] is False
    # Must fall back to safe deterministic text matching CONDITIONAL_OFFER
    assert "₹2,000.00" in merged["empathic_response"]
    assert "approved in full" not in merged["empathic_response"].lower()


def test_single_pass_leaked_policy_rejected_by_gate():
    """If customer_message leaks a policy ID or internal error, gate rejects it and single_pass is False."""
    baseline = _base_envelope(3000.0, "APPROVED")
    outcome = FirewallOutcome(
        decision="APPROVED",
        refund_inr=3000.0,
        store_credit_inr=3000.0,
        replacement_allowed=True,
        restocking_fee_inr=0.0,
        depreciation_inr=0.0,
        rejection_reason=None,
        overrides=(),
    )
    leaky_msg = "Your claim has been approved under policy pol_doa_001 for ₹3,000 refund."
    proposal = AdjudicationProposal(
        decision="APPROVED",
        remedy="REFUND",
        refund_amount_inr=3000.0,
        store_credit_amount_inr=3000.0,
        restocking_fee_inr=0.0,
        depreciation_inr=0.0,
        rationale="DOA claim",
        confidence=0.9,
        customer_message=leaky_msg,
    )
    attempt = type("Attempt", (), {"proposal": proposal, "failure": None, "rationale": proposal.rationale, "model_profile": "test", "latency_ms": 100.0})()

    merged = merge_outcome(baseline, outcome, attempt, short_circuit=None)
    assert merged["adjudication"]["single_pass"] is False
    assert "pol_doa_001" not in merged["empathic_response"]


@pytest.mark.asyncio
async def test_enrich_resolution_output_skips_second_llm_when_single_pass_true():
    """enrich_resolution_output must not call agent.compose() when single_pass is already True."""
    dummy_llm = ScriptedLLM([])  # Will raise IndexError if generate() is called
    agent = EmpathyResolutionAgent(llm=dummy_llm)

    payload = {
        "decision": "APPROVED",
        "payout_amount": 3000.0,
        "empathic_response": "We are very sorry your earbuds arrived damaged. Your refund of ₹3,000 has been approved.",
        "adjudication": {
            "single_pass": True,
            "latency_ms": 150.0,
        },
    }

    enriched = await enrich_resolution_output(payload, user_id="usr_test", agent=agent, use_llm=True)
    assert len(dummy_llm.calls) == 0  # No second LLM call!
    assert enriched["empathy_telemetry"]["single_pass"] is True
    assert enriched["empathy_telemetry"]["gate_passed"] is True
    assert enriched["empathic_response"] == payload["empathic_response"]


def test_build_messages_includes_defect_and_rationale():
    """_build_messages must embed customer_reported_issue and adjudication_rationale when provided."""
    verdict = {
        "decision": "CONDITIONAL_OFFER",
        "payout_amount": 1500.0,
        "refund": 1500.0,
        "store_credit": 1800.0,
        "product_title": "Denim Jacket",
        "days_since_delivery": 5,
        "reason_code": "WRONG_SIZE",
        "matched_policy_id": "pol_app_007",
        "claim_text": "The jacket size is too small and the sleeve stitching is frayed.",
        "rationale": "Apparel reported within 14 days with minor defect. Offered exchange or partial refund.",
    }
    messages = _build_messages(verdict)
    assert len(messages) == 2
    user_payload = json.loads(messages[1]["content"])
    assert "customer_reported_issue" in user_payload
    assert "sleeve stitching" in user_payload["customer_reported_issue"]
    assert "adjudication_rationale" in user_payload
    assert "Apparel reported" in user_payload["adjudication_rationale"]


def test_build_deterministic_rubric_audit_source():
    """build_deterministic_rubric_audit must return audit_source == 'deterministic_rubric'."""
    context = _base_envelope(2500.0, "APPROVED")
    audit = build_deterministic_rubric_audit(context, "Test verification")
    assert audit["audit_source"] == "deterministic_rubric"
    assert "rubric_scores" in audit
    assert audit["rubric_scores"]["policy_adherence"] >= 0.0
    assert audit["rubric_scores"]["math_consistency"] >= 0.0
    assert audit["rubric_scores"]["fraud_evaluation"] >= 0.0
    assert audit["rubric_scores"]["tradein_validity"] >= 0.0


def test_anchored_counter_trimmed_dead_math():
    """anchored_counter must clamp price correctly without redundant buyer offer math."""
    floor = ReservationFloor(
        available=True,
        reservation_price_inr=1500.0,
        unit_cost_inr=1200.0,
        max_discount_pct=25.0,
        hold_reason=None,
    )
    # Case 1: buyer offer is below floor (e.g. ₹1000)
    ctx = DealContext(
        list_price_inr=2000.0,
        floor=floor,
        requested_quantity=1,
        stock_quantity=10,
        buyer_offer_inr=1000.0,
    )
    deal_r1 = anchored_counter(ctx, round_no=1)
    # gap = 2000 - 1500 = 500. round 1 concedes 50% => 2000 - 250 = 1750.
    assert deal_r1.unit_price_inr == 1750.0
    assert deal_r1.accepted is False

    # Round 3 concedes 85% of gap => 2000 - 425 = 1575, staying above the floor so it is never revealed
    deal_r3 = anchored_counter(ctx, round_no=3)
    assert deal_r3.unit_price_inr == 1575.0

    # Case 2: buyer offer is None
    ctx_none = DealContext(
        list_price_inr=2000.0,
        floor=floor,
        requested_quantity=1,
        stock_quantity=10,
        buyer_offer_inr=None,
    )
    deal_none_r1 = anchored_counter(ctx_none, round_no=1)
    assert deal_none_r1.unit_price_inr == 1750.0
