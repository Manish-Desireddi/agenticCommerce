# Agentic Commerce

[![CI](https://github.com/Manish-Desireddi/agenticCommerce/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Manish-Desireddi/agenticCommerce/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-0052FF.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11+-141414.svg?logo=python)
![Next.js 16](https://img.shields.io/badge/Next.js-16-141414.svg?logo=next.js)

An AI shopping assistant for an Indian storefront. It searches a 10k-product catalog, plans bundles, negotiates price, takes payment through Razorpay and decides return and refund claims. It runs on free OpenRouter models.

The design rule throughout is **the model proposes, code decides**. Language models choose tools and write replies. Every number that moves money (a negotiated price, a refund amount, a stock count) is computed or bounded in code, and every answer is checked against what the tools returned.

Design detail: [docs/ACTIVE_AGENTS.md](docs/ACTIVE_AGENTS.md) (who decides what) and [docs/agents.md](docs/agents.md) (the limits code enforces, and the tests that hold them).

---

## How it works

```mermaid
graph TD
    UI["Next.js storefront and workbench"] -->|HTTPS, JWT| API["FastAPI"]

    API --> Loop["ReAct loop (core/react_loop.py)"]
    Loop --> Rot["Model rotation over free OpenRouter models"]
    Loop -->|"tool calls, caller identity enforced"| Tools["search, bundle, orders, policies, returns, negotiate, checkout"]
    Loop --> Verify["Answer check: amounts, stock and citations must match tool output"]

    API --> Nego["Negotiation: model picks the price above a per-round limit set in code"]
    API --> Res["Resolution: model proposes; statutory firewall can only tighten"]
    API --> Pay["Payments: signed order policy, price leases, conditional stock decrement"]

    RZP["Razorpay"] -->|"webhooks, HMAC"| Hooks["Exactly-once webhook ledger"]
    Recon["Reconciliation job"] -->|"captured payments"| RZP
    Hooks --> PG[("Supabase Postgres + pgvector")]
    Recon --> PG
    Pay --> PG
    Pay --> Redis[("Redis: holds, idempotency, attempt caps")]
```

**Shopping agent.** One ReAct loop owns every conversation. It allows at most 8 steps and stays inside an 80 s budget, so it finishes under the host's 100 s proxy limit. Tools run through the MCP server with the verified caller, and identity arguments from the model are stripped. Before an answer reaches the shopper it is checked against tool output: prices, stock, cited policies, and "we don't sell that" claims. A rejected answer goes back to the model with the reason. When every free model is busy or incoherent, the shopper is told so. There is no scripted fallback answer.

**Negotiation.** The model chooses accept, hold or counter, the price, any extras and the wording. Code sets the lowest price allowed each round: 50%, 70%, then 85% of the gap between list price and a floor derived from unit cost (`services/negotiation_guardrails.py`). The model never sees the cost or the floor. A reply is rejected, and another free model is asked, if it:
- prices outside [round limit, list];
- quotes an amount that isn't in the deal;
- mentions a limit, cost or margin.

The round comes from a server-side attempt counter, never from the client. An attempt no model could answer does not count as a round. An accepted price is issued as a signed lease that checkout honours only for the same user, item and quantity.

**Resolution.** Claim text is screened before the model sees it. The model's proposal then goes through a statutory firewall that can lower amounts or flip an approval to rejection or review, and can never raise a payout. Timeouts, provider errors and schema failures land in `PENDING_REVIEW` with no payout.

**Slow free models.** A stuck free model used to hold a shopper for up to 25 s before the next one was tried. `core/model_rotation.py` now asks a second model after 8 s and takes whichever usable reply comes first, never more than two at once. `core/model_health.py` keeps each model's recent speed in Redis, so a deploy or spin-down doesn't mean relearning which ones are quick. A visitor's own pick is never raced.

**Free-quota budget.** The store shares one free OpenRouter account, about 50 requests a day. `core/model_budget.py` replays a cached reply only for the exact same prompt. Prompts include live tool results, so a changed price or stock level always reaches a model, and every cached reply passes the caller's own check again. It also gives each visitor and IP a daily share of live calls; cache hits and visitors using their own key don't count. A similar-prompt cache was rejected on purpose: "under 10k" and "under 15k" embed almost the same.

**Payments.**
- `create-order` signs an HMAC over the amount, credit, gateway order, product and quantity, so `verify-payment` never trusts a client figure.
- Stock is decremented with a conditional `UPDATE ... WHERE stock_quantity >= qty` before any money is captured.
- Webhooks are applied exactly once through a `webhook_events` table keyed on Razorpay's event id.
- `scripts/reconcile_payments.py` compares captured payments with the order ledger and fixes what webhooks missed.

---

## Failure modes found and fixed

Each row was reproduced, fixed and covered by a regression test, except where noted.

| Failure | Real-world effect | Fix | Commit |
|---|---|---|---|
| Negotiation round taken from the request body | A first request with `"round": 3` got the largest concession straight away | Round derived from the server-side attempt counter | `50aed7a` |
| Stock lookup failure defaulted to 15 units | Holds granted against stock that may not exist (oversell) | Fail closed: 404 for an unknown SKU, 503 when the store is down; settlement refuses SKUs with no stock row | `50aed7a` |
| Idempotency results kept for 5 minutes | A UPI round-trip or mobile retry after 5 minutes could charge twice | Completed results kept 24 h; in-progress marker stays short | `50aed7a` |
| Webhook matched orders by Razorpay's order id, which no order row stored | `payment.captured` likely never settled an order in production | Gateway ids stored on orders, our order id sent in gateway notes | `50aed7a` |
| Webhook handled only successful captures | Failed payments kept stock held; refunds never reconciled; a late failure could follow a capture | `payment.failed`, `refund.*`, double-capture handling, stale-event guard | `50aed7a` |
| Shopper pays and closes the tab before verify | Money captured, no order | Reconciliation job: create, settle, link or refund; dry-run by default | `50aed7a` |
| First version of that job read instalment payments as double charges | It would have refunded every instalment; caught before it ran with `--apply` | Checkout payments identified by their notes; tranches and mandates excluded | `50aed7a` |
| A model column was never added to the production table | Every audit-trail insert failed from 2026-11-11 | Schema converged; `scripts/check_schema_drift.py` compares migrations and models with the live catalog | `b9c3e69` |
| `order_tranches` had row-level security off with full anon grants | Anyone with the public anon key could read and write it (it held no rows) | RLS and owner-only policies on every public table | `b9c3e69` |
| Migration runner re-ran every untracked file | Would have replayed order purges and a price-rewriting `UPDATE` on production | Runner is dry-run by default and refuses row-changing files unless named | `b9c3e69` |

---

## Evaluation

**Resolution adjudicator** (`scripts/run_resolution_eval.py`). This scores the live model against labelled cases in `data/eval/resolution_cases.json` and the 21 real-world claims in `data/eval/resolution_realworld_cases.json`. It reports:
- accuracy above a no-model floor;
- unsafe approvals (the exit-1 gate);
- paraphrase and trust-profile consistency;
- firewall override and fallback rates;
- an injection breakdown;
- p50/p95 latency and tokens per run, with Wilson 95% intervals on every rate.

`--transcript` writes the shopper-facing messages, and `scripts/judge_resolution_messages.py` scores them for empathy, next-step quality and scam handling. A live run binds a throwaway SQLite file and blanks external services, so it writes nothing to your database, Redis or Pinecone.

```bash
python scripts/run_resolution_eval.py --runs 3 --parity          # needs OPENROUTER_API_KEY; spends credits
python scripts/run_resolution_eval.py --render data/eval/resolution_report.json --md docs/resolution_eval.md
```

**Shopping agent** (`scripts/evaluate_agents_live.py`). This runs real shopper tasks against a deployed backend. It scores what the agent did (tools used, products shown), not its exact wording, and counts an honest "models are busy" separately from a wrong answer.

**Retrieval.** `data/eval/golden_eval_set.json` holds 120 labelled queries across 4 tracks, scored with nDCG@5 and MRR (`retrieval/evaluation.py`).

Baseline numbers for these three are not published yet.

---

## Operations

| Script | Purpose | Default |
|---|---|---|
| `scripts/reconcile_payments.py` | Captured Razorpay payments vs. orders: create, settle, link or refund; ambiguous cases go to review | Dry run; `--apply` to act. Exit 1 when something needs a human |
| `scripts/check_schema_drift.py` | Migrations and models vs. the live catalog (tables, columns, indexes, RLS, policies, triggers) | Read-only |
| `scripts/apply_supabase_migrations.py` | Apply pending migrations, one transaction each | Dry run; refuses row-changing files without `--allow-data`; `--baseline` records only drift-free files |

---

## Local setup

Prerequisites: Python 3.11+, Node.js 20+, PostgreSQL with pgvector (local or Supabase), Redis (local or Upstash).

```bash
git clone https://github.com/Manish-Desireddi/agenticCommerce.git
cd agenticCommerce
cp .env.example .env                       # DATABASE_URL, REDIS_URL, OPENROUTER_API_KEY, RAZORPAY_KEY_ID/SECRET, JWT_SECRET_KEY
cp frontend/.env.example frontend/.env.local

python -m venv .venv
source .venv/bin/activate                  # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
uvicorn main:app --reload --port 8000

cd frontend && npm install && npm run dev  # http://localhost:3000
curl http://localhost:8000/api/v1/health/live
```

Razorpay keys should be test-mode (`rzp_test_...`) outside production.

---

## API

All routes are under `/api/v1`.

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/auth/guest` | Guest shopper JWT |
| `POST` | `/commerce/chat` | Shopping agent (ReAct loop) |
| `POST` | `/commerce/negotiate` | Bounded price negotiation; returns a signed price lease |
| `POST` | `/commerce/create-order` | Gated order with signed policy and Razorpay order |
| `POST` | `/commerce/verify-payment` | Gateway signature check and settlement saga |
| `POST` | `/commerce/refund` | Gated refund of captured payments |
| `POST` | `/commerce/resolution/evaluate-claim` | Return and refund claim adjudication |
| `POST` | `/checkout/tranches/initiate`, `/verify` | Instalment (tranche) payments |
| `POST` | `/webhooks/razorpay` | HMAC-verified gateway events, exactly once |
| `POST` | `/mcp/rpc` | MCP JSON-RPC 2.0: `tools/list`, `tools/call` |
| `GET` | `/stream/a2a` | Server-sent agent activity for the caller |
| `GET` | `/models/budget` | Today's model reply cache hits, misses and per-visitor limits |
| `GET` | `/health/live`, `/health` | Liveness and dependency health |

---

## Tests

```bash
pytest tests/                                  # backend; CI on 8936384: 937 passed, 6 skipped
npm --prefix frontend run build                # production build
npx playwright test tests/e2e_storefront.spec.ts
```

`tests/conftest.py` replaces the LLM provider for every pytest test. Model quality is measured by the evaluation scripts above, not by the unit suite.

---

## Known limitations

- **Free models:** the store runs on free OpenRouter models, so latency and availability vary. The agent says so rather than answering from a script.
- **Quota cap per IP:** the per-IP part of the daily share trusts the proxy headers `api/rate_limiter.py` reads, which a client can set unless the host strips them.
- **Cache hit rate:** the hit rate depends on how often visitors ask the same thing; `GET /api/v1/models/budget` reports it, and no figure is published yet.
- **English-only embeddings:** `all-MiniLM-L6-v2` handles Hinglish and Devanagari queries poorly.
- **Test-mode payments:** Razorpay runs in test mode. Reconciliation is not yet scheduled as a cron job.

## License

[MIT](LICENSE). Copyright © 2026 Manish Kumar.
