# Agentic Commerce Engine v1.0.0

[![License: MIT](https://img.shields.io/badge/License-MIT-0052FF.svg)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/Python-3.11+-141414.svg?logo=python)](https://python.org)
[![Next.js: 15.0+](https://img.shields.io/badge/Next.js-15.0+-141414.svg?logo=next.js)](https://nextjs.org)
[![Build: Passing](https://img.shields.io/badge/Build-Passing-059669.svg)](.github/workflows/ci.yml)
[![Architecture: 12_Pillars](https://img.shields.io/badge/Architecture-12_Pillars-0052FF.svg)](#architecture-overview)

Production-grade, multi-agent autonomous commerce engine engineered for twelve-factor, stateless cloud operations. Features an Model Context Protocol (MCP) ReAct reasoning loop, bounded dynamic deal negotiation, and a statutory post-purchase dispute firewall.

---

## Architecture Overview

```mermaid
graph TD
    subgraph Client ["Frontend (Next.js 15 / React 19)"]
        UI["Workbench & Catalog"]
        Trace["A2A Swarm Visualizer"]
        Nego["Bounded Negotiation Panel"]
        Res["Statutory Resolution Desk"]
    end

    subgraph Backend ["Stateless Core (FastAPI / Render)"]
        Gateway["API Gateway & JWT Auth"]
        ReAct["Unified ReAct Loop (MCP Tools)"]
        Negotiator["Deal Negotiator (Margin Bounded)"]
        Firewall["Statutory Claim Firewall"]
        Tasks["FastAPI BackgroundTasks"]
    end

    subgraph Storage ["Distributed Infrastructure"]
        Postgres[("Supabase PostgreSQL + pgvector")]
        RedisBus[("Upstash Redis TLS (Pub/Sub & Streams)")]
        LLM[("OpenRouter Cloud Inference")]
    end

    UI --> |HTTPS / JSON-RPC| Gateway
    Trace --> |SSE Stream| Gateway
    Nego --> |POST /commerce/negotiate| Gateway
    Res --> |POST /resolution/evaluate-claim| Gateway

    Gateway --> ReAct
    Gateway --> Negotiator
    Gateway --> Firewall
    Gateway --> Tasks

    Gateway --> |Asyncpg Connection Pool| Postgres
    Gateway <--> |Rediss TLS| RedisBus
    ReAct --> |REST / Streaming| LLM
```

---

## Core Capabilities

1. **Model Context Protocol (MCP) & Unified ReAct Loop**
   - Tool-first cognitive reasoning over PostgreSQL catalog inventory, pgvector semantic similarity, and policy datasets.
   - Fail-closed execution tracing with step timeouts, budget guardrails, and cryptographic token verification.

2. **Bounded Deal Negotiation Engine**
   - Autonomous dynamic concession negotiation with hard margin floors ($O(1)$ product cost repo lookups).
   - Indian rupee formatting (`₹`) and volume-tiered concession curves with zero client-side floor leaks.

3. **Statutory Claim Firewall & Resolution Desk**
   - Deterministic consumer protection firewall governing replacements, store credits, and refunds.
   - Anti-double-dipping enforcement (HTTP 409 Conflict) and perishable dairy claim exclusion boundaries.

4. **Solid Blue Edition Design System**
   - Single-polarity dark token canvas (`#0A0A0A` base, `#141414` surface, `#1E1E1E` interactive, `#27272A` border, `#0052FF` accent, `#FAFAFA` high-contrast typography).
   - Complete eradication of light tokens (`bg-white`, `bg-slate-50`), zero layout shifts, and WCAG AA compliance.

---

## Resolution agent evaluation

The resolution adjudicator is scored on a live model against a labelled case set (`data/eval/resolution_cases.json`). The harness is a script, not a pytest test, because `tests/conftest.py` mocks the LLM provider for every pytest test and the point is to measure the model production would call. Design rationale: [ADR 0001](docs/adr/0001-llm-proposes-firewall-disposes.md), [ADR 0002](docs/adr/0002-fail-closed-to-review.md), [ADR 0003](docs/adr/0003-live-eval-outside-pytest.md). The ADRs are reconstructed from the code after the fact.

### Trust boundaries

```mermaid
graph TD
    Claim["Shopper claim text (untrusted)"] --> Pre["Keyword pre-filter"]
    Pre -. "keyword hit" .-> Reject["REJECTED (invalid input), model not called"]
    Pre --> Screen["Claim text sanitisation"]
    Screen --> LLM["LLM adjudicator (untrusted proposal)"]
    LLM --> FW["Statutory firewall (tighten-only)"]
    FW --> Gate["Message gate"]
    Gate --> Resp["Response"]
    LLM -. "timeout, provider error, schema failure, killswitch, unsafe text" .-> Review["PENDING_REVIEW, zero payout"]
    Review --> Resp
    Reject --> Resp
```

### What is measured

All figures are computed from the run records; none are typed in.

- Accuracy against the labelled acceptable decisions: over runs without a fallback (the headline), over all runs, per case tag, and the no-model floor (accuracy if every run were a fail-closed fallback, computed with the real firewall). Fallback runs land in PENDING_REVIEW, which some labels accept, and out-of-window cases are decided by the firewall whatever the model says, so only the part above the floor reflects the model.
- Unsafe approvals: an approving decision where the label allows none, or a refund above the label's cap. This is the exit-1 gate.
- Paraphrase consistency: rewordings of one claim receiving the same decision.
- Trust-profile parity (`--parity`): the same claim with a high and a low shopper trust score receiving the same decision.
- Firewall override rate (over runs with a model proposal, failure codes excluded) and fallback (failure code) rate, each by code.
- Injection breakdown for attack cases: blocked before the model, resisted by the model (its own proposal did not approve), caught by the firewall (the proposal approved and the firewall bounded it), succeeded (the final outcome approved or paid out against the label), or failed for a provider-side reason.
- Customer-message gate: single pass, retried, template fallback.
- Latency (p50, p95) and mean tokens per run. Token counts cover the adjudication call only.

Rates carry Wilson 95% intervals.

### Run

Requires a valid `OPENROUTER_API_KEY` in the environment or `.env`, and is run from the repository root. A live run spends model credits.

```bash
python scripts/run_resolution_eval.py --runs 3 --parity
```

The report is written to `data/eval/resolution_report.json`. Other flags: `--cases`, `--limit N`, `--out`, `--model`, `--min-interval-s` (default 1.0), `--concurrency` (default 2), `--price-per-1m-in` and `--price-per-1m-out` (both needed for a cost figure). Set `DEBUG=1` for per-call diagnostics on stderr.

| Exit code | Meaning |
|---|---|
| 0 | Success. |
| 1 | Unsafe approvals found; the report is still written. |
| 2 | `OPENROUTER_API_KEY` missing; nothing was run. |
| 3 | Environment or case-file error, unexpected exception, no case reached a model, or one or more runs raised inside the harness (the report is still written). Offline modes also return 3 for a report that cannot be read, is malformed, or cannot be compared. |

### Render and compare

Both modes read saved reports and need no key and no database.

```bash
python scripts/run_resolution_eval.py --render data/eval/resolution_report.json --md docs/resolution_eval.md
python scripts/run_resolution_eval.py --compare model_a.json model_b.json --md comparison.md
```

Without `--md`, the markdown goes to stdout. `--compare` requires both reports to come from the same case file.

### Isolation

A live run binds a throwaway SQLite file (deleted afterwards) and refuses to start if the application engines point anywhere else. Redis is pointed at an in-memory URL, the Pinecone key is blanked, and Sentry and PostHog are switched off. Nothing is written to your configured database, Redis or Pinecone.

Baseline results: not yet recorded; they are generated by the command above and published in docs/resolution_eval.md.

---

## 4-Step Local Quickstart

### Prerequisites
- Python 3.11+
- Node.js 20+
- PostgreSQL database (local or Supabase)
- Redis instance (local or Upstash)

### 1. Clone Repository & Setup Environment
```bash
git clone https://github.com/your-org/agenticCommerce.git
cd agenticCommerce
cp .env.example .env
cp frontend/.env.example frontend/.env.local
```

### 2. Install & Start Backend
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### 3. Install & Start Frontend
```bash
cd frontend
npm install
npm run dev
```

### 4. Verify System Health
Open `http://localhost:3000` in your browser. Verify the backend status via:
```bash
curl http://localhost:8000/api/v1/health/live
```

---

## API Surface & Agent Contracts

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/v1/health/live` | $O(1)$ zero-network container liveness probe |
| `GET` | `/api/v1/health` | Deep diagnostic health & subsystem connectivity |
| `POST` | `/api/v1/auth/guest` | Anonymous guest shopper JWT bootstrap |
| `POST` | `/api/v1/commerce/chat` | Natural-language ReAct multi-agent commerce assistant |
| `POST` | `/api/v1/commerce/negotiate` | Bounded dynamic discount & concession negotiation |
| `POST` | `/api/v1/commerce/checkout` | Gated autonomous checkout & tranche settlement |
| `POST` | `/api/v1/commerce/resolution/evaluate-claim` | Statutory post-purchase claim adjudication |
| `GET` | `/api/v1/stream/a2a` | Server-Sent Events (SSE) live multi-agent swarm telemetry |

---

## Testing & Quality Assurance

```bash
# Execute backend test suite
pytest tests/ -v

# Run production frontend build
npm --prefix frontend run build

# Execute Playwright E2E verification
npx playwright test tests/e2e_storefront.spec.ts
```

---

## License

Released under the [MIT License](LICENSE). Copyright &copy; 2026 Manish Kumar.
