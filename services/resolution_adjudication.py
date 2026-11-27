"""Claim resolution pipeline: statutory facts -> LLM adjudication -> statutory firewall -> re-seal.

Order of authority (Phase 38 / D1, D2):
  1. RetentionService.evaluate_claim(skip_llm=True) supplies facts and the statutory envelope
     (effective price, policy window, fraud flag). It does not decide the live outcome.
  2. Pre-LLM short-circuit ONLY for: invalid input / settled orders (passthrough), expired
     perishables and fraud-flagged claims. Everything else is adjudicated by the LLM.
  3. services.statutory_firewall bounds the proposal AFTER the fact (tighten-only).
  4. The stored evaluation is re-sealed so /execute-action settles the firewalled outcome.
Any LLM failure (timeout, killswitch, schema, unsafe claim text) => PENDING_REVIEW, payout 0.
"""
from __future__ import annotations

import asyncio
import copy
from typing import Any, Dict, Optional

from core.telemetry import log_debug_telemetry
from agents.empathy_resolution_agent import (
    AdjudicationProposal,
    clean_customer_text,
    diagnose_failure,
    gate_message,
)
from services.statutory_firewall import (
    APPROVING_DECISIONS,
    FirewallOutcome,
    apply_firewall,
    facts_from_baseline,
    passthrough_reason,
    short_circuit_reason,
)

DECIDER_MODE = "LLM_ADJUDICATOR_FIREWALLED"
_NO_LLM_FAILURES = frozenset({"CLAIM_TEXT_UNSAFE", "COST_KILLSWITCH_ACTIVE", "KILLSWITCH_UNAVAILABLE"})
# The agent enforces its own per-call timeout and returns a typed failure; the outer guard only
# catches a hung agent. Equal budgets raced, and the outer one discarded the agent's failure code.
OUTER_TIMEOUT_GRACE_S = 0.25
_REMEDY_AMOUNT_FIELDS = {"REFUND": "store_credit_amount_inr", "STORE_CREDIT": "refund_amount_inr"}


def _diagnostics(proposal: Any, outcome: FirewallOutcome, failure: Optional[str], baseline_policy_id: str) -> Dict[str, Any]:
    """Structured observation for operators: status, why, and what to do next. Never changes the verdict."""
    warnings = []
    if proposal is not None:
        proposed_policy = str(proposal.matched_policy_id or "")
        if proposed_policy and baseline_policy_id and proposed_policy != baseline_policy_id:
            warnings.append("POLICY_ID_MISMATCH")
        stray_field = _REMEDY_AMOUNT_FIELDS.get(proposal.remedy)
        if stray_field and float(getattr(proposal, stray_field) or 0.0) > 0:
            warnings.append("REMEDY_AMOUNT_MISMATCH")
    warnings.extend(outcome.overrides)
    status = "error" if failure else ("warning" if warnings else "success")
    return {"status": status, "failure": diagnose_failure(failure), "warnings": warnings}


def build_deterministic_rubric_audit(
    context: Dict[str, Any], reason: str = "Firewalled adjudication audit"
) -> Dict[str, Any]:
    """Public method for deterministic post-firewall statutory audit."""
    from services.resolution_judge import resolution_judge
    return resolution_judge.build_deterministic_rubric_audit(context, reason)

_REJECTION_PHRASES = (
    ("POLICY_WINDOW_EXPIRED", "it was reported after the allowed reporting window"),
    ("SUSPECTED_ABUSE", "it did not pass our verification checks"),
    ("CLAIM_NOT_COVERED", "the reported issue is not covered under the applicable policy"),
)


def _customer_text(decision: str, title: str, outcome: FirewallOutcome) -> str:
    if decision in APPROVING_DECISIONS:
        parts = [
            f"Your claim for {title} has been approved."
            if decision == "APPROVED"
            else f"We reviewed your claim for {title} and have a resolution for you."
        ]
        if outcome.refund_inr > 0:
            parts.append(f"You can take an instant refund of ₹{outcome.refund_inr:,.2f}.")
        if outcome.store_credit_inr > 0:
            parts.append(f"Or choose store credit of ₹{outcome.store_credit_inr:,.2f}.")
        if outcome.replacement_allowed:
            parts.append("A replacement is also available.")
        return " ".join(parts)
    if decision == "PENDING_REVIEW":
        return f"Your claim for {title} has been received. A specialist will review it and follow up with you."
    reason = str(outcome.rejection_reason or "")
    phrase = next((p for code, p in _REJECTION_PHRASES if reason.startswith(code)), "it does not meet the return policy")
    return f"We're sorry, your claim for {title} could not be approved because {phrase}."


def _usage_copy(usage: Any) -> Dict[str, Any]:
    # A copy, so later changes to the attempt's dict cannot reach the result; non-dicts count as no usage.
    return dict(usage) if isinstance(usage, dict) else {}


def merge_outcome(
    baseline: Dict[str, Any],
    outcome: FirewallOutcome,
    attempt: Any,
    short_circuit: Optional[str],
) -> Dict[str, Any]:
    """Overlay the firewalled outcome on the baseline envelope. Returns a new dict."""
    result = copy.deepcopy(baseline)
    price = float(result.get("original_price_inr") or 0.0)
    title = str(result.get("product_title") or "your item")
    approving = outcome.decision in APPROVING_DECISIONS
    reason = outcome.rejection_reason

    res = result.setdefault("resolutions", {})
    refund = res.setdefault("refund", {})
    credit = res.setdefault("store_credit", {})
    replacement = res.setdefault("replacement", {})
    upsell = res.setdefault("upsell_exchange", {})

    refund_ok = approving and outcome.refund_inr > 0
    refund.update(
        eligible=refund_ok,
        refund_amount_inr=outcome.refund_inr if refund_ok else 0.0,
        restocking_fee_deducted_inr=outcome.restocking_fee_inr if approving else 0.0,
        depreciation_deducted_inr=outcome.depreciation_inr if approving else 0.0,
        ineligible_reason=None if refund_ok else (reason or "A cash refund is not part of this resolution."),
        reason=None if refund_ok else (reason or "A cash refund is not part of this resolution."),
    )
    credit_ok = approving and outcome.store_credit_inr > 0
    credit.update(
        eligible=credit_ok,
        total_credit_inr=outcome.store_credit_inr if credit_ok else 0.0,
        bonus_pct=round(max(0.0, outcome.store_credit_inr / price * 100.0 - 100.0), 2) if (credit_ok and price > 0) else 0.0,
        ineligible_reason=None if credit_ok else (reason or "Store credit is not part of this resolution."),
    )
    replacement_ok = approving and outcome.replacement_allowed
    replacement.update(
        eligible=replacement_ok,
        ineligible_reason=None if replacement_ok else (reason or "A replacement is not part of this resolution."),
    )
    options = (upsell.get("options") or []) if approving else []
    upsell.update(
        eligible=bool(options),
        options=options,
        ineligible_reason=None if options else (reason or "No upgrade options apply to this resolution."),
    )

    payout = outcome.refund_inr if refund_ok else (outcome.store_credit_inr if credit_ok else 0.0)
    policy = result.get("matched_policy") or {}

    proposal = getattr(attempt, "proposal", None)
    failure = getattr(attempt, "failure", None)

    # Check if firewall mutated the proposed decision or payout amounts
    proposal_mutated = False
    if proposal is not None:
        if proposal.decision != outcome.decision:
            proposal_mutated = True
        elif abs(float(proposal.refund_amount_inr or 0.0) - float(outcome.refund_inr or 0.0)) > 0.01:
            proposal_mutated = True
        elif abs(float(proposal.store_credit_amount_inr or 0.0) - float(outcome.store_credit_inr or 0.0)) > 0.01:
            proposal_mutated = True

    post_verdict = {
        "decision": outcome.decision,
        "payout_amount": payout,
        "refund": refund.get("refund_amount_inr", 0.0),
        "store_credit": credit.get("total_credit_inr", 0.0),
    }

    single_pass = False
    empathic_text = None
    customer_msg = getattr(proposal, "customer_message", None) if (proposal and not proposal_mutated) else None
    if customer_msg and isinstance(customer_msg, str):
        ok, _ = gate_message(customer_msg, post_verdict)
        if ok:
            single_pass = True
            empathic_text = clean_customer_text(customer_msg)

    if not empathic_text:
        empathic_text = _customer_text(outcome.decision, title, outcome)

    result.update(
        decision=outcome.decision,
        rejection_reason=None if approving else reason,
        payout_amount=payout,
        payout_amount_inr=payout,
        reasoning_summary=empathic_text,
        empathic_response=empathic_text,
        decider_mode=DECIDER_MODE,
        matched_policy_id=result.get("matched_policy_id") or policy.get("id") or "",
    )

    result["adjudication"] = {
        "llm_invoked": attempt is not None and failure not in _NO_LLM_FAILURES,
        "short_circuit": short_circuit,
        "failure": failure,
        "proposal_decision": proposal.decision if proposal else None,
        "final_decision": outcome.decision,
        "firewall_overrides": list(outcome.overrides),
        "confidence": proposal.confidence if proposal else None,
        "rationale": getattr(attempt, "rationale", None),
        "model_profile": getattr(attempt, "model_profile", None),
        "latency_ms": round(float(getattr(attempt, "latency_ms", 0.0) or 0.0), 1),
        "token_usage": _usage_copy(getattr(attempt, "token_usage", None)),
        "single_pass": single_pass,
        "diagnostics": _diagnostics(proposal, outcome, failure, str(policy.get("id") or "")),
    }
    return result


async def adjudicate_claim(
    *,
    order_id: str,
    product_id: str,
    claim_reason: str,
    days_since_delivery: int,
    customer_email: str,
    customer_phone: str,
    condition_opened: bool,
    user_api_key: Optional[str],
    defect_image_base64: Optional[str],
    defect_image_hash: Optional[str],
    shopper_profile: Optional[Dict[str, Any]],
    user_id: Optional[str],
    agent: Any = None,
    retention: Any = None,
) -> Dict[str, Any]:
    if retention is None:
        from services.retention_service import retention_service as retention
    if agent is None:
        from agents.empathy_resolution_agent import get_empathy_agent
        agent = get_empathy_agent()

    baseline = await asyncio.to_thread(
        retention.evaluate_claim,
        order_id=order_id,
        product_id=product_id,
        claim_reason=claim_reason,
        days_since_delivery=days_since_delivery,
        customer_email=customer_email,
        customer_phone=customer_phone,
        condition_opened=condition_opened,
        user_api_key=user_api_key,
        defect_image_base64=defect_image_base64,
        defect_image_hash=defect_image_hash,
        skip_llm=True,
    )

    final_reason = passthrough_reason(baseline)
    if final_reason:
        baseline["decider_mode"] = "STATUTORY_PASSTHROUGH"
        baseline["adjudication"] = {
            "llm_invoked": False,
            "short_circuit": final_reason,
            "failure": None,
            "firewall_overrides": [],
            "diagnostics": {"status": "success", "failure": None, "warnings": [final_reason]},
        }
        return baseline

    facts = facts_from_baseline(baseline)
    short_circuit = short_circuit_reason(facts)
    attempt = None
    if short_circuit:
        outcome = apply_firewall(None, facts, failure=short_circuit)
    else:
        from agents.empathy_resolution_agent import CALL_TIMEOUT_S, AdjudicationAttempt

        outer_timeout = float(getattr(agent, "timeout_s", CALL_TIMEOUT_S) or CALL_TIMEOUT_S) + OUTER_TIMEOUT_GRACE_S
        try:
            attempt = await asyncio.wait_for(
                agent.adjudicate(
                    baseline=baseline,
                    claim_reason=claim_reason,
                    shopper_profile=shopper_profile,
                    condition_opened=condition_opened,
                    user_id=user_id,
                    custom_api_key=user_api_key,
                ),
                timeout=outer_timeout,
            )
        except (asyncio.TimeoutError, TimeoutError):
            attempt = AdjudicationAttempt(
                proposal=None,
                failure="LLM_TIMEOUT",
                latency_ms=outer_timeout * 1000.0,
                rationale="Adjudication SLA exceeded; falling back to statutory policy.",
            )
        except Exception as exc:
            # Any agent fault on the money path must degrade to PENDING_REVIEW, never a 500 or a payout.
            log_debug_telemetry("adjudicator_unhandled_error", {"order_id": order_id, "error": type(exc).__name__})
            attempt = AdjudicationAttempt(proposal=None, failure="AGENT_INTERNAL_ERROR")
        outcome = apply_firewall(attempt.proposal, facts, failure=attempt.failure)

    result = merge_outcome(baseline, outcome, attempt, short_circuit)
    result["claim_reason"] = claim_reason
    result["claim_text"] = claim_reason
    if attempt and attempt.proposal:
        result["rationale"] = attempt.proposal.rationale
    result["evaluation_hmac"] = retention.reseal_evaluation(result)

    try:
        result["agent_judge_evaluation"] = build_deterministic_rubric_audit(result, "Firewalled adjudication audit")
    except Exception as exc:
        log_debug_telemetry("adjudication_audit_skipped", {"error": type(exc).__name__})
    return result
