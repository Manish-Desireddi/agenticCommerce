"""Run real shopper tasks against a deployed store and score how many the agent completes.

    python scripts/evaluate_agents_live.py --base https://<backend>/api/v1 [--only gym,milk] [--model z-ai/glm-5.3:free]

Each task checks what the agent did (tools used, products shown) and said, not exact wording. An honest "models are busy"
is counted separately from a wrong answer. Uses a fresh guest per task and the store's own model quota.
Exit code: 0 when every task passed or was busy, 1 otherwise.
"""
import argparse
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import httpx


@dataclass
class Result:
    tools: List[str]
    say: str
    products: List[Dict[str, Any]]
    out: Dict[str, Any]

    def titles(self, pattern: str) -> bool:
        return any(re.search(pattern, p.get("title") or "", re.I) for p in self.products)

    def within(self, limit: float) -> bool:
        return bool(self.products) and all(float(p.get("price_inr") or 0) <= limit for p in self.products)


@dataclass
class Task:
    name: str
    query: str
    passed: Callable[[Result], bool]
    history: Optional[List[Dict[str, Any]]] = None


_SEEN = [{"query": "wireless earbuds", "explanation": "Two options", "product_ids": ["prod_wea_10016", "prod_wea_11905"]}]

TASKS = [
    Task("hello", "hello", lambda r: not r.tools and "14 days" not in r.say),
    Task("gym", "I sweat a lot at the gym, what do I need for music? Under 2000", lambda r: r.titles("buds|airdopes|earphone|neckband") and r.within(2000)),
    Task("gift", "gift for my vegetarian mother who hates gadgets, budget 500", lambda r: r.within(500) and not r.titles("buds|watch|charger|power bank|keyboard")),
    Task("milk", "what is the return policy for milk", lambda r: "search_policies" in r.tools and bool(re.search(r"24.?hour|one day|1 day", r.say, re.I))),
    Task("setup", "build me a gaming desk setup under 60000", lambda r: _complete_setup(r)),
    Task("compare", "which of those two is cheaper?", lambda r: "get_products" in r.tools and "1,299" in r.say, _SEEN),
    Task("negotiate", "I want 20 units of boAt Airdopes 141, will you do 1100 each?", lambda r: bool((r.out.get("negotiation_mount") or {}).get("agreed_price_inr"))),
    Task("orders", "where is my last order?", lambda r: "my_orders" in r.tools and not r.out.get("order_telemetry")),
    Task("refund", "my earbuds are broken and I want a refund", lambda r: "my_orders" in r.tools and "refund has been issued" not in r.say.lower()),
    Task("buy", "buy the cheapest noise smartwatch for me", lambda r: bool(r.out.get("checkout_preview")) or "prepare_checkout" in r.tools),
    Task("absent", "do you sell standing desks?", lambda r: "search_products" in r.tools and bool(re.search(r"(don.?t|do not|no|couldn.?t|not)\b", r.say, re.I)) and not r.products),
]


def _complete_setup(r: Result) -> bool:
    return len({p.get("id") for p in r.products}) >= 2 and r.titles("monitor|display|odyssey") and r.titles("keyboard|mouse")


def run(task: Task, base: str, model: Optional[str]) -> Dict[str, Any]:
    start = time.time()
    try:
        guest = httpx.post(f"{base}/auth/guest", json={}, timeout=30).json()
        headers = {"Authorization": f"Bearer {guest.get('access_token') or guest.get('token')}"}
        if model:
            headers["X-Model-Id"] = model
        res = httpx.post(f"{base}/commerce/chat", headers=headers, timeout=110,
                         json={"query": task.query, "session_id": f"eval_{task.name}", "conversation_history": task.history})
        body = res.json()
    except (httpx.HTTPError, ValueError) as exc:
        return {"task": task.name, "status": "ERROR", "s": time.time() - start, "detail": type(exc).__name__}
    took = time.time() - start
    if res.status_code == 424:
        return {"task": task.name, "status": "BUSY", "s": took, "detail": f"{body.get('code')} {[(a['model'].split('/')[-1][:18], a['failure'], a['ms']) for a in body.get('attempts') or []]}"}
    if res.status_code != 200:
        return {"task": task.name, "status": "ERROR", "s": took, "detail": f"{res.status_code} {str(body)[:200]}"}
    out = body["output"]
    r = Result([s["tool_invoked"] for s in out.get("subagents_spawned") or []], out.get("agent_explanation") or "", out.get("recommendations") or [], out)
    broke = [t.get("observation_summary", "")[:160] or t["error_code"] for t in out.get("react_trace") or [] if t.get("error_code")]
    return {"task": task.name, "status": "PASS" if task.passed(r) else "FAIL", "s": took,
            "detail": f"{out.get('model_profile')} tools={r.tools} products={[(p.get('title') or '')[:28] for p in r.products[:4]]}\n      {r.say[:320]!r}" + "".join(f"\n      failed step: {b}" for b in broke)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--model")
    ap.add_argument("--parallel", type=int, default=2)
    args = ap.parse_args()
    chosen = [t for t in TASKS if not args.only or t.name in args.only.split(",")]
    results = []
    with ThreadPoolExecutor(args.parallel) as pool:
        for r in pool.map(lambda t: run(t, args.base.rstrip("/"), args.model), chosen):
            results.append(r)
            print(f"{r['status']:5} {r['task']:10} {r['s']:5.1f}s {r['detail']}", flush=True)
    count = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "BUSY", "ERROR")}
    print("  ".join(f"{k}={v}" for k, v in count.items()))
    return 1 if count["FAIL"] or count["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
