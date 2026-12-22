# Active Agents & Multi-Agent Swarm Architecture Audit

This document provides a comprehensive technical audit of the active autonomous multi-agent swarm, orchestration engine, and governance evaluators within the Agentic Commerce platform.

---

## 1. System Topology & Agent Matrix

The platform implements a unified production multi-agent architecture combining the `UnifiedReActLoop` execution engine, domain-specific specialist agents, declarative MCP ToolSpecs, Russell & Norvig's 5 agent paradigms, and a tighten-only statutory firewall. System-1 deterministic requests execute via sub-1ms intent classification (`IntentRouter`), while System-2 autonomous reasoning workflows are powered by OpenRouter tool-capable models (e.g. `meta-llama/llama-3.3-70b-instruct:free`, `google/gemini-2.0-flash-exp:free`, `mistralai/mistral-small-3.2-24b-instruct:free`).

```
                               ┌─────────────────────────────────────────────────────────┐
                               │                    Customer Query / API                 │
                               └────────────────────────────┬────────────────────────────┘
                                                            │
                                                            ▼
                               ┌─────────────────────────────────────────────────────────┐
                               │           IntentRouter (core/intent_router.py)          │
                               │      Fast-Path Intent Classification & Tool Planning    │
                               └──────┬──────────────────────┬────────────────────┬──────┘
                                      │                      │                    │
                                      ▼                      ▼                    ▼
                      ┌───────────────────────────────┐ ┌───────────────────────────────┐
                      │        UnifiedReActLoop       │ │     EmpathyResolutionAgent    │
                      │      (core/react_loop.py)     │ │(agents/empathy_resolution_    │
                      │  Autonomous ReAct Tool-Loop   │ │            agent.py)          │
                      └───────────────┬───────────────┘ └───────────────┬───────────────┘
                                      │                                 │
           ┌──────────────────────────┼────────────────────────┐        │
           ▼                          ▼                        ▼        ▼
┌─────────────────────┐    ┌─────────────────────┐    ┌───────────────────────────────┐
│    DealNegotiator   │    │    BundlePlanner    │    │   StatutoryFirewall & Judge   │
│(agents/deal_        │    │(retrieval/bundle_   │    │(services/statutory_firewall.py│
│ negotiator.py)      │    │  planner.py)        │    │ services/resolution_judge.py) │
│Cost Floor Bounded   │    │LLM Slot Constraints │    │Tighten-Only Statutory Bounds  │
│Milestone Tranches   │    │& 4-Hop Graph Checks │    │4-Pillar Deterministic Rubric  │
└─────────────────────┘    └─────────────────────┘    └───────────────────────────────┘
```

### Agent Inventory Matrix

| # | Agent Name | Source File | Paradigm / Architectural Pattern | Primary Responsibility | Key Inputs / Outputs | Primary Tools & Dependencies |
|---|------------|-------------|----------------------------------|------------------------|----------------------|------------------------------|
| 1 | `UnifiedReActLoop` | `core/react_loop.py` | Unified ReAct Execution Loop | Single canonical orchestration loop executing multi-step Thought-Action-Observation cycles across declarative MCP tools with strict caller identity binding. | Input: `query: str`, `AuthenticatedIdentity`<br>Output: `ReActResult` with trace, observations, and tool-grounded answer | `core/mcp_server.py`, `core/llm_provider.py`, `DbCheckpointStore` |
| 2 | `DealNegotiator` | `agents/deal_negotiator.py` | Contextual Autonomous Negotiator | Prices counter-offers, step-up quantity discounts, interest-free milestone splits and in-budget alternatives in code from real COGS reservation floors; a free AI model writes the customer reply. | Input: `DealContext` with item cost, list price, buyer offer, and loyalty tier<br>Output: `DealResult` with the code-priced deal and the customer message | `services/negotiation_guardrails.py`, `services/product_cost_repo.py`, OpenRouter LLM Provider |
| 3 | `BundlePlanner` | `retrieval/bundle_planner.py` | Constraint-Solving Bundle Architect | Decomposes bundle queries into semantic slot plans, retrieves candidate SKUs via pgvector/Pinecone (>= 35.0% noise gate), and validates 4-hop graph affinity. | Input: Natural language bundle intent, budget ceiling<br>Output: Multi-item bundle proposal with verified compatibility | `retrieval/knowledge_graph.py`, `retrieval/chroma_store.py`, `database/models.py` |
| 4 | `EmpathyResolutionAgent` | `agents/empathy_resolution_agent.py` | Cognitive Adjudicator & Empathy Explainer | Proposes claim resolutions and empathetic customer explanations in a single pass; bounded by the statutory firewall and post-validation output gate. | Input: Sanitized claim text, baseline statutory envelope, shopper trust profile<br>Output: `AdjudicationProposal` with decision, remedy, payout, and `customer_message` | `core/sanitization_proxy.py`, `services/statutory_firewall.py`, OpenRouter LLM Provider |
| 5 | `StatutoryFirewall` | `services/statutory_firewall.py` | Tighten-Only Statutory Guardrail | Pure code policy firewall that clamps proposed remedies to statutory limits, enforces expiration windows (24h perishable, 14d apparel, 30d trade-in), and fails closed. | Input: `AdjudicationProposal`, `StatutoryFacts`<br>Output: `FirewallOutcome` with bounded refund/store credit and override audit trail | Pure Python statutory invariants, Zero external dependencies |
| 6 | `ResolutionJudgeAgent` | `services/resolution_judge.py` | Agent-as-Judge Statutory Verifier | Audits post-firewall resolutions against a 4-pillar rubric (Policy Adherence, Math Consistency, Fraud Risk, Trade-in Validity) via deterministic statutory verification. | Input: Full resolution evaluation payload<br>Output: Rubric scores, overall verdict, and `audit_source = "deterministic_rubric"` | 4-Pillar Evaluation Rubric, `services/resolution_adjudication.py` |
| 7 | `IntentRouter` | `core/intent_router.py` | Deterministic & LLM Intent Classifier | Translates natural language queries into structured JSON intent objects, parameter extractions, and tool execution plans with sub-1ms fast-path routing. | Input: Query string, list of `ToolSpec`<br>Output: `IntentAnalysis` model with classified domain and tool plan | OpenRouter LLM (`response_format={"type": "json_object"}`) |

---

## 2. Core Orchestration Layer: UnifiedReActLoop (`core/react_loop.py`)

### 2.1 Architecture & Lifecycle
The `UnifiedReActLoop` replaces all legacy orchestrator shims with a single, resilient execution engine:
1. **Tool Invocation through MCP Protocol**: Tools execute strictly via `core/mcp_server.py::_execute_tool`, ensuring caller identity (`AuthenticatedIdentity`) is injected server-side and never spoofed in model arguments.
2. **Deterministic Step Budget**: Loops are constrained to a maximum of 6 steps (`MAX_REACT_STEPS = 6`), preventing infinite tool-call cycles. Stagnation detection halts loops repeating identical actions with `ACTION_STAGNATION_DETECTED`.
3. **Tool-Evidence Grounding Gate**: Final answers asserting pricing, inventory stock, or statutory return policies must reference authentic tool observations collected during the active trace. Ungrounded answers are rejected and retried with explicit feedback.
4. **State Persistence & Resumption**: Loop state persists to the database via `DbCheckpointStore`, allowing asynchronous workflows to pause for Human-In-The-Loop approval or resume after disconnects.

---

## 3. Autonomous Negotiation Layer: DealNegotiator (`agents/deal_negotiator.py`)

### 3.1 Reservation Price Floor & Margin Integrity
- **Real Cost Derivation**: Reservation prices derive from live `public.product_costs` records via `services/negotiation_guardrails.py::derive_reservation`. If cost data is missing or stock <= 3, the engine holds the full list price (`FLOOR_UNAVAILABLE`).
- **Code-Priced Deals**: `price_deal` decides the price and every option (concedes 50% / 70% / 85% of the list-to-floor gap over rounds 1 / 2 / 3+, counted by the server, and accepts an offer only at or above that round's counter, so the floor itself is never quoted or revealed by accept/reject probing). The AI model never sees the floor or cost; it only words the reply, which must quote only offered amounts. A busy or slow free model falls back to a fixed template with the same price.
- **Milestone Tranche Settlements**: For high-ticket items, interest-free multi-tranche split schedules are generated with an absolute statutory cap of ₹40,000 per transaction.
- **Confidentiality Gate**: Output text is screened via `confidential_figures_in` to guarantee internal cost figures, margins, or exact floor amounts are never leaked to the buyer.

---

## 4. Resolution & Retention Layer: Cognitive Adjudication & Statutory Firewall

### 4.1 Order of Authority
1. **Statutory Baseline Facts**: `RetentionService.evaluate_claim(skip_llm=True)` extracts order delivery timestamps, category rules, and security flags.
2. **Pre-LLM Short-Circuit**: Impossibilities (empty claims, expired perishable windows > 24h, high-risk fraud flags) fail closed immediately without LLM invocation.
3. **Cognitive Adjudication (`EmpathyResolutionAgent.adjudicate`)**: The LLM evaluates the defect description, product specs, and shopper trust score, proposing a structured remedy and a single-pass `customer_message`.
4. **Statutory Firewall (`services/statutory_firewall.py`)**: A pure code validator bounds the proposal. The firewall can only tighten (reduce payouts, enforce statutory caps, or escalate to `PENDING_REVIEW`). It can never loosen rules or grant unauthorized refunds.
5. **Deterministic Rubric Verification (`services/resolution_judge.py`)**: The post-firewall adjudication is audited against the 4-pillar rubric, producing a verified audit payload with `audit_source = "deterministic_rubric"`.
6. **Re-Sealing & Settlement**: The final outcome is cryptographically re-sealed via HMAC (`reseal_evaluation`), ensuring only tamper-proof firewalled resolutions can be executed via `/execute-action`.

---

## 5. Verification & Test Coverage

The multi-agent swarm is validated continuously through dedicated unit, integration, and E2E test suites:
- `tests/test_security.py`: Asserts strict Bearer JWT identity binding, expiration 401s, secret validation, PII proxying, and SSE tickets.
- `tests/test_checkout.py`: Validates milestone tranche splits, mandate creation, state-machine anti-double-dipping, and HMAC webhooks.
- `tests/test_react_loop.py`: Validates `UnifiedReActLoop` step limits, tool dispatch, identity overwrites, and answer verification.
- `tests/test_deal_negotiator.py`: Exercises LLM deal proposal synthesis, cost floor clamping, and confidential data redaction.
- `tests/test_negotiation_guardrails.py`: Tests reservation floor derivations, volume tiers, and milestone tranche limits.
- `tests/test_bundle_planner.py`: Validates slot planning, vector candidate retrieval, and 4-hop graph affinity checks.
- `tests/test_statutory_firewall.py`: Verifies statutory bounds, perishable exclusions, and tighten-only override logic.
- `tests/test_cognitive_adjudicator.py`: Tests cognitive adjudication, timeout fail-closed contracts, and HMAC re-sealing.
- `tests/test_resolution_adjudication.py`: Validates single-pass customer messaging, gate validation, and deterministic rubric audit generation.
- `tests/test_enterprise_12_pillars.py`: Asserts adherence to all 12 FAANG-grade enterprise architecture pillars.
