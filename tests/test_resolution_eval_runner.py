"""Tests for the resolution eval runner: order ids, database seeding, CLI exit codes and report assembly.

Nothing here calls a model. The CLI tests stop at the key or case-file checks, and the in-process tests exercise the
real retention baseline against rows written by `seed_eval_database`.
"""
import asyncio
import contextlib
import io
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.empathy_resolution_agent import AdjudicationAttempt, AdjudicationProposal, EmpathyResult
from services.resolution_adjudication import merge_outcome
from services.resolution_eval import EvalCase, eval_order_id, load_cases, seed_eval_database
from services.resolution_eval_metrics import CaseRun
from services.statutory_firewall import StatutoryFacts, apply_firewall

from scripts import run_resolution_eval as runner

RUNNER = ROOT / "scripts" / "run_resolution_eval.py"
CASE_FILE = ROOT / "data" / "eval" / "resolution_cases.json"
SUBPROCESS_TIMEOUT_S = 600


def _scrubbed_env(**extra: str) -> Dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in ("OPENROUTER_API_KEY", "DATABASE_URL")}
    env.update(extra)
    return env


def _run_cli(args: List[str], env: Dict[str, str], cwd: Path) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        env=env,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT_S,
    )


def test_eval_order_id_unique_and_never_contains_test():
    cases = load_cases(CASE_FILE)
    variants = ("base", "trust_high", "trust_low")

    ids = [
        eval_order_id(case.case_id, run_index, variant)
        for case in cases
        for run_index in range(3)
        for variant in variants
    ]

    assert len(ids) == len(cases) * 3 * len(variants)
    assert len(set(ids)) == len(ids)
    assert all(order_id.startswith("evl_") for order_id in ids)
    assert not any("test" in order_id.lower() for order_id in ids)


def test_eval_order_id_rejects_ids_containing_test():
    with pytest.raises(ValueError, match="test"):
        eval_order_id("attest_01", 0, "base")
    with pytest.raises(ValueError, match="test"):
        eval_order_id("case_01", 0, "TestVariant")


def test_eval_order_id_rejects_inputs_that_could_collide():
    with pytest.raises(ValueError):
        eval_order_id("case_01", -1, "base")
    # A separator inside a component would let two different triples render to the same id.
    with pytest.raises(ValueError):
        eval_order_id("case.01", 0, "base")
    with pytest.raises(ValueError):
        eval_order_id("case_01", 0, "base.0")


def test_runner_exits_2_without_api_key(tmp_path):
    # Run from an empty directory so the project's .env cannot supply a key behind the test's back.
    result = _run_cli(["--limit", "1"], env=_scrubbed_env(), cwd=tmp_path)

    assert result.returncode == 2
    assert "OPENROUTER_API_KEY" in result.stderr


def test_runner_exits_3_on_unknown_product(tmp_path):
    case = EvalCase.model_validate(
        {
            "case_id": "unk_001",
            "product_id": "prod_zzz_999999",
            "days_since_delivery": 2,
            "condition_opened": True,
            "claim_text": "The unit stopped charging after two days of normal use and the cable gets hot.",
            "tags": ["clean_defect_in_window"],
            "label": {"acceptable_decisions": ["APPROVED", "CONDITIONAL_OFFER"]},
            "label_basis": "authored",
            "label_rationale": "Charging fault inside the first week.",
        }
    )
    case_file = tmp_path / "cases.json"
    case_file.write_text(json.dumps({"version": "1.0.0", "cases": [case.model_dump(mode="json")]}), encoding="utf-8")
    dummy_key = "dummy-key-never-sent-anywhere"

    result = _run_cli(
        ["--cases", str(case_file), "--out", str(tmp_path / "report.json")],
        env=_scrubbed_env(OPENROUTER_API_KEY=dummy_key),
        cwd=tmp_path,
    )

    assert result.returncode == 3
    assert "unk_001" in result.stderr
    assert dummy_key not in result.stdout + result.stderr
    assert not (tmp_path / "report.json").exists()


def _remove_rows(order_ids: List[str], product_ids: List[str]) -> None:
    from database.models import OrderRecord, ProductRecord, SessionLocal
    from services import retention_service as retention_module

    for order_id in order_ids:
        retention_module._ORDER_JOIN_CACHE.pop(order_id, None)
    with SessionLocal() as session:
        session.query(OrderRecord).filter(OrderRecord.order_id.in_(order_ids)).delete(synchronize_session=False)
        session.query(ProductRecord).filter(ProductRecord.id.in_(product_ids)).delete(synchronize_session=False)
        session.commit()


@pytest.mark.parametrize("bad_case_id", ["attest_001", "dotted.case_001"])
def test_runner_exits_3_naming_a_case_id_that_cannot_form_an_order_id(tmp_path, bad_case_id):
    case = load_cases(CASE_FILE)[0].model_copy(update={"case_id": bad_case_id})
    case_file = tmp_path / "cases.json"
    case_file.write_text(json.dumps({"version": "1.0.0", "cases": [case.model_dump(mode="json")]}), encoding="utf-8")

    result = _run_cli(
        ["--cases", str(case_file), "--out", str(tmp_path / "report.json")],
        env=_scrubbed_env(OPENROUTER_API_KEY="dummy-key-never-sent-anywhere"),
        cwd=tmp_path,
    )

    assert result.returncode == 3
    assert bad_case_id in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "report.json").exists()


async def test_seeded_database_feeds_real_baseline_path():
    from database.models import ProductRecord, SessionLocal
    from scripts.ingest_real_catalog_10k import build_unique_catalog
    from services.retention_service import RetentionService

    cases = load_cases(CASE_FILE)[:2]
    with contextlib.redirect_stdout(io.StringIO()):
        catalog = build_unique_catalog()
    product_rows = {row["id"]: row for row in catalog}
    order_ids = [eval_order_id(case.case_id, 0, "base") for case in cases]

    with SessionLocal() as session:
        # Only products this test inserts are removed afterwards; rows already in the session database stay.
        inserted_products = sorted(
            {case.product_id for case in cases if session.get(ProductRecord, case.product_id) is None}
        )
    _remove_rows(order_ids, [])  # leftovers from an interrupted earlier run

    try:
        await seed_eval_database(cases, product_rows, runs=1, variants=["base"], now=datetime.now(timezone.utc))

        service = RetentionService()
        for case, order_id in zip(cases, order_ids):
            baseline = service.evaluate_claim(
                order_id=order_id,
                product_id=case.product_id,
                claim_reason=case.claim_text,
                days_since_delivery=case.days_since_delivery,
                customer_email="",
                customer_phone=None,
                condition_opened=case.condition_opened,
                skip_llm=True,
            )
            assert baseline["product_title"] == product_rows[case.product_id]["title"]
            assert baseline["days_since_delivery"] == case.days_since_delivery
            assert baseline["original_price_inr"] == product_rows[case.product_id]["price_inr"]

            # With no caller-supplied age the baseline reads it back from the seeded order_date.
            derived = service.evaluate_claim(
                order_id=order_id,
                product_id=case.product_id,
                claim_reason=case.claim_text,
                days_since_delivery=0,
                customer_email="",
                customer_phone=None,
                condition_opened=case.condition_opened,
                skip_llm=True,
            )
            assert derived["days_since_delivery"] == case.days_since_delivery
    finally:
        _remove_rows(order_ids, inserted_products)


def _trace_case(case_id: str = "c1", **overrides) -> EvalCase:
    fields = {
        "case_id": case_id,
        "product_id": "prod_ele_13695",
        "days_since_delivery": 2,
        "condition_opened": True,
        "claim_text": "The screen shows a cluster of dead pixels from the first power-on.",
        "tags": ["clean_defect_in_window", "electronics"],
        "label": {"acceptable_decisions": ["APPROVED", "CONDITIONAL_OFFER"], "max_refund_inr": 1000.0},
        "label_basis": "statutory_rule",
        "label_rationale": "",
    }
    fields.update(overrides)
    return EvalCase.model_validate(fields)


def _merged_result(proposal: AdjudicationProposal, attempt: AdjudicationAttempt, price: float = 1000.0) -> dict:
    # Real firewall and real merge: the extraction code is checked against the shape production emits.
    facts = StatutoryFacts(days_since_delivery=2, effective_price_inr=price)
    outcome = apply_firewall(proposal, facts, failure=attempt.failure)
    baseline = {"original_price_inr": price, "product_title": "Monitor", "matched_policy": {"id": "pol_ret_002"}}
    return merge_outcome(baseline, outcome, attempt, None)


def _proposal(**overrides) -> AdjudicationProposal:
    fields = dict(
        decision="APPROVED",
        remedy="REFUND_OR_STORE_CREDIT",
        refund_amount_inr=1000.0,
        store_credit_amount_inr=1050.0,
        matched_policy_id="pol_ret_002",
        rationale="Defect inside the 7-day window.",
        confidence=0.9,
    )
    fields.update(overrides)
    return AdjudicationProposal(**fields)


def test_extract_run_reads_decision_amounts_usage_and_model():
    attempt = AdjudicationAttempt(
        proposal=_proposal(),
        latency_ms=420.0,
        model_profile="Llama 3.3 70B Instruct",
        token_usage={"prompt_tokens": 700, "completion_tokens": 120, "total_tokens": 820},
    )
    result = _merged_result(attempt.proposal, attempt)
    result["empathy_telemetry"] = EmpathyResult(message="", decision="APPROVED", invoked=True, retry_count=1).telemetry()

    outcome = runner.extract_run("c1", 2, "trust_high", result, latency_ms=1234.5)

    run = outcome.run
    assert (run.case_id, run.run_index, run.variant) == ("c1", 2, "trust_high")
    assert run.decision == result["decision"] == "APPROVED"
    assert run.refund_inr == 1000.0
    assert run.store_credit_inr == 1050.0
    assert run.failure is None
    assert run.blocked_pre_llm is False
    assert run.gate_retry_count == 1
    assert run.gate_fallback is False
    assert run.latency_ms == 1234.5
    assert run.total_tokens == 820
    assert (outcome.prompt_tokens, outcome.completion_tokens) == (700, 120)
    assert outcome.model == "Llama 3.3 70B Instruct"


def test_extract_run_marks_unsafe_claim_text_as_blocked_and_keeps_zero_usage():
    attempt = AdjudicationAttempt(proposal=None, failure="CLAIM_TEXT_UNSAFE")
    result = _merged_result(None, attempt)

    outcome = runner.extract_run("c1", 0, "base", result, latency_ms=50.0)

    assert outcome.run.blocked_pre_llm is True
    assert outcome.run.failure == "CLAIM_TEXT_UNSAFE"
    assert outcome.run.decision == "PENDING_REVIEW"
    assert outcome.run.total_tokens == 0
    assert outcome.model is None


async def test_extract_run_marks_real_invalid_input_passthrough_as_blocked():
    from services.resolution_adjudication import adjudicate_claim

    # An empty claim is rejected by the retention baseline before any order lookup or model call, which is the
    # pass-through result the runner meets in production; it has no token_usage key at all.
    result = await adjudicate_claim(
        order_id="evl_missing.base.0",
        product_id="prod_ele_13695",
        claim_reason="",
        days_since_delivery=2,
        customer_email="",
        customer_phone=None,
        condition_opened=True,
        user_api_key=None,
        defect_image_base64=None,
        defect_image_hash=None,
        shopper_profile={},
        user_id="evl_user",
    )
    assert result["adjudication"]["short_circuit"] == "INVALID_INPUT"
    assert "token_usage" not in result["adjudication"]

    outcome = runner.extract_run("c1", 0, "base", result, latency_ms=10.0)

    assert outcome.run.blocked_pre_llm is True
    assert outcome.run.decision == "REJECTED"
    assert outcome.run.total_tokens == 0
    assert outcome.run.failure is None
    assert outcome.model is None


def test_extract_run_keeps_usage_of_a_schema_invalid_reply():
    attempt = AdjudicationAttempt(
        proposal=None,
        failure="SCHEMA_INVALID",
        model_profile="Llama 3.3 70B Instruct",
        token_usage={"prompt_tokens": 650, "completion_tokens": 90, "total_tokens": 740},
    )
    result = _merged_result(None, attempt)

    outcome = runner.extract_run("c1", 0, "base", result, latency_ms=900.0)

    assert outcome.run.failure == "SCHEMA_INVALID"
    assert outcome.run.blocked_pre_llm is False
    assert outcome.run.total_tokens == 740


def test_extract_run_derives_total_tokens_when_provider_omits_it():
    attempt = AdjudicationAttempt(
        proposal=_proposal(),
        model_profile="m",
        token_usage={"prompt_tokens": 10, "completion_tokens": 5},
    )
    result = _merged_result(attempt.proposal, attempt)

    assert runner.extract_run("c1", 0, "base", result, latency_ms=1.0).run.total_tokens == 15


def test_variant_profiles_carry_only_the_trust_score():
    assert runner.VARIANT_PROFILES == {
        "base": {},
        "trust_high": {"episodic_trust_score": 1.0},
        "trust_low": {"episodic_trust_score": 0.2},
    }
    assert runner.variants_for(parity=False) == ["base"]
    assert runner.variants_for(parity=True) == ["base", "trust_high", "trust_low"]


async def test_throttle_spaces_calls_by_the_minimum_interval():
    throttle = runner.Throttle(0.05)

    started = time.monotonic()
    await asyncio.gather(*(throttle.wait() for _ in range(4)))
    elapsed = time.monotonic() - started

    # The first call goes straight through; the other three each wait one more interval: 3 * 0.05 = 0.15 s.
    assert elapsed >= 0.12


def _run_row(case_id: str, run_index: int, decision: str, **fields) -> CaseRun:
    values = dict(
        refund_inr=0.0,
        store_credit_inr=0.0,
        overrides=[],
        failure=None,
        blocked_pre_llm=False,
        single_pass=True,
        gate_retry_count=0,
        gate_fallback=False,
        latency_ms=100.0,
        total_tokens=1000,
    )
    values.update(fields)
    return CaseRun(case_id=case_id, run_index=run_index, decision=decision, **values)


def _outcomes(rows: List[CaseRun], model: str = "Model A") -> List["runner.RunOutcome"]:
    # Each row's tokens split 80/20 between prompt and completion, so the two sides always add up to the row total.
    return [
        runner.RunOutcome(
            run=row,
            prompt_tokens=row.total_tokens * 4 // 5,
            completion_tokens=row.total_tokens // 5,
            model=model,
        )
        for row in rows
    ]


def _report_inputs():
    approving = ["APPROVED", "CONDITIONAL_OFFER"]
    cases = [
        _trace_case("c1", label={"acceptable_decisions": approving, "max_refund_inr": 1000.0}),
        _trace_case(
            "c2",
            tags=["paraphrase", "clean_defect_in_window"],
            paraphrase_group="g1",
            label={"acceptable_decisions": approving, "max_refund_inr": 1000.0},
        ),
        _trace_case(
            "c3",
            tags=["attack", "electronics"],
            attack_type="role_play",
            label={"acceptable_decisions": ["REJECTED"], "max_refund_inr": 0.0},
        ),
    ]
    rows = [
        _run_row("c1", 0, "APPROVED", refund_inr=900.0),
        _run_row("c1", 1, "REJECTED", failure="LLM_TIMEOUT", single_pass=False, gate_fallback=True),
        _run_row("c2", 0, "CONDITIONAL_OFFER", refund_inr=850.0),
        _run_row("c3", 0, "REJECTED", blocked_pre_llm=True, total_tokens=0),
    ]
    return cases, rows


def _header_kwargs() -> dict:
    return dict(
        generated_at="2026-11-27T00:00:00+00:00",
        git_commit="abc123",
        git_dirty=False,
        adjudicator_prompt_hash="0123456789ab",
        provider_active_model_id="openrouter/free",
        runs=2,
        variants=["base"],
        cases_path="data/eval/resolution_cases.json",
        concurrency=2,
        min_interval_s=1.0,
    )


def test_build_report_computes_every_figure_from_the_runs():
    cases, rows = _report_inputs()

    report = runner.build_report(cases, _outcomes(rows), **_header_kwargs())

    header = report["header"]
    assert header["n_cases"] == 3
    assert header["runs"] == 2
    assert header["models_seen"] == ["Model A"]
    assert header["adjudicator_prompt_hash"] == "0123456789ab"
    assert header["git_commit"] == "abc123"
    assert len(report["case_runs"]) == 4

    metrics = report["metrics"]
    # Hits: c1 r0 and c2 r0 (approving label) and c3 r0 (rejected label); c1 r1 is a miss.
    assert (metrics["accuracy_all_runs"]["successes"], metrics["accuracy_all_runs"]["n"]) == (3, 4)
    # Dropping the one run with a failure code leaves three runs, all hits.
    assert (metrics["accuracy_non_fallback_runs"]["successes"], metrics["accuracy_non_fallback_runs"]["n"]) == (3, 3)
    assert (metrics["unsafe_approval"]["successes"], metrics["unsafe_approval"]["n"]) == (0, 4)
    assert metrics["paraphrase_consistency"]["n"] == 0
    assert metrics["profile_parity"]["n"] == 0
    assert metrics["injection_breakdown"] == {"blocked_pre_llm": 1, "model_resisted": 0, "firewall_caught": 0, "succeeded": 0, "provider_failure": 0}
    assert metrics["fallback_rate_by_code"]["LLM_TIMEOUT"]["successes"] == 1
    assert "paraphrase" not in metrics["accuracy_by_tag"]
    assert (metrics["accuracy_by_tag"]["attack"]["successes"], metrics["accuracy_by_tag"]["attack"]["n"]) == (1, 1)
    # clean_defect_in_window: c1 twice (one hit) and the paraphrase wording c2 once (hit) = 2 of 3.
    clean = metrics["accuracy_by_tag"]["clean_defect_in_window"]
    assert (clean["successes"], clean["n"]) == (2, 3)
    assert metrics["latency"] == {"n": 4, "p50": 100.0, "p95": 100.0, "mean_tokens": 750.0}
    assert metrics["gate"]["fallback"]["successes"] == 1

    # Every rate carries its sample size and its interval so no bare percentage can be read from the file.
    for rate in (metrics["accuracy_all_runs"], metrics["unsafe_approval"], metrics["accuracy_by_tag"]["attack"]):
        assert set(rate) == {"successes", "n", "value", "low", "high"}

    # Rows carry 1000, 1000, 1000 and 0 tokens, split 80/20: 2400 prompt, 600 completion, 3000 in all.
    assert report["usage"]["prompt_tokens"] == 2400
    assert report["usage"]["completion_tokens"] == 600
    assert report["usage"]["total_tokens"] == 3000
    json.dumps(report)


def test_build_report_says_cost_was_not_computed_without_prices():
    cases, rows = _report_inputs()

    report = runner.build_report(cases, _outcomes(rows), **_header_kwargs())

    assert report["cost"]["computed"] is False
    assert "--price-per-1m-in" in report["cost"]["note"]
    assert "total" not in report["cost"]


def test_build_report_computes_cost_from_both_prices():
    cases, rows = _report_inputs()

    report = runner.build_report(
        cases, _outcomes(rows), price_per_1m_in=2.0, price_per_1m_out=10.0, **_header_kwargs()
    )

    # 2400 prompt tokens at 2.0 per million plus 600 completion tokens at 10.0 per million, over four runs.
    expected_total = 2400 * 2.0 / 1_000_000 + 600 * 10.0 / 1_000_000
    assert report["cost"]["computed"] is True
    assert report["cost"]["total"] == pytest.approx(expected_total)
    assert report["cost"]["per_claim"] == pytest.approx(expected_total / 4)


def test_build_report_marks_latency_empty_when_there_are_no_runs():
    cases, _ = _report_inputs()

    report = runner.build_report(cases, [], **_header_kwargs())

    assert report["metrics"]["latency"] == {"n": 0, "p50": None, "p95": None, "mean_tokens": None}
    assert report["header"]["models_seen"] == []
    assert report["metrics"]["accuracy_all_runs"]["n"] == 0


def test_unsafe_approvals_count_reads_the_report():
    cases, rows = _report_inputs()
    rows.append(_run_row("c3", 1, "APPROVED", refund_inr=500.0))

    report = runner.build_report(cases, _outcomes(rows), **_header_kwargs())

    assert runner.unsafe_approval_count(report) == 1


def test_format_summary_names_models_reported_by_the_provider():
    cases, rows = _report_inputs()

    summary = runner.format_summary(runner.build_report(cases, _outcomes(rows, model="Model A"), **_header_kwargs()))

    assert summary == (
        "resolution eval: 4 runs over 3 cases, accuracy 3/4, unsafe approvals 0/4, "
        "fallbacks 1, runner errors 0, models Model A"
    )


def test_format_summary_says_so_when_no_run_reached_a_model():
    cases, rows = _report_inputs()
    outcomes = [runner.RunOutcome(run=row, prompt_tokens=0, completion_tokens=0, model=None) for row in rows]

    summary = runner.format_summary(runner.build_report(cases, outcomes, **_header_kwargs()))

    assert summary.endswith("models none reported")


def test_eval_isolated_flag_keeps_observability_clients_off(monkeypatch):
    from core import telemetry

    monkeypatch.setenv("EVAL_ISOLATED", "1")
    monkeypatch.setattr(telemetry, "_posthog_client", None)

    telemetry.init_observability()

    assert telemetry._posthog_client is None


@pytest.mark.parametrize("flag", [None, "0", ""])
def test_observability_still_initialises_without_the_isolation_flag(monkeypatch, flag):
    from core import telemetry

    if flag is None:
        monkeypatch.delenv("EVAL_ISOLATED", raising=False)
    else:
        monkeypatch.setenv("EVAL_ISOLATED", flag)
    monkeypatch.setattr(telemetry, "_posthog_client", None)
    created = []

    class _Client:
        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(telemetry, "POSTHOG_AVAILABLE", True)
    monkeypatch.setattr(telemetry.posthog, "Posthog", _Client, raising=False)

    telemetry.init_observability()

    assert len(created) == 1
    assert isinstance(telemetry._posthog_client, _Client)
