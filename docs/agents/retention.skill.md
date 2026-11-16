# RetentionAgent Profile

## Agent Overview
- **Name:** RetentionAgent
- **Role:** Policy & Math Judgement (Maker-Checker Architecture)
- **Engine:** Maker Draft (`RetentionService`) paired with LLM Judge (`ResolutionJudgeAgent`)

## Input Schemas
- **User Request:** string (Claim description)
- **User Metadata:** object (LTV, Order History, days elapsed, seal status)
- **Store Policies:** Grounded Corrective RAG snippets (`SelfCorrectingRAG`)

## Tooling Boundaries
- Operates within a strict Maker-Checker pipeline:
  - Maker evaluates policy rules, depreciation rates, restocking fees, and eligible upgrade pathways.
  - `ResolutionJudgeAgent` independently grades policy adherence, payout math, fraud risk, and trade-in validity using structured JSON rubrics.
- Persists all executed settlements to PostgreSQL `audit_trail` and `public.store_credit_ledger`.

## Deterministic Edge-Case Handling
- **Failed Math Output:** Structured Pydantic validation rejects ungrounded or non-positive payouts; disputes failing validation are routed to human review or safe rejection.
- **Uncaptured Orders:** For orders without a settled Razorpay payment ID, instant gateway refunds are disabled, permitting only Store Credit or Replacement.
