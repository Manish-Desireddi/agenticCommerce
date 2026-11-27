# ADR 0001: The LLM proposes, the statutory firewall disposes

- Status: proposed (reconstructed)
- Date: 2026-11-27

This decision predates the record. The code was written first and this ADR was reconstructed afterwards from what the code does. It is not a contemporaneous account of the discussion, and the alternatives listed under Context are inferred, not recalled.

## Context

Post-purchase claims decide whether money leaves the business. The adjudicating model reads free text from the shopper, so its input is attacker-controlled, and its output is a payout. Two properties are needed at once: the model should handle the judgement calls a rule table cannot (is this defect plausible, does a policy exclusion apply), and no model output, however it was induced, should be able to exceed the statutory envelope.

Alternatives implied by the code layout: a rule engine with no model (no judgement on ambiguous claims), or a model whose output is applied as given (payout bounded only by the prompt).

## Decision

Split authority in two stages (`services/resolution_adjudication.py`, module docstring).

1. `EmpathyResolutionAgent.adjudicate()` (`agents/empathy_resolution_agent.py`) makes one greedy, non-degradable call (`temperature=0.0`, `DecodingProfile.GREEDY_DETERMINISTIC`, no retry) and returns an `AdjudicationProposal`. The claim text is sanitised first and placed in the envelope as the `claim_text` field, which the system prompt labels untrusted evidence. The proposal is schema-validated; a reply that fails validation is not a proposal.
2. `apply_firewall()` in `services/statutory_firewall.py` bounds the proposal with pure code: no I/O, no LLM, no clock. The module docstring states the contract: it can reduce amounts and flip a decision to `REJECTED` or `PENDING_REVIEW`; it never raises a payout and never turns a rejection into an approval.

What tighten-only means in `apply_firewall`:

- Window checks (perishable 1 day, apparel 14 days, warranty 365 days) and fraud flags run before the proposal is looked at, so they hold whatever the model said.
- A model `REJECTED` or `PENDING_REVIEW` is returned as such; only approving decisions reach the money rules.
- An approval with remedy `NONE` or confidence below `MIN_CONFIDENCE` (0.50) becomes `PENDING_REVIEW` (`APPROVAL_WITHOUT_REMEDY`, `LOW_CONFIDENCE`). An approval whose refund and store credit are both zero also becomes `PENDING_REVIEW` (`NO_REMEDY_AMOUNT`), except for the non-monetary remedies `REPLACEMENT` and `WARRANTY_REPAIR`, which are exempt.
- Refund is clamped to price minus fees and store credit to `STORE_CREDIT_CEILING_PCT` (110%) of price. When the remedy is exactly `REFUND`, a store-credit amount is dropped (`STORE_CREDIT_DROPPED_REMEDY_MISMATCH`); when it is exactly `STORE_CREDIT`, a refund amount is dropped (`REFUND_DROPPED_REMEDY_MISMATCH`). Under `REFUND_OR_STORE_CREDIT`, `REPLACEMENT` and `WARRANTY_REPAIR` no amount is dropped. Each change appends a code to `overrides`.
- `merge_outcome()` in `services/resolution_adjudication.py` records the proposal decision, final decision and override codes in the result, and the evaluation is re-sealed (`reseal_evaluation`) so `/execute-action` settles the firewalled outcome, not the proposal.

Only expired perishables and fraud-flagged claims skip the model (`short_circuit_reason`); invalid input and settled orders pass through (`passthrough_reason`). Everything else is adjudicated by the model.

## Consequences

- The worst a manipulated or wrong model can do on an approval is bounded by the price caps and window rules in code. That bound is testable without a model.
- The firewall is tighten-only, so it cannot correct a model that is too strict. A wrongly rejected claim stays rejected unless a human reviews it. Accuracy against the labels and over-rejection are therefore model-quality questions, measured by the live harness (ADR 0003), not guaranteed by the firewall.
- Bounding is by amount and state, not by correctness. An approval inside the caps and inside the window for a claim that should have been rejected passes the firewall. The `unsafe_approval` metric in the eval harness exists to measure that residual; it has not been measured yet (see ADR 0003).
- A non-monetary remedy (`REPLACEMENT`, `WARRANTY_REPAIR`) that carries refund or store-credit amounts keeps them, bounded only by the price caps. The firewall does not require the amounts to be zero for those remedies.
- The facts the firewall relies on (effective price, days since delivery, fraud flag) come from `RetentionService.evaluate_claim(skip_llm=True)`. An error there is outside what the firewall can catch.
- The 110% credit ceiling and the 0.50 confidence floor are constants in code; changing them is a code change, not configuration.
