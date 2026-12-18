# Unified ReAct Orchestrator & Multi-Agent Swarm Profile

## Agent Overview
- **Name:** Unified ReAct Orchestrator (`UnifiedReActLoop`)
- **Source:** `core/react_loop.py`
- **Role:** Autonomous Multi-Tool Execution, Trace Streaming & MCP Governance
- **Engine:** Unified ReAct Loop backed by Cloud LLM Inference (OpenRouter Tool Fleet) with Cost Killswitch (`core/cost_killswitch.py`), SHA-256 Prompt Registry (`core/prompt_registry.py`), and Shadow Router (`core/shadow_router.py`).

## Core Architecture & Specialist Swarm
The platform executes through a single unified orchestration engine (`core/react_loop.py::UnifiedReActLoop`) coordinating domain-specific specialist agents bounded by deterministic code guardrails:
1. **Unified ReAct Loop (`core/react_loop.py`)**: Executes declarative MCP ToolSpec tool-calling cycles with strict `AuthenticatedIdentity` caller binding, tool-evidence verification on cited SKUs, and PostgreSQL `agent_checkpoints` persistence.
2. **Deal Negotiator (`agents/deal_negotiator.py`)**: Prices B2B and consumer deals in code from real product cost floors (the AI model only writes the reply) (`derive_reservation`), statutory milestone tranches (<= ₹40,000 ceiling), and confidential margin figure stripping (`services/negotiation_guardrails.py`).
3. **Bundle Architect (`retrieval/bundle_planner.py`)**: Dynamic LLM-driven slot decomposition, vector inventory matching (>= 35.0% noise gate), and NetworkX 4-hop compatibility verification with zero hardcoded bundle dictionaries.
4. **Cognitive Adjudicator & Empathy Agent (`agents/empathy_resolution_agent.py`)**: Synthesizes single-pass defect-aware resolution proposals and customer communications grounded in episodic trust and policy contexts.
5. **Tighten-Only Statutory Firewall (`services/statutory_firewall.py`)**: Post-adjudication pure code validator that strictly clamps payouts, enforces statutory window expirations (24h perishable dairy, 14d apparel, 30d hardware trade-in), and trips `PENDING_REVIEW` on timeout or invalid claims.
6. **Deterministic Statutory Rubric Judge (`services/resolution_judge.py`)**: 4-pillar maker-checker verification auditing policy grounding, arithmetic integrity, fraud risk, and trade-in validity (`audit_source = "deterministic_rubric"`).

## Input Schemas
- **User Query:** string (NFKC-normalized, bidi-stripped, PII-tokenized intent)
- **Identity:** `AuthenticatedIdentity` (Derived strictly from verified JWT tokens)
- **Context:** string (Optional session context packed via Dynamic Context Assembler)

## Tooling Boundaries & MCP Execution
The `UnifiedReActLoop` executes tools exclusively via `core/mcp_server.py::_execute_tool` using registered MCP specifications:
1. `vector_search` & `catalog_inventory` (Pinecone Serverless & pgvector hybrid retrieval)
2. `knowledge_graph` (NetworkX multi-hop relational DAG traversal)
3. `bundle_planner` (`retrieval/bundle_planner.py` constraint solver)
4. `deal_negotiation` (`agents/deal_negotiator.py` bounded counter-offers)
5. `resolution_adjudication` (`services/resolution_adjudication.py` firewalled claim processing)
6. `gated_checkout` (`agents/checkout_tools.py` with multi-tranche milestone settlements)

## Deterministic Invariants & Edge-Case Handling
- **Tool-Evidence Code Gate:** Final answers asserting price, stock, or policies require matching tool execution observations in the active trace.
- **Deterministic-First Intent Routing:** High-confidence single-intent queries resolve via `IntentRouter` without unnecessary LLM round-trips.
- **Fail-Closed Distributed Reliability:** Unreachable Upstash Redis or upstream model failures trigger typed HTTP 503 / PENDING_REVIEW states without synthetic degradations.
- **State Checkpointing:** Resumes execution seamlessly from the last recorded step in `agent_checkpoints` via `DbCheckpointStore`.
