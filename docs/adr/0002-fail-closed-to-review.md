# ADR 0002: Adjudication failures fail closed to PENDING_REVIEW with zero payout

- Status: proposed (reconstructed)
- Date: 2026-11-27

This decision predates the record. The code was written first and this ADR was reconstructed afterwards from what the code does. It is not a contemporaneous account of the discussion.

## Context

The adjudicator depends on a remote model, a cost killswitch and a claim-text screen. Any of them can be unavailable or refuse, and the claim endpoint sits on a money path. When the automated decision cannot be made, the system has three options: reject (the shopper loses a claim the system never judged), approve (money leaves without a decision), or hand it to a person.

## Decision

Every adjudication failure produces no proposal, and `apply_firewall(None, facts, failure=...)` (`services/statutory_firewall.py`) returns `PENDING_REVIEW` with zero refund and zero store credit and appends the failure code to `overrides`.

Failure codes produced by `EmpathyResolutionAgent.adjudicate()` (`agents/empathy_resolution_agent.py`), each with an entry in `FAILURE_TAXONOMY`:

- `CLAIM_TEXT_UNSAFE`: the sanitiser (`sanitize_claim_text`) flagged the claim text; the model is not called.
- `COST_KILLSWITCH_ACTIVE`: the spend tier is not normal; the model is not called.
- `KILLSWITCH_UNAVAILABLE`: the killswitch backend could not be read. Spend control that cannot be verified is treated as engaged, so the model is not called.
- `LLM_TIMEOUT`: the per-call timeout (`CALL_TIMEOUT_S`, 1.8 s) elapsed.
- `LLM_ERROR`: the provider raised.
- `SCHEMA_INVALID`: the reply was not valid JSON or failed `AdjudicationProposal` validation.
- `AGENT_INTERNAL_ERROR`: an exception while sanitising or building the envelope.

`adjudicate_claim()` in `services/resolution_adjudication.py` adds two outer guards: an `asyncio.wait_for` with `OUTER_TIMEOUT_GRACE_S` (0.25 s) of slack that yields `LLM_TIMEOUT` if the agent hangs, and a catch-all that yields `AGENT_INTERNAL_ERROR` so an agent fault never becomes a 500 or a payout. The grace exists because equal budgets raced and the outer timeout discarded the agent's own failure code (comment above `OUTER_TIMEOUT_GRACE_S`).

Adjudication does not retry; the `adjudicate()` docstring says "Never retries (money path)". `FailureDiagnosis.retryable` tells an operator whether resubmitting later can change the outcome.

A failure stays distinguishable from a decision: `merge_outcome()` writes `adjudication.failure` and a diagnostics block, and the eval runner reports `fallback_rate_by_code` and a separate `accuracy_non_fallback_runs` (`scripts/run_resolution_eval.py`), so failures are not silently counted as model behaviour.

Order matters inside `apply_firewall`: window violations and fraud flags are evaluated before the `proposal is None` branch. A claim outside its window, or with a fraud score above `FRAUD_REJECT_SCORE`, is rejected even when the model also failed; failure only decides the outcome of claims that would otherwise reach the model.

## Consequences

- No outage, timeout, budget event or malformed reply can produce a payout. The failure path pays nothing by construction.
- Provider availability becomes a staffing cost: every failure creates a manual review. A provider outage or an exhausted budget converts claim volume into specialist workload.
- Review is the only exit, and this code does not provide one. The shopper is told a specialist will follow up (`_customer_text` in `services/resolution_adjudication.py`), but nothing in the adjudication path enqueues the case; no review-case model or queue exists in the repository, and this gap is not tracked anywhere else in it. A fail-closed state that nobody picks up is a silent denial.
- One message covers every cause. The firewall's reason text for `proposal is None` is "SYSTEM_TIMEOUT: Automated adjudication was unavailable", including for `CLAIM_TEXT_UNSAFE`, so the stored `rejection_reason` is misleading for an injection-screen hit; the precise code is only in `overrides` and `adjudication.failure`.
- Over-blocking exists upstream of the model. `RetentionService.evaluate_claim` rejects any claim containing "ignore", "system prompt", "override", "drop table" or "instruction" by substring (`services/retention_service.py`, the "Adversarial Prompt Injection Defense" block) before the adjudicator runs. That returns `INVALID_INPUT` (a rejection), not `PENDING_REVIEW`, so a legitimate claim that uses one of those words is rejected rather than reviewed. This gap is not tracked anywhere else in the repository and sits outside the fail-closed path this ADR describes.
- The eval harness keeps these layers apart: `injection_breakdown` counts `blocked_pre_llm` separately from `model_resisted`, so deterministic screens are not credited to the model.
