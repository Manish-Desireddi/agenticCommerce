# The store's agents

One shopping agent handles every chat message. It decides what the shopper needs, picks tools, and hands specialist
work to three other agents. Code sets limits and checks facts; it does not write answers or pick a route.

```
shopper -> /commerce/chat -> Shopping agent (core/react_loop.py)
                               |-- search_products, get_products, goes_well_with
                               |-- my_orders, search_policies, prepare_checkout
                               |-- bundle_planner (finds the parts the agent names, retrieval/bundle_planner.py)
                               |-- negotiate_price -> Negotiator    (agents/deal_negotiator.py)
                               `-- check_return    -> Returns agent (agents/empathy_resolution_agent.py)
```

| Agent | The model decides | Code enforces |
|---|---|---|
| Shopping agent | Which tools, in what order, when to stop, what to recommend, which parts make up a set | Prices, stock and specs must come from a tool result; "we don't sell that" needs a search for that kind of product; a set stays within its budget; 8 steps, 80s |
| Negotiator | Accept, hold or counter; the price; extras; wording | A lowest price per round (50 / 70 / 85% of the gap to the cost floor). The model never sees cost or floor |
| Returns agent | Outcome, remedy, amounts, wording | Windows: perishables 24h, apparel 14 days, refunds 30, store credit 90, warranty 365. Amount caps, fraud flags |

The Agent Activity page and `/architecture/message-bus` show the caller's own steps, taken from saved runs.

## Free models (`core/model_rotation.py`)

Every agent asks through `ask_model`. It ranks the free models OpenRouter lists by recent failures, size and speed, and
moves to the next one when a model is busy or gives something unusable. If a model hasn't answered after 8 s, a second one
is asked as well and the first usable reply wins; at most two run at once. Speeds are kept in Redis
(`core/model_health.py`), so a restart doesn't start from nothing. An unusable reply is sent back once with
the reason. A visitor's own pick is retried but never swapped or raced. The negotiator and the returns agent
start with whichever model last answered in the same request.

If nothing works, `AgentUnavailable` becomes HTTP 424 with a message for the shopper. There is no scripted answer, no
template price and no invented review. The one text kept from code: when a claim is rejected by a time limit and no model
can phrase it, the rule itself is shown.

OpenRouter's free tier allows about 20 requests a minute, plus a daily total for the whole account: 50, or 1,000 once the
account has bought $10 of credit. One chat message uses 1 to 6 requests.

To make that last, `core/model_budget.py` sits in front of every model call:
- **Reply cache.** A reply is reused only for the exact same prompt, temperature, token limit and pinned model.
  Prompts carry live tool results, so a changed price or stock level never gets an old answer. A cached reply goes
  through the caller's own check again, and the shopping agent evicts any reply its answer check rejects. There is
  no similar-prompt cache: "under 10k" and "under 15k" embed almost alike.
- **Daily share.** Each signed-in visitor gets 25 live calls a day and each IP 75, so minting new guests does not
  escape the cap. Cache hits and visitors using their own key are not counted. Over the cap, the visitor is told
  and pointed to adding their own free key.
- Both fail open if Redis is down. `GET /api/v1/models/budget` shows today's hits, misses and hit rate.

## What the model can't do

It cannot place an order, take money, issue a refund or act for anyone but the signed-in caller. Tools receive the
caller's identity from the server, and saved runs resume only for their owner.

## Checking it

- `tests/test_react_loop.py`, `test_model_rotation.py`, `test_deal_negotiator.py`, `test_cognitive_adjudicator.py`,
  `test_bundle_planner.py`, `test_agent_isolation.py`: limits, repair, rotation, ownership (scripted models).
- `scripts/evaluate_agents_live.py --base <api>`: eleven real shopper tasks against a deployment, scored pass, fail or busy.
  Uses about 35 model requests.
