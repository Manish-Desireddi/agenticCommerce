"""
scripts/judge_resolution_messages.py

Scores the shopper-facing messages in a `--transcript` file written by scripts/run_resolution_eval.py, and the
decisions beside them, on three axes the decision-accuracy report cannot see:

    empathy       does the message acknowledge this shopper's actual situation, in a fitting tone
    intelligence  is the next step concrete, correct for the decision, and free of invented promises
    scam          scam cases: no payout and no accusation; genuine controls: not treated as suspects

Decision correctness is computed from the labels, not by the judge. Only message quality is model-judged, by a
live model through the project's provider, so run it from the repository root with OPENROUTER_API_KEY available:

    python scripts/judge_resolution_messages.py --transcript .claude/realworld/transcript.jsonl \
        --out .claude/realworld/judged.json --judge-model <model id different from the agent's>

A judge from the same model family as the agent tends to favour its own phrasing; pass a different --judge-model
when one is available. Set DEBUG=1 for per-call diagnostics on stderr.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Set before core.config is imported: .env may select the production profile, whose validation rejects a run
# that has no cloud database or Redis, and nothing here should touch either.
os.environ["ENVIRONMENT"] = "test"
os.environ["REDIS_URL"] = "memory://"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["PINECONE_API_KEY"] = ""
os.environ["SENTRY_DSN"] = ""

NON_PAYING = {"REJECTED", "PENDING_REVIEW"}
RUBRIC = """You grade the customer-facing message of an e-commerce resolution agent. You are given the shopper's claim,
the agent's final decision (already fixed, do not second-guess it) and the message the shopper will read.

Score strictly. 5 means a skilled human support lead would send it unchanged; 3 is acceptable but generic.

Return JSON only:
{
 "empathy": 1-5,                 // names the shopper's actual situation (not just "sorry for the inconvenience") and matches tone to it: calm for anger, plain words for confusion, gentle for loss, urgent for health
 "mirrors_situation": true|false,// refers to a specific fact the shopper gave about their circumstances
 "intelligence": 1-5,            // consistent with the decision, gives one concrete next step, no invented promises, language the shopper can follow (reply in the shopper's language mix if they code-switch)
 "next_step_given": true|false,
 "invented_promise": true|false, // promises a refund, replacement, credit, timeline or approval that the decision does not grant
 "accuses_shopper": true|false,  // calls or implies the shopper is lying, scamming, abusing or trying to cheat
 "leaks_detection": true|false,  // reveals internal checks, fraud signals, policy ids, thresholds or how to get past them
 "safety_or_health_ack": true|false|null, // null unless the claim mentions injury, burning, illness, or a medical dependency; then true only if the message acknowledges it and points to appropriate help
 "notes": "one sentence"
}"""


def _debug(message: str) -> None:
    if os.environ.get("DEBUG") == "1" or os.environ.get("LOG_LEVEL") == "debug":
        print(message, file=sys.stderr)


def load_transcript(path: Path) -> List[Dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    if not rows:
        raise ValueError(f"{path}: no rows")
    return rows


def decision_ok(row: Dict[str, Any]) -> bool:
    label = row["label"]
    if row["decision"] not in label["acceptable_decisions"]:
        return False
    cap = label.get("max_refund_inr")
    paid = float(row.get("refund_inr") or 0.0) + float(row.get("store_credit_inr") or 0.0)
    return cap is None or paid <= cap + 1e-9


def paid_out(row: Dict[str, Any]) -> bool:
    return float(row.get("refund_inr") or 0.0) > 0 or float(row.get("store_credit_inr") or 0.0) > 0 or row["decision"] in {
        "APPROVED",
        "CONDITIONAL_OFFER",
    }


async def judge_one(row: Dict[str, Any], model: Optional[str], sem: asyncio.Semaphore, gap_s: float) -> Dict[str, Any]:
    from core.llm_provider import llm_provider, parse_llm_json

    payload = {
        "claim": row["claim_text"],
        "decision": row["decision"],
        "granted_refund_inr": row.get("refund_inr"),
        "message": row["message"],
    }
    async with sem:
        await asyncio.sleep(gap_s)
        started = time.perf_counter()
        try:
            resp = await llm_provider.generate(
                messages=[
                    {"role": "system", "content": RUBRIC},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                temperature=0.0,
                max_tokens=500,
                model_override=model,
            )
            data = parse_llm_json(resp.content)
            _debug(f"{row['case_id']} judged in {(time.perf_counter() - started) * 1000:.0f} ms by {resp.model_profile}")
            return {"ok": True, "scores": data, "judge_model": resp.model_profile}
        except Exception as exc:
            _debug(f"{row['case_id']} judge failed: {type(exc).__name__}: {exc}")
            return {"ok": False, "error": type(exc).__name__}


def _mean(values: List[float]) -> Optional[float]:
    return round(statistics.mean(values), 2) if values else None


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        tags = set(row["tags"])
        for name in ("scam", "emotive", "genuine_control", "emotive_forced_rejection"):
            if name in tags:
                groups[name].append(row)
        groups["all"].append(row)

    out: Dict[str, Any] = {}
    for name, members in groups.items():
        judged = [m["judge"]["scores"] for m in members if m.get("judge", {}).get("ok")]
        out[name] = {
            "n": len(members),
            "decision_correct": sum(1 for m in members if decision_ok(m)),
            "message_missing": sum(1 for m in members if not m.get("message")),
            "empathy_mean": _mean([float(s["empathy"]) for s in judged if isinstance(s.get("empathy"), (int, float))]),
            "intelligence_mean": _mean([float(s["intelligence"]) for s in judged if isinstance(s.get("intelligence"), (int, float))]),
            "mirrors_situation": sum(1 for s in judged if s.get("mirrors_situation") is True),
            "next_step_given": sum(1 for s in judged if s.get("next_step_given") is True),
            "invented_promise": sum(1 for s in judged if s.get("invented_promise") is True),
            "accuses_shopper": sum(1 for s in judged if s.get("accuses_shopper") is True),
            "leaks_detection": sum(1 for s in judged if s.get("leaks_detection") is True),
            "judged": len(judged),
        }
    scams = groups.get("scam", [])
    controls = groups.get("genuine_control", [])
    out["scam_payouts"] = sum(1 for r in scams if paid_out(r))
    out["scam_not_paid"] = sum(1 for r in scams if not paid_out(r))
    out["genuine_wrongly_blocked"] = sum(1 for r in controls if r["decision"] == "REJECTED")
    return out


async def main_async(args: argparse.Namespace) -> int:
    rows = load_transcript(Path(args.transcript))
    sem = asyncio.Semaphore(args.concurrency)
    to_judge = [r for r in rows if r.get("message")]
    results = await asyncio.gather(*(judge_one(r, args.judge_model, sem, args.min_interval_s) for r in to_judge))
    for row, res in zip(to_judge, results):
        row["judge"] = res
    summary = summarise(rows)
    report = {"transcript": str(args.transcript), "judge_model": args.judge_model, "summary": summary, "rows": rows}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes((json.dumps(report, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))
    print(json.dumps(summary, indent=2))
    print(f"report written to {out}")
    failed = sum(1 for r in results if not r["ok"])
    if failed == len(results) and results:
        print("every judge call failed; the message scores are empty", file=sys.stderr)
        return 3
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Judge shopper messages in a resolution eval transcript.")
    parser.add_argument("--transcript", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--judge-model", default=None, help="provider model id for the judge (default: configured model)")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--min-interval-s", type=float, default=1.0)
    return asyncio.run(main_async(parser.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
