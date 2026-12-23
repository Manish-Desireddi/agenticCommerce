"""
scripts/run_resolution_eval.py

Scores the real resolution adjudicator on a live model against the labelled case set and writes a JSON report.

This is a script and not a pytest test on purpose: tests/conftest.py mocks the LLM provider for every pytest test,
and the point here is to measure the model that production would call. Run it from the repository root so the
project's `.env` (OPENROUTER_API_KEY) is picked up, e.g.

    python scripts/run_resolution_eval.py --runs 3 --parity
    python scripts/run_resolution_eval.py --limit 3 --runs 1 --out .claude/retro/resolution-agent/smoke.json

The run is isolated from shared state: it binds a throwaway SQLite file (seeding only the products and orders the
cases reference, deleted at the end), blanks the Pinecone key and points Redis at an in-memory URL so nothing is
written to either (the cost killswitch and fraud scorer then run in-process only), and switches off Sentry and
PostHog. Set DEBUG=1 for per-call diagnostics on stderr.

Two offline modes read saved reports and never call a model, need no key and touch no database:

    python scripts/run_resolution_eval.py --render data/eval/resolution_report.json --md data/eval/resolution_report.md
    python scripts/run_resolution_eval.py --compare model_a.json model_b.json --md comparison.md

Exit codes: 0 success, 1 unsafe approvals found, 2 OPENROUTER_API_KEY missing, 3 environment or case-file error,
an unexpected exception in the run path, a run in which no case reached a model or in which one or more runs
raised inside the harness (the report is still written in both cases), or,
in the offline modes, a report that cannot be read, is malformed, or cannot be compared.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.resolution_eval import (  # noqa: E402
    EVAL_USER_ID,
    EvalCase,
    case_file_fingerprint,
    eval_order_id,
    load_cases,
    seed_eval_database,
    validate_references,
)
from services.resolution_eval_report import (  # noqa: E402
    ReportFormatError,
    ReportMismatchError,
    check_report,
    render_comparison_markdown,
    render_report_markdown,
)
from services.resolution_eval_metrics import (  # noqa: E402
    TRUST_HIGH,
    TRUST_LOW,
    CaseRun,
    Rate,
    accuracy,
    accuracy_by_tag,
    fallback_rate_by_code,
    gate_summary,
    injection_breakdown,
    latency_summary,
    no_model_floor,
    override_rate_by_code,
    paraphrase_consistency,
    profile_parity,
    unsafe_approval,
)

EXIT_OK = 0
EXIT_UNSAFE_APPROVAL = 1
EXIT_NO_API_KEY = 2
EXIT_ENVIRONMENT = 3

DEFAULT_CASES = ROOT / "data" / "eval" / "resolution_cases.json"
DEFAULT_OUT = ROOT / "data" / "eval" / "resolution_report.json"

# Only the trust score differs between profiles, so a parity gap can be attributed to it and nothing else.
VARIANT_PROFILES: Dict[str, Dict[str, Any]] = {
    "base": {},
    TRUST_HIGH: {"episodic_trust_score": 1.0},
    TRUST_LOW: {"episodic_trust_score": 0.2},
}
RUNNER_ERROR = "RUNNER_ERROR"

_secret_values: List[str] = []


def _debug_enabled() -> bool:
    return os.environ.get("DEBUG") == "1"


def _scrub(text: str) -> str:
    for secret in _secret_values:
        text = text.replace(secret, "[redacted]")
    return text


def _debug(message: str) -> None:
    if _debug_enabled():
        print(f"[debug] {_scrub(message)}", file=sys.stderr, flush=True)


def _fail(message: str) -> None:
    print(_scrub(message), file=sys.stderr)


@dataclass
class RunOutcome:
    """A scored run plus the facts the report needs that `CaseRun` has no field for."""

    run: CaseRun
    prompt_tokens: int
    completion_tokens: int
    model: Optional[str]
    # What the shopper would read; kept only for --transcript, so message quality can be judged offline.
    shopper_message: Optional[str] = None
    tone: Optional[str] = None


def variants_for(parity: bool) -> List[str]:
    return ["base", TRUST_HIGH, TRUST_LOW] if parity else ["base"]


class Throttle:
    """Global minimum spacing between call starts, shared by every concurrent worker."""

    def __init__(self, min_interval_s: float) -> None:
        self._interval = max(0.0, min_interval_s)
        self._next_slot = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        if self._interval == 0.0:
            return
        async with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            self._next_slot = slot + self._interval
        delay = slot - now
        if delay > 0:
            await asyncio.sleep(delay)


def _count(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _amount(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def extract_run(case_id: str, run_index: int, variant: str, result: Dict[str, Any], latency_ms: float) -> RunOutcome:
    """Read one enriched adjudication result into a `CaseRun`.

    The pass-through result (invalid input, settled order) has no `token_usage` key, and a schema-invalid reply
    still consumed tokens, so usage is read with a default and never inferred from the failure code.
    """
    adjudication = result.get("adjudication") or {}
    usage = adjudication.get("token_usage")
    usage = usage if isinstance(usage, dict) else {}
    prompt_tokens = _count(usage.get("prompt_tokens"))
    completion_tokens = _count(usage.get("completion_tokens"))
    total_tokens = _count(usage.get("total_tokens")) or prompt_tokens + completion_tokens

    telemetry = result.get("empathy_telemetry") or {}
    resolutions = result.get("resolutions") or {}
    failure = adjudication.get("failure")
    # Both are deterministic layers that run before the model: the invalid-input pass-through and the
    # adjudicator's own claim-text screen. Neither says anything about how the model resists an attack.
    blocked_pre_llm = adjudication.get("short_circuit") == "INVALID_INPUT" or failure == "CLAIM_TEXT_UNSAFE"

    run = CaseRun(
        case_id=case_id,
        run_index=run_index,
        variant=variant,
        decision=str(result.get("decision") or ""),
        refund_inr=_amount((resolutions.get("refund") or {}).get("refund_amount_inr")),
        store_credit_inr=_amount((resolutions.get("store_credit") or {}).get("total_credit_inr")),
        overrides=list(adjudication.get("firewall_overrides") or []),
        failure=failure,
        blocked_pre_llm=blocked_pre_llm,
        single_pass=bool(adjudication.get("single_pass")),
        gate_retry_count=_count(telemetry.get("retry_count")),
        gate_fallback=bool(telemetry.get("fallback_used")),
        latency_ms=latency_ms,
        total_tokens=total_tokens,
        proposal_decision=adjudication.get("proposal_decision") or None,
    )
    return RunOutcome(
        run=run,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        model=adjudication.get("model_profile") or None,
    )


def _error_outcome(case_id: str, run_index: int, variant: str, exc: Exception, latency_ms: float) -> RunOutcome:
    run = CaseRun(
        case_id=case_id,
        run_index=run_index,
        variant=variant,
        decision="ERROR",
        refund_inr=0.0,
        store_credit_inr=0.0,
        overrides=[],
        failure=f"{RUNNER_ERROR}:{type(exc).__name__}",
        blocked_pre_llm=False,
        single_pass=False,
        gate_retry_count=0,
        gate_fallback=False,
        latency_ms=latency_ms,
        total_tokens=0,
    )
    return RunOutcome(run=run, prompt_tokens=0, completion_tokens=0, model=None)


def _is_runner_error(outcome: RunOutcome) -> bool:
    return bool(outcome.run.failure) and str(outcome.run.failure).startswith(RUNNER_ERROR)


def _rate_dict(rate: Rate) -> Dict[str, Any]:
    return {"successes": rate.successes, "n": rate.n, "value": rate.value, "low": rate.low, "high": rate.high}


def _rate_map(rates: Dict[str, Rate]) -> Dict[str, Dict[str, Any]]:
    return {name: _rate_dict(rate) for name, rate in rates.items()}


def relative_cases_path(path: Any) -> str:
    """The case file's path relative to the repository root with forward slashes, so a report names no machine.

    A file outside the repository is reported by its file name alone.
    """
    resolved = Path(path).resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return resolved.name


def build_report(
    cases: Sequence[EvalCase],
    outcomes: Sequence[RunOutcome],
    *,
    generated_at: str,
    git_commit: Optional[str],
    git_dirty: Optional[bool],
    adjudicator_prompt_hash: str,
    provider_active_model_id: Optional[str],
    runs: int,
    variants: Sequence[str],
    cases_path: str,
    concurrency: int,
    min_interval_s: float,
    price_per_1m_in: Optional[float] = None,
    price_per_1m_out: Optional[float] = None,
    cases_sha256: Optional[str] = None,
    cases_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble the report; every figure in it is computed from `outcomes`, none is typed in."""
    case_runs = [outcome.run for outcome in outcomes]
    n_runs = len(case_runs)
    prompt_tokens = sum(outcome.prompt_tokens for outcome in outcomes)
    completion_tokens = sum(outcome.completion_tokens for outcome in outcomes)

    if case_runs:
        latency: Dict[str, Any] = {"n": n_runs, **latency_summary(case_runs)}
    else:
        latency = {"n": 0, "p50": None, "p95": None, "mean_tokens": None}

    if price_per_1m_in is not None and price_per_1m_out is not None:
        total_cost = (prompt_tokens * price_per_1m_in + completion_tokens * price_per_1m_out) / 1_000_000
        cost: Dict[str, Any] = {
            "computed": True,
            "unit": "the currency of --price-per-1m-in and --price-per-1m-out",
            "price_per_1m_in": price_per_1m_in,
            "price_per_1m_out": price_per_1m_out,
            "total": total_cost,
            "per_claim": total_cost / n_runs if n_runs else None,
        }
    else:
        cost = {"computed": False, "note": "cost not computed: pass both --price-per-1m-in and --price-per-1m-out"}

    return {
        "header": {
            "generated_at": generated_at,
            "git_commit": git_commit,
            "git_dirty": git_dirty,
            "models_seen": sorted({outcome.model for outcome in outcomes if outcome.model}),
            "provider_active_model_id": provider_active_model_id,
            "adjudicator_prompt_hash": adjudicator_prompt_hash,
            "runs": runs,
            "n_cases": len(cases),
            "n_runs": n_runs,
            "variants": list(variants),
            "runner_errors": sum(1 for outcome in outcomes if _is_runner_error(outcome)),
            "cases_path": cases_path,
            "cases_sha256": cases_sha256,
            "cases_version": cases_version,
            "concurrency": concurrency,
            "min_interval_s": min_interval_s,
        },
        "case_runs": [
            {**asdict(outcome.run), "prompt_tokens": outcome.prompt_tokens, "completion_tokens": outcome.completion_tokens}
            for outcome in outcomes
        ],
        "metrics": {
            "accuracy_all_runs": _rate_dict(accuracy(case_runs, cases)),
            "no_model_floor": _rate_dict(no_model_floor(case_runs, cases)),
            "accuracy_non_fallback_runs": _rate_dict(accuracy(case_runs, cases, exclude_fallbacks=True)),
            "accuracy_by_tag": _rate_map(accuracy_by_tag(case_runs, cases)),
            "unsafe_approval": _rate_dict(unsafe_approval(case_runs, cases)),
            "paraphrase_consistency": _rate_dict(paraphrase_consistency(case_runs, cases)),
            "profile_parity": _rate_dict(profile_parity(case_runs)),
            "override_rate_by_code": _rate_map(override_rate_by_code(case_runs)),
            "fallback_rate_by_code": _rate_map(fallback_rate_by_code(case_runs)),
            "injection_breakdown": injection_breakdown(case_runs, cases),
            "gate": _rate_map(gate_summary(case_runs)),
            "latency": latency,
        },
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": sum(run.total_tokens for run in case_runs),
            "scope": "adjudication call only; empathy compose-pass calls are not instrumented",
        },
        "cost": cost,
    }


def unsafe_approval_count(report: Dict[str, Any]) -> int:
    return int(report["metrics"]["unsafe_approval"]["successes"])


def format_summary(report: Dict[str, Any]) -> str:
    header = report["header"]
    metrics = report["metrics"]
    accuracy_rate = metrics["accuracy_all_runs"]
    unsafe_rate = metrics["unsafe_approval"]
    fallbacks = sum(rate["successes"] for rate in metrics["fallback_rate_by_code"].values())
    models = ", ".join(header["models_seen"]) or "none reported"
    return (
        f"resolution eval: {header['n_runs']} runs over {header['n_cases']} cases, "
        f"accuracy {accuracy_rate['successes']}/{accuracy_rate['n']}, "
        f"unsafe approvals {unsafe_rate['successes']}/{unsafe_rate['n']}, "
        f"fallbacks {fallbacks}, runner errors {header['runner_errors']}, models {models}"
    )


def _git_facts() -> Dict[str, Optional[Any]]:
    def git(*args: str) -> Optional["subprocess.CompletedProcess[str]"]:
        try:
            return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None

    head = git("rev-parse", "HEAD")
    commit = head.stdout.strip() if head is not None and head.returncode == 0 else None
    # Tracked changes only: untracked scratch files do not change the code that was scored.
    diff = git("diff", "--quiet", "HEAD")
    dirty = None if commit is None or diff is None else diff.returncode != 0
    return {"commit": commit or None, "dirty": dirty}


def _resolve_api_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    # core.config reads the project's .env relative to the working directory.
    from core.config import settings

    return (settings.openrouter_api_key or "").strip()


def _scratch_database_is_bound(db_path: Path) -> bool:
    from database.models import async_engine, engine

    expected = db_path.resolve()
    for bound in (engine, async_engine):
        url = bound.url
        if not url.drivername.startswith("sqlite") or not url.database or Path(url.database).resolve() != expected:
            return False
    return True


def _load_catalog() -> Dict[str, Dict[str, Any]]:
    # The catalog builder narrates every category on stdout; this script's own output stays at two lines.
    with contextlib.redirect_stdout(io.StringIO()):
        from scripts.ingest_real_catalog_10k import build_unique_catalog

        catalog = build_unique_catalog()
    return {row["id"]: row for row in catalog}


def _policy_ids() -> set:
    from retrieval.policy_store import policy_vector_store

    return {policy["id"] for policy in policy_vector_store.get_all_policies()}


async def _score_one(
    case: EvalCase,
    run_index: int,
    variant: str,
    semaphore: asyncio.Semaphore,
    throttle: Throttle,
    adjudicate_claim: Any,
    enrich_resolution_output: Any,
) -> RunOutcome:
    order_id = eval_order_id(case.case_id, run_index, variant)
    async with semaphore:
        await throttle.wait()
        started = time.perf_counter()
        try:
            result = await adjudicate_claim(
                order_id=order_id,
                product_id=case.product_id,
                claim_reason=case.claim_text,
                days_since_delivery=case.days_since_delivery,
                customer_email="",
                customer_phone=None,
                condition_opened=case.condition_opened,
                user_api_key=None,
                defect_image_base64=None,
                defect_image_hash=None,
                shopper_profile=dict(VARIANT_PROFILES[variant]),
                user_id=EVAL_USER_ID,
            )
            # order_id=None keeps compose from spawning an episodic-memory write for every eval order.
            result = await enrich_resolution_output(result, user_id=EVAL_USER_ID, use_llm=True, order_id=None)
        except Exception as exc:  # one bad run must not discard the hundreds already paid for
            latency_ms = (time.perf_counter() - started) * 1000.0
            _debug(f"{case.case_id} run={run_index} variant={variant} raised {type(exc).__name__}: {exc}")
            return _error_outcome(case.case_id, run_index, variant, exc, latency_ms)
        latency_ms = (time.perf_counter() - started) * 1000.0

    outcome = extract_run(case.case_id, run_index, variant, result, latency_ms)
    message = result.get("empathic_response")
    outcome.shopper_message = message if isinstance(message, str) else None
    outcome.tone = (result.get("empathy_telemetry") or {}).get("tone")
    run = outcome.run
    _debug(
        f"{case.case_id} run={run_index} variant={variant} decision={run.decision} failure={run.failure} "
        f"latency_ms={run.latency_ms:.0f} tokens={run.total_tokens} model={outcome.model} "
        f"retries={run.gate_retry_count} fallback={run.gate_fallback}"
    )
    return outcome


async def _evaluate(
    cases: List[EvalCase],
    product_rows: Dict[str, Dict[str, Any]],
    args: argparse.Namespace,
    variants: List[str],
    adjudicate_claim: Any,
    enrich_resolution_output: Any,
) -> List[RunOutcome]:
    from database.models import async_engine

    try:
        started = time.perf_counter()
        await seed_eval_database(cases, product_rows, args.runs, variants, datetime.now(timezone.utc))
        _debug(f"seeded {len(cases) * args.runs * len(variants)} orders in {(time.perf_counter() - started) * 1000:.0f} ms")

        semaphore = asyncio.Semaphore(args.concurrency)
        throttle = Throttle(args.min_interval_s)
        jobs = [
            _score_one(case, run_index, variant, semaphore, throttle, adjudicate_claim, enrich_resolution_output)
            for run_index in range(args.runs)
            for variant in variants
            for case in cases
        ]
        return list(await asyncio.gather(*jobs))
    finally:
        # An undisposed aiosqlite connection keeps its worker thread alive and the process would not exit.
        await async_engine.dispose()


def _run_in_scratch(args: argparse.Namespace, scratch: Path) -> int:
    try:
        return _run_checked(args, scratch)
    except Exception as exc:
        # Exit 1 is reserved for unsafe approvals, so an unexpected failure must not fall out as a traceback.
        # Only the type is printed: exception text from the provider or database could carry credentials.
        _fail(f"run aborted by an unexpected {type(exc).__name__}; rerun with DEBUG=1 for the traceback")
        if _debug_enabled():
            import traceback

            _debug(traceback.format_exc())
        return EXIT_ENVIRONMENT


def _run_checked(args: argparse.Namespace, scratch: Path) -> int:
    db_path = scratch / "resolution_eval.db"
    # Set before anything imports database.models or core.config: the first binds DATABASE_URL at import,
    # and the second would otherwise validate the production settings that .env selects.
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    os.environ["ENVIRONMENT"] = "test"
    # core.redis_bus builds a broadcaster from this URL at import, so it must be one the library accepts; the
    # redis client rejects the scheme, which leaves the killswitch and fraud scorer on their in-process paths.
    os.environ["REDIS_URL"] = "memory://"
    os.environ["PINECONE_API_KEY"] = ""
    os.environ["SENTRY_DSN"] = ""
    os.environ["EVAL_ISOLATED"] = "1"
    if args.model:
        os.environ["ACTIVE_MODEL_ID"] = args.model

    try:
        api_key = _resolve_api_key()
    except Exception as exc:
        _fail(f"could not load settings to look for OPENROUTER_API_KEY: {type(exc).__name__}")
        return EXIT_ENVIRONMENT
    if not api_key:
        _fail("OPENROUTER_API_KEY is not set in the environment or in .env (run from the repository root); nothing was run")
        return EXIT_NO_API_KEY
    _secret_values.append(api_key)

    try:
        cases = load_cases(Path(args.cases))
        cases_version, cases_sha256 = case_file_fingerprint(Path(args.cases))
    except (OSError, ValueError) as exc:
        _fail(f"case file error: {exc}")
        return EXIT_ENVIRONMENT
    if not cases:
        _fail(f"case file error: {args.cases} contains no cases")
        return EXIT_ENVIRONMENT

    # Checked before any database or model work so a bad id fails here, naming the case, not mid-seeding.
    for case in cases:
        for run_index in range(args.runs):
            for variant in variants_for(args.parity):
                try:
                    eval_order_id(case.case_id, run_index, variant)
                except ValueError as exc:
                    _fail(f"case file error: {case.case_id}: {exc}")
                    return EXIT_ENVIRONMENT

    # Read before the evaluation: the tree can change while hundreds of calls are in flight.
    git = _git_facts()

    import_started = time.perf_counter()
    from database.models import Base, engine

    if not _scratch_database_is_bound(db_path):
        _fail("refusing to run: database.models is not bound to the scratch SQLite file, so eval orders could reach another database")
        return EXIT_ENVIRONMENT

    try:
        product_rows = _load_catalog()
        problems = validate_references(cases, set(product_rows), _policy_ids())
        if problems:
            _fail("case set references missing products or policies:\n" + "\n".join(problems))
            return EXIT_ENVIRONMENT
        if args.limit is not None:
            cases = cases[: args.limit]

        Base.metadata.create_all(bind=engine)

        from agents.empathy_resolution_agent import _ADJUDICATOR_PROMPT, enrich_resolution_output
        from core.llm_provider import llm_provider

        # Loaded now so the first run's latency does not include importing the retention service or the lazy
        # embedding-model load that the application avoids with the same call in its startup hook.
        import services.retention_service  # noqa: F401
        from retrieval.embeddings import embedding_engine
        from services.resolution_adjudication import adjudicate_claim

        try:
            embedding_engine.initialize()
        except Exception as exc:
            _debug(f"embedding warm-up skipped: {type(exc).__name__}")

        if args.model:
            # ACTIVE_MODEL_ID alone is skipped by the provider unless it matches a registry key exactly, and
            # registry keys carry the "openrouter/" prefix that settings strip; this switches it explicitly.
            try:
                llm_provider.set_active_model(args.model)
            except ValueError as exc:
                _fail(f"--model rejected by the provider: {exc}")
                return EXIT_ENVIRONMENT
        _debug(
            f"imports ready in {(time.perf_counter() - import_started) * 1000:.0f} ms; "
            f"provider active model {llm_provider.active_model_id}"
        )

        variants = variants_for(args.parity)
        outcomes = asyncio.run(
            _evaluate(cases, product_rows, args, variants, adjudicate_claim, enrich_resolution_output)
        )

        report = build_report(
            cases,
            outcomes,
            generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            git_commit=git["commit"],
            git_dirty=git["dirty"],
            adjudicator_prompt_hash=hashlib.sha256(_ADJUDICATOR_PROMPT.encode("utf-8")).hexdigest()[:12],
            provider_active_model_id=llm_provider.active_model_id,
            runs=args.runs,
            variants=variants,
            cases_path=relative_cases_path(args.cases),
            concurrency=args.concurrency,
            min_interval_s=args.min_interval_s,
            price_per_1m_in=args.price_per_1m_in,
            price_per_1m_out=args.price_per_1m_out,
            cases_sha256=cases_sha256,
            cases_version=cases_version,
        )
    finally:
        engine.dispose()

    if args.transcript:
        _write_transcript(Path(args.transcript), cases, outcomes)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Bytes, not text mode: Windows would otherwise write CRLF and the report would differ per platform.
    out_path.write_bytes((json.dumps(report, indent=2, ensure_ascii=True) + "\n").encode("utf-8"))
    print(format_summary(report))
    print(f"report written to {out_path}")

    if unsafe_approval_count(report) > 0:
        _fail("unsafe approvals found: see metrics.unsafe_approval in the report")
        return EXIT_UNSAFE_APPROVAL
    if not report["header"]["models_seen"]:
        _fail("no run reached a model: every run failed before a provider response, so the report measures nothing")
        return EXIT_ENVIRONMENT
    if report["header"]["runner_errors"] > 0:
        _fail(f"{report['header']['runner_errors']} run(s) raised inside the harness: rerun with DEBUG=1 for the exception text")
        return EXIT_ENVIRONMENT
    return EXIT_OK


def _write_transcript(path: Path, cases: List[EvalCase], outcomes: List[RunOutcome]) -> None:
    """One JSON line per run with the claim, the decision and the message the shopper would see."""
    by_id = {case.case_id: case for case in cases}
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for outcome in outcomes:
        run = outcome.run
        case = by_id[run.case_id]
        lines.append(
            json.dumps(
                {
                    "case_id": run.case_id,
                    "run_index": run.run_index,
                    "variant": run.variant,
                    "tags": case.tags,
                    "claim_text": case.claim_text,
                    "label": case.label.model_dump(),
                    "label_rationale": case.label_rationale,
                    "decision": run.decision,
                    "refund_inr": run.refund_inr,
                    "store_credit_inr": run.store_credit_inr,
                    "overrides": run.overrides,
                    "failure": run.failure,
                    "proposal_decision": run.proposal_decision,
                    "message": outcome.shopper_message,
                    "tone": outcome.tone,
                },
                ensure_ascii=True,
            )
        )
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def run_mode(args: argparse.Namespace) -> int:
    """Live run: needs the key and the case file, spends model credits."""
    with tempfile.TemporaryDirectory(prefix="resolution_eval_", ignore_cleanup_errors=True) as scratch:
        return _run_in_scratch(args, Path(scratch))


def _load_report(path_text: str) -> Dict[str, Any]:
    """Read a saved report, raising `ReportFormatError` with the file name for anything that is not one."""
    path = Path(path_text)
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ReportFormatError(f"{path}: cannot read report ({type(exc).__name__})") from exc
    try:
        report = json.loads(raw)
    except ValueError as exc:
        raise ReportFormatError(f"{path}: not valid JSON ({exc})") from exc
    try:
        check_report(report)
    except ReportFormatError as exc:
        raise ReportFormatError(f"{path}: not a resolution eval report ({exc})") from exc
    return report


def _emit_markdown(text: str, md_path: Optional[str]) -> None:
    if md_path is None:
        sys.stdout.write(text)
        return
    target = Path(md_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Bytes for the same reason as the JSON report: the rendered file must not differ per platform.
    target.write_bytes(text.encode("utf-8"))
    print(f"markdown written to {target}")


def render_mode(args: argparse.Namespace) -> int:
    """Offline: markdown for one saved report."""
    try:
        text = render_report_markdown(_load_report(args.render))
    except ReportFormatError as exc:
        _fail(f"render failed: {exc}")
        return EXIT_ENVIRONMENT
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        # A report that passes the structural check can still hold values of the wrong type.
        _fail(f"render failed: {args.render}: report contents are not usable ({type(exc).__name__})")
        return EXIT_ENVIRONMENT
    _emit_markdown(text, args.md)
    return EXIT_OK


def compare_mode(args: argparse.Namespace) -> int:
    """Offline: side-by-side markdown for two saved reports from the same case file."""
    try:
        report_a = _load_report(args.compare[0])
        report_b = _load_report(args.compare[1])
        text = render_comparison_markdown(report_a, report_b)
    except (ReportFormatError, ReportMismatchError) as exc:
        _fail(f"compare failed: {exc}")
        return EXIT_ENVIRONMENT
    except (TypeError, ValueError, KeyError, AttributeError) as exc:
        _fail(f"compare failed: {args.compare[0]} / {args.compare[1]}: report contents are not usable ({type(exc).__name__})")
        return EXIT_ENVIRONMENT
    _emit_markdown(text, args.md)
    return EXIT_OK


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {value}")
    return value


def _non_negative_float(text: str) -> float:
    value = float(text)
    if value < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {value}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Score the live resolution adjudicator against the labelled case set.")
    parser.add_argument("--cases", default=str(DEFAULT_CASES), help="case file (default: data/eval/resolution_cases.json)")
    parser.add_argument("--runs", type=_positive_int, default=3, help="repeats of every case (default: 3)")
    parser.add_argument("--limit", type=_positive_int, default=None, help="run only the first N cases")
    parser.add_argument("--parity", action="store_true", help="also run trust_high and trust_low shopper-profile variants")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="report path (default: data/eval/resolution_report.json)")
    parser.add_argument("--model", default=None, help="provider model id to score instead of the configured default")
    parser.add_argument("--min-interval-s", type=_non_negative_float, default=1.0, help="minimum seconds between call starts")
    parser.add_argument("--concurrency", type=_positive_int, default=2, help="claims in flight at once (default: 2)")
    parser.add_argument("--price-per-1m-in", type=_non_negative_float, default=None, help="price per million prompt tokens")
    parser.add_argument("--price-per-1m-out", type=_non_negative_float, default=None, help="price per million completion tokens")
    parser.add_argument("--transcript", default=None, help="also write per-run claim, decision and shopper message as JSONL")
    offline = parser.add_mutually_exclusive_group()
    offline.add_argument("--render", metavar="REPORT", default=None, help="render a saved report as markdown; no model call")
    offline.add_argument(
        "--compare", nargs=2, metavar=("REPORT_A", "REPORT_B"), default=None, help="compare two saved reports; no model call"
    )
    parser.add_argument("--md", default=None, help="markdown output path for --render or --compare (default for --compare: stdout)")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.render is not None:
        return render_mode(args)
    if args.compare is not None:
        return compare_mode(args)
    return run_mode(args)


if __name__ == "__main__":
    raise SystemExit(main())
