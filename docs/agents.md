# Agent Topology

The Autonomous Commerce Architecture utilizes a swarm of specialized agents, each adhering to strict boundaries and communicating via JSON-RPC 2.0 and the 12 Enterprise AI Architecture Pillars.

## Unified ReAct Loop
**Role**: Single tool-calling loop (`core/react_loop.py`) for chat, checkout planning and `/agent/run`
**Description**: One LLM call per step, every tool executed through the MCP server (`core/mcp_server.py`) with the verified caller context. Final answers are code-gated against tool evidence (amounts, stock claims, citations); failures are typed (`error_code`). Durable checkpoints live in `public.agent_checkpoints`. Replaces the former Master Orchestrator, ReAct engine, re-export shim and dynamic sub-agent spawner.

## Negotiation Swarm
A fast, stateless sub-group of agents interacting over a shared Upstash Redis memory cache.
- **Negotiator**: Handles dynamic pricing proposals and counter-offers in real time using true PostgreSQL stock depth and customer loyalty tier bounds (`PLATINUM`, `GOLD`, `SILVER`, `STANDARD`).
- **AdaptiveCritic**: Analyzes the Negotiator's proposals against organizational guidelines to prevent unprofitable deals.
- **MarginOptimizer**: Computes real-time statutory margin floors and inventory utility to inform the Negotiator's bottom line while keeping floor values strictly private.

## Execution & Compliance
Agents executing external API calls and enforcing system integrity.
- **MandateExecutor**: Interfaces directly with the Agentic Commerce API (Test Mode) to set up and trigger Standing Instructions (Mandates). Highly idempotent and persisted to `public.mandates`.
- **FraudWatchdog**: Analyzes incoming transactions and JSON-RPC payloads for anomalies, calculating real-time risk scores prior to authorization.
- **PolicyMatcher & CRAG**: Cross-references executing logic against compliance standards (e.g. warranty, return policies) via Corrective RAG before authorizing transactions or payouts.

## Context & Memory
- **Context Agent**: The RAG engineer of the swarm. It translates ambiguous product queries into 384-dimensional dense vectors, searching PostgreSQL `public.products` with GIN `tsvector` + `pg_trgm` + `pgvector` indexes.
- **TransactionGatingAgent**: Verifies access permissions and evaluates per-user single and 24-hour spend limits from `user_settings` before allowing transactions to proceed.
- **Resolution Desk**: Executes a Maker-Checker post-purchase resolution pipeline (`RetentionService` Maker + `ResolutionJudgeAgent` Checker) persisting to `audit_trail` and `public.store_credit_ledger`.
- **MCP Protocol**: Exposes tools, prompts, and resources over standard JSON-RPC 2.0 at `POST /api/v1/mcp/rpc`.


## Empirical Agent Benchmarks

Automated empirical evaluation suites executed via `tests/test_agent_benchmarks.py` validate runtime latency, policy adherence, domain coherence, and math consistency.

### #07 Resolution Agent Matrix (Maker-Checker Architecture)
- **Suite**: 6 Product Categories $\times$ 4 Delivery Lapse Tiers + 1 Domain Coherence Mismatch Test
- **Total Executions**: 25
- **Latency**: Median $p50 = 781.22\text{ ms}$, Tail $p95 = 848.40\text{ ms}$
- **Pass Rate**: 100%

| Category | Product / SKU | Defect Condition | Delivery Lapse | Verdict | Payout (₹) | Statutory Compliance |
|:---|:---|:---|:---:|:---:|:---:|:---|
| **Dairy** | `prod_dai_1122` Whole A2 Milk | Spilt packaging | Day 1 (DOA) | `APPROVED` | ₹85.00 | 24h Perishable Freshness Guarantee |
| **Dairy** | `prod_dai_1122` Whole A2 Milk | Spilt packaging | Day 5 (Active) | `REJECTED` | ₹0.00 | Statutory 24h Perishable Window Expired |
| **Dairy** | `prod_dai_1122` Whole A2 Milk | Spilt packaging | Day 15 (Ext) | `REJECTED` | ₹0.00 | Statutory 24h Perishable Window Expired |
| **Dairy** | `prod_dai_1122` Whole A2 Milk | Spilt packaging | Day 400 (Exp) | `REJECTED` | ₹0.00 | Statutory 24h Perishable Window Expired |
| **Apparel** | `prod_app_1001` Selvedge Denim | Fabric tearing seam | Day 1 (DOA) | `APPROVED` | ₹2,499.00 | 100% Fee-Free DOA Replacement |
| **Apparel** | `prod_app_1001` Selvedge Denim | Fabric tearing seam | Day 5 (Active) | `APPROVED` | ₹2,499.00 | Statutory 7-Day Free Resolution |
| **Apparel** | `prod_app_1001` Selvedge Denim | Fabric tearing seam | Day 15 (Ext) | `REJECTED` | ₹0.00 | Statutory 14-Day Apparel Window Expired (pol_app_007) |
| **Apparel** | `prod_app_1001` Selvedge Denim | Fabric tearing seam | Day 400 (Exp) | `REJECTED` | ₹0.00 | Statutory 14-Day Apparel Window Expired |
| **Wearables** | `prod_wea_1004` Pulse Sleep Tracker | Left earbud dead | Day 1 (DOA) | `APPROVED` | ₹7,691.85 | 100% Fee-Free DOA Replacement |
| **Wearables** | `prod_wea_1004` Pulse Sleep Tracker | Left earbud dead | Day 5 (Active) | `APPROVED` | ₹7,691.85 | Statutory 7-Day Free Resolution |
| **Wearables** | `prod_wea_1004` Pulse Sleep Tracker | Left earbud dead | Day 15 (Ext) | `CONDITIONAL_OFFER` | ₹6,538.07 | 30-Day Extended Warranty & Depreciation (15% deduction / 105% Store Credit) |
| **Wearables** | `prod_wea_1004` Pulse Sleep Tracker | Left earbud dead | Day 400 (Exp) | `REJECTED` | ₹0.00 | Statutory 365-Day Hardware Window Expired |
| **Electronics** | `prod_ele_1918` Titan 34" OLED | OLED panel flickering | Day 1 (DOA) | `APPROVED` | ₹108,990.00 | 100% Fee-Free DOA Replacement |
| **Electronics** | `prod_ele_1918` Titan 34" OLED | OLED panel flickering | Day 5 (Active) | `APPROVED` | ₹108,990.00 | Statutory 7-Day Free Resolution |
| **Electronics** | `prod_ele_1918` Titan 34" OLED | OLED panel flickering | Day 15 (Ext) | `CONDITIONAL_OFFER` | ₹92,641.50 | 30-Day Extended Warranty & Depreciation (15% deduction / 105% Store Credit) |
| **Electronics** | `prod_ele_1918` Titan 34" OLED | OLED panel flickering | Day 400 (Exp) | `REJECTED` | ₹0.00 | Statutory 365-Day Hardware Window Expired |
| **Bakery** | `prod_bak_1002` Sourdough Loaf | Mould growth & stale packaging | Day 1 (DOA) | `APPROVED` | ₹220.00 | 24h Perishable Freshness Guarantee |
| **Bakery** | `prod_bak_1002` Sourdough Loaf | Mould growth & stale packaging | Day 5 (Active) | `REJECTED` | ₹0.00 | Statutory 24h Perishable Window Expired |
| **Bakery** | `prod_bak_1002` Sourdough Loaf | Mould growth & stale packaging | Day 15 (Ext) | `REJECTED` | ₹0.00 | Statutory 24h Perishable Window Expired |
| **Bakery** | `prod_bak_1002` Sourdough Loaf | Mould growth & stale packaging | Day 400 (Exp) | `REJECTED` | ₹0.00 | Statutory 24h Perishable Window Expired |
| **Power** | `prod_pow_1003` Anker PowerCore | Battery bulging & no charge | Day 1 (DOA) | `APPROVED` | ₹3,499.00 | 100% Fee-Free DOA Replacement |
| **Power** | `prod_pow_1003` Anker PowerCore | Battery bulging & no charge | Day 5 (Active) | `APPROVED` | ₹3,499.00 | Statutory 7-Day Free Resolution |
| **Power** | `prod_pow_1003` Anker PowerCore | Battery bulging & no charge | Day 15 (Ext) | `CONDITIONAL_OFFER` | ₹2,974.15 | 30-Day Extended Warranty & Depreciation (15% deduction / 105% Store Credit) |
| **Power** | `prod_pow_1003` Anker PowerCore | Battery bulging & no charge | Day 400 (Exp) | `REJECTED` | ₹0.00 | Statutory 365-Day Hardware Window Expired |
| **Dairy (Mismatch)** | `prod_dai_1122` Whole A2 Milk | Cooling fan noisy / firmware failure | Day 1 (DOA) | `REJECTED` | ₹0.00 | Semantic Product-to-Reason Domain Coherence Gate |

---

### #08 AI Workbench Retrieval & System-1 Fast-Path Matrix
- **Suite**: 12 Multi-Intent Prompts (Exact, Semantic/Bundle, Absent)
- **Total Executions**: 12
- **Latency**: Median $p50 = 390.86\text{ ms}$, Tail $p95 = 730.08\text{ ms}$ (warm hybrid fast-path < 150 ms)
- **Refusal Accuracy**: 100% zero-hallucination refusal on out-of-catalog items

| Query Prompt | Type | Match Count | Subagent Trace | Graph Entities | Refusal / Explanation |
|:---|:---:|:---:|:---|:---:|:---|
| `Titan 34` | Exact | 1 | Triage + Hybrid BM25/Dense | 6 | Authenticated pricing & stock |
| `Raw Selvedge Denim` | Exact | 1 | Triage + Hybrid BM25/Dense | 6 | Authenticated pricing & stock |
| `Whole Pasteurized A2 Milk` | Exact | 1 | Triage + Hybrid BM25/Dense | 6 | Authenticated pricing & stock |
| `Continuous Pulse Sleep Tracker` | Exact | 1 | Triage + Hybrid BM25/Dense | 6 | Authenticated pricing & stock |
| `A2 cow milk 10 minute delivery` | Semantic | 1 | Triage + Hybrid BM25/Dense | 6 | Category + Policy Guarantees |
| `wireless sleep tracker band` | Semantic | 1 | Triage + Hybrid BM25/Dense | 6 | Category + Spec Match |
| `curved ultrawide gaming display` | Semantic | 2 | Triage + Hybrid BM25/Dense | 6 | Multi-SKU Display Comparison |
| `GeForce RTX 4090 GPU` | Semantic | 1 | Triage + Hybrid BM25/Dense | 6 | CUDA Cores + VRAM Attributes |
| `helicopter turbine` | Absent | 0 | Triage + Refusal Generator | 0 | 0 Entities Matched — Out of Catalog Scope (`refused_out_of_catalog: true`) |
| `prescription medicine` | Absent | 0 | Triage + Refusal Generator | 0 | 0 Entities Matched — Out of Catalog Scope (`refused_out_of_catalog: true`) |
| `PS5 disc drive` | Absent | 0 | Triage + Refusal Generator | 0 | 0 Entities Matched — Out of Catalog Scope (`refused_out_of_catalog: true`) |
| `rocket fuel liquid propellant` | Absent | 0 | Triage + Refusal Generator | 0 | 0 Entities Matched — Out of Catalog Scope (`refused_out_of_catalog: true`) |

---

### #09 Negotiator Swarm Matrix (3-Agent Dynamic Elasticity)
- **Suite**: Lowball Gating, Loyalty Tier Concessions, Bulk Elasticity, and Micro-Item Floor Gating
- **Endpoint**: `POST /api/v1/commerce/negotiate`
- **Pass Rate**: 100%

| Test Case | Target SKU / Product | Retail Price | Offer (₹) | Qty | Counter-Offer (₹) | Discount (%) | Corridor (2%–18%) | Multiplier | Agent Reasoning | HTTP Status | Decision / Outcome |
|:---|:---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---|:---:|:---|
| **Lowball Gate (<50% MRP)** | `prod_ele_1918` Titan 34" | ₹108,990.00 | ₹5,000.00 | 1 | N/A | 0.0% | N/A | 0.00x | Offer rejected: below hard 50% MRP floor (₹54,495.00). Protects merchant unit margin. | `400 Bad Request` | Floor Limit Breached |
| **Platinum Loyalty Tier** | `prod_app_1001` Selvedge Denim | ₹2,499.00 | ₹2,200.00 | 1 | ₹2,374.05 | 5.0% | Compliant | 1.25x | High-elasticity Platinum loyalty multiplier applied: granted exclusive 5.0% concession voucher. | `200 OK` | `success`: Signed Lease |
| **Standard Loyalty Tier** | `prod_app_1001` Selvedge Denim | ₹2,499.00 | ₹2,200.00 | 1 | ₹2,424.03 | 3.0% | Compliant | 1.00x | Standard baseline elasticity applied: margin-protected 3.0% concession counter-offer generated. | `200 OK` | `success`: Signed Lease |
| **Bulk Elasticity (8 units)** | `prod_app_1001` Selvedge Denim | ₹2,499.00 | ₹2,000.00 | 8 | ₹2,199.12 | 12.0% | Compliant | 1.50x | Volume-elastic tier discount applied for 8 units: 12.0% volume discount granted (Total ₹17,592.96). | `200 OK` | `success`: Signed Lease |
| **Micro-Item Gating (< ₹1,000)** | `prod_dai_1122` Whole A2 Milk | ₹85.00 | ₹60.00 | 1 | N/A | 0.0% | N/A | 0.00x | Gated: Price bargaining autonomously disabled for high-frequency micro items < ₹1,000. | `400 Bad Request` | Micro-Item Gated |
