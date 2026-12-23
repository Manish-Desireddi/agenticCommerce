# Agent rules and how they are tested

The design (which agent decides what, and which free models answer) is in [ACTIVE_AGENTS.md](ACTIVE_AGENTS.md). This
page lists the limits code places on the agents and the tests that hold them in place.

Pytest replaces the model with scripted replies (`tests/conftest.py`), so these suites check code: rules, bounds,
ownership and failure paths. They say nothing about model quality or model latency. Those are measured live by
`scripts/run_resolution_eval.py` and `scripts/evaluate_agents_live.py`, whose baselines are not published yet.

## Returns and refunds (`services/statutory_firewall.py`)

The model proposes a decision and amounts. The firewall then applies these limits, and it can only tighten a decision:
lower an amount, or turn an approval into a rejection or a review.

| Rule | Value |
|---|---|
| Perishables (dairy, bakery) | Claim within 1 day of delivery |
| Apparel | 14 days |
| Cash refund window | 30 days |
| Store credit window | 90 days |
| Hardware warranty | 365 days |
| Store credit ceiling | 110% of the price paid |
| Minimum model confidence to approve | 0.50 |
| Fraud score that forces rejection | 0.60 |

A timeout, provider error, schema failure or tripped cost limit gives `PENDING_REVIEW` with zero payout.

`tests/test_agent_benchmarks.py::test_resolution_agent_benchmark_matrix` runs 6 categories (dairy, bakery, apparel,
wearables, power, electronics) at 4 delivery ages (1, 5, 15, 400 days) and asserts:

- past 365 days: rejected, zero payout;
- dairy and bakery after day 1: rejected, zero payout;
- apparel after day 14: rejected, zero payout;
- wearables, power and electronics at day 15: `CONDITIONAL_OFFER` at 85% of the price;
- a claim whose reason does not fit the product (a cooling-fan fault on milk): rejected, zero payout.

The boundaries are pinned separately in `tests/test_statutory_firewall.py`, and attack and paraphrase handling in
`tests/test_resolution_agent_hardening.py`.

## Negotiation (`services/negotiation_guardrails.py`, `agents/deal_negotiator.py`)

The model picks the outcome, price, extras and wording. Code bounds every number it proposes:

- The lowest price allowed each round is 50% of the gap between list price and the cost-derived floor in round 1,
  70% in round 2 and 85% after that. It always stays above the floor, so no sequence of offers reveals it. The model
  never sees the cost or the floor.
- The round comes from a per-user, per-item attempt counter (12 attempts an hour). An attempt no model could answer
  is refunded.
- A reply is rejected, and another free model is asked, if it prices outside [round limit, list], quotes an amount
  that is not in the deal, or mentions a limit, cost or margin. With no usable reply the shopper is told models are
  busy (HTTP 424); there is no template price.
- Offers below 50% of list price are refused with HTTP 400. Items with no unit cost on file hold list price.
- An accepted price is issued as a signed lease. Checkout honours it only for the same user, item and quantity.

Tests: `tests/test_negotiation_guardrails.py`, `tests/test_deal_negotiator.py` and `tests/test_negotiation_endpoint.py`.
The endpoint tests cover the floor never reaching the customer, slow and busy models, the attempt cap, and the
server-owned round. `tests/test_agent_benchmarks.py::test_negotiator_agent_matrix` checks the endpoint's status codes
for a low offer, a single unit and a bulk order.

## Shopping agent (`core/react_loop.py`)

- At most 8 steps and 80 s per message.
- Prices, stock and specs in the answer must match tool output. "We don't sell that" needs a search for that kind of
  product. A rejected answer goes back to the model with the reason, at most 3 times.
- Tools get the caller's identity from the server; identity arguments from the model are dropped.

`tests/test_agent_benchmarks.py::test_catalog_search_tool_finds_what_is_sold_and_nothing_else` checks 7 products the
store sells and 4 it does not ("helicopter turbine", "prescription medicine", "PS5 disc drive", "rocket fuel liquid
propellant"). See also `tests/test_react_loop.py`, `tests/test_model_rotation.py` and `tests/test_agent_isolation.py`.

## Data sent to models

- `core/pii_proxy.py` replaces emails, Indian mobile numbers, card numbers, PAN and Aadhaar numbers with tokens before
  every model call made through `llm_provider.generate`, and restores them in the reply.
- `core/sanitization_proxy.py` screens text passed between agents, and claim text before the returns agent sees it,
  for prompt-injection patterns.
