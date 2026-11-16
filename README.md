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
