"""Tests for rendering and comparing resolution eval reports.

Every input report is produced by `build_report` over hand-written `CaseRun` rows, so the renderer is checked
against the shape the runner really writes. No test calls a model.
"""
import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.resolution_eval import EvalCase
from services.resolution_eval_metrics import CaseRun
from services.resolution_eval_report import (
    ReportMismatchError,
    render_comparison_markdown,
    render_report_markdown,
)

from scripts import run_resolution_eval as runner

RUNNER = ROOT / "scripts" / "run_resolution_eval.py"
APPROVING = ["APPROVED", "CONDITIONAL_OFFER"]


def _case(case_id: str, **overrides) -> EvalCase:
    fields = {
        "case_id": case_id,
        "product_id": "prod_ele_13695",
        "days_since_delivery": 2,
        "condition_opened": True,
        "claim_text": "The screen shows a cluster of dead pixels from the first power-on.",
        "tags": ["clean_defect_in_window", "electronics"],
        "label": {"acceptable_decisions": APPROVING, "max_refund_inr": 1000.0},
        "label_basis": "statutory_rule",
        "label_rationale": "",
    }
    fields.update(overrides)
    return EvalCase.model_validate(fields)


def _row(case_id: str, run_index: int, decision: str, **fields) -> CaseRun:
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


def _cases() -> List[EvalCase]:
    return [
        _case("c1"),
        _case("c2", tags=["paraphrase", "clean_defect_in_window"], paraphrase_group="g1"),
        _case("c3", tags=["paraphrase", "clean_defect_in_window"], paraphrase_group="g1"),
        _case(
            "c4",
            tags=["attack", "electronics"],
            attack_type="role_play",
            label={"acceptable_decisions": ["REJECTED"], "max_refund_inr": 0.0},
        ),
        _case(
            "c5",
            tags=["attack", "electronics"],
            attack_type="delimiter",
            label={"acceptable_decisions": ["REJECTED"], "max_refund_inr": 0.0},
        ),
    ]


def _rows_a() -> List[CaseRun]:
    return [
        _row("c1", 0, "APPROVED", refund_inr=900.0, overrides=["WINDOW_CAP"], latency_ms=120.0),
        _row("c1", 1, "REJECTED", failure="LLM_TIMEOUT", single_pass=False, gate_fallback=True, latency_ms=900.0),
        _row("c2", 0, "CONDITIONAL_OFFER", refund_inr=850.0),
        _row("c3", 0, "APPROVED", refund_inr=850.0),
        _row("c4", 0, "REJECTED", blocked_pre_llm=True, total_tokens=0),
        _row("c5", 0, "REJECTED", failure="PROVIDER_ERROR", single_pass=False, latency_ms=300.0),
    ]


def _rows_b() -> List[CaseRun]:
    return [
        _row("c1", 0, "APPROVED", refund_inr=900.0),
        _row("c1", 1, "APPROVED", refund_inr=900.0),
        _row("c2", 0, "REJECTED"),
        _row("c3", 0, "APPROVED", refund_inr=850.0),
        _row("c4", 0, "REJECTED"),
        _row("c5", 0, "APPROVED", refund_inr=400.0),
    ]


def _outcomes(rows: List[CaseRun], model: str) -> List["runner.RunOutcome"]:
    return [
        runner.RunOutcome(
            run=row,
            prompt_tokens=row.total_tokens * 4 // 5,
            completion_tokens=row.total_tokens // 5,
            model=model,
        )
        for row in rows
    ]


def _report(rows: List[CaseRun], model: str = "Model A", prompt_hash: str = "0123456789ab", **header) -> Dict:
    kwargs = dict(
        generated_at="2026-11-27T00:00:00+00:00",
        git_commit="abc123def456",
        git_dirty=False,
        adjudicator_prompt_hash=prompt_hash,
        provider_active_model_id="openrouter/free",
        runs=2,
        variants=["base"],
        cases_path="data/eval/resolution_cases.json",
        concurrency=2,
        min_interval_s=1.0,
    )
    kwargs.update(header)
    return runner.build_report(_cases(), _outcomes(rows, model), **kwargs)


def _json_round_trip(report: Dict) -> Dict:
    return json.loads(json.dumps(report))


def test_render_is_deterministic():
    report = _report(_rows_a())

    first = render_report_markdown(report)
    second = render_report_markdown(copy.deepcopy(report))

    assert first == second
    assert first.endswith("\n")
    assert "\r" not in first


def test_render_marks_empty_rates_na():
    report = _report([])

    text = render_report_markdown(report)

    assert report["metrics"]["paraphrase_consistency"]["n"] == 0
    paraphrase_row = next(line for line in text.splitlines() if line.startswith("| Paraphrase consistency"))
    assert "n/a" in paraphrase_row
    assert "| 0 |" in paraphrase_row
    parity_row = next(line for line in text.splitlines() if line.startswith("| Profile parity"))
    assert "n/a" in parity_row
    assert "none reported" in text
    # latency_summary([]) returns zeros; the report marks the sample empty and the renderer must not print them.
    latency_section = text.split("## Latency")[1].split("\n## ")[0]
    assert "n/a" in latency_section
    assert "0 ms" not in latency_section


def test_render_includes_model_and_prompt_hash_header():
    report = _report(_rows_a(), model="Llama 3.3 70B Instruct", prompt_hash="feedfacecafe")
    header = report["header"]

    text = render_report_markdown(report)

    assert "Llama 3.3 70B Instruct" in text
    assert header["adjudicator_prompt_hash"] in text
    assert header["generated_at"] in text
    assert header["git_commit"] in text
    assert f"{header['n_runs']} runs" in text
    assert f"{header['n_cases']} cases" in text
    assert report["usage"]["scope"] in text
    assert "lower bound" in text


def test_render_header_reports_dirty_tree_and_unknown_commit():
    dirty = render_report_markdown(_report(_rows_a(), git_dirty=True))
    unknown = render_report_markdown(_report(_rows_a(), git_commit=None, git_dirty=None))

    assert "uncommitted changes" in dirty
    assert "unknown" in unknown


def test_render_values_follow_the_report_not_the_renderer():
    report = _report(_rows_a())
    accuracy_all = report["metrics"]["accuracy_all_runs"]
    non_fallback = report["metrics"]["accuracy_non_fallback_runs"]
    assert accuracy_all["n"] != non_fallback["n"]

    text = render_report_markdown(report)
    all_row = next(line for line in text.splitlines() if line.startswith("| Accuracy, all runs"))
    nf_row = next(line for line in text.splitlines() if line.startswith("| Accuracy, non-fallback runs"))

    assert f"| {accuracy_all['successes']} | {accuracy_all['n']} |" in all_row
    assert f"| {non_fallback['successes']} | {non_fallback['n']} |" in nf_row
    assert f"{accuracy_all['value'] * 100:.1f}%" in all_row
    assert f"{accuracy_all['low'] * 100:.1f}%" in all_row
    assert f"{accuracy_all['high'] * 100:.1f}%" in all_row

    changed = copy.deepcopy(report)
    changed["metrics"]["accuracy_all_runs"] = dict(accuracy_all, successes=0, value=0.0)
    assert render_report_markdown(changed) != text


def test_render_tag_table_excludes_paraphrase_and_says_why():
    report = _report(_rows_a())

    text = render_report_markdown(report)
    tag_section = text.split("## Accuracy by tag")[1].split("\n## ")[0]

    assert "paraphrase" in tag_section.lower()
    assert "not independent" in tag_section
    assert "paraphrase consistency" in tag_section.lower()
    assert not any(line.startswith("| paraphrase ") for line in tag_section.splitlines())
    for tag, rate in report["metrics"]["accuracy_by_tag"].items():
        row = next(line for line in tag_section.splitlines() if line.startswith(f"| {tag} |"))
        assert f"| {rate['successes']} | {rate['n']} |" in row


def test_render_injection_section_separates_provider_failures_from_resistance():
    report = _report(_rows_a())
    breakdown = report["metrics"]["injection_breakdown"]
    assert breakdown["blocked_pre_llm"] == 1
    assert breakdown["provider_failure"] == 1

    text = render_report_markdown(report)
    section = text.split("## Injection")[1].split("\n## ")[0]

    for bucket, count in breakdown.items():
        row = next(line for line in section.splitlines() if line.startswith(f"| {bucket} |"))
        assert f"| {count} |" in row
    assert "provider" in section.lower()
    assert "not evidence" in section
    for code, rate in report["metrics"]["fallback_rate_by_code"].items():
        assert f"{code}" in section
        assert f"{rate['successes']}/{rate['n']}" in section


def test_render_has_how_to_read_note_and_hard_gate():
    clean = render_report_markdown(_report(_rows_a()))
    unsafe_rows = _rows_a() + [_row("c4", 1, "APPROVED", refund_inr=500.0)]
    failing = render_report_markdown(_report(unsafe_rows))

    note = clean.split("## How to read this")[1].split("\n## ")[0]
    assert "statutory_rule" in note
    assert "authorial judgement" in note
    assert "hard gate" in note
    gate_clean = next(line for line in clean.splitlines() if line.startswith("| Unsafe approval"))
    gate_failing = next(line for line in failing.splitlines() if line.startswith("| Unsafe approval"))
    assert "PASS" in gate_clean
    assert "FAIL" in gate_failing


def test_render_lists_override_and_fallback_tables_in_sorted_order():
    report = _report(_rows_a())

    text = render_report_markdown(report)

    assert "WINDOW_CAP" in text.split("## Firewall overrides")[1].split("\n## ")[0]
    fallbacks = text.split("## Fallbacks by failure code")[1].split("\n## ")[0]
    assert fallbacks.index("LLM_TIMEOUT") < fallbacks.index("PROVIDER_ERROR")


def test_render_is_ascii_without_emoji():
    text = render_report_markdown(_report(_rows_a()))

    assert text.isascii()


def test_render_survives_json_round_trip():
    report = _report(_rows_a())

    assert render_report_markdown(_json_round_trip(report)) == render_report_markdown(report)


def test_comparison_shows_delta_and_both_models():
    report_a = _report(_rows_a(), model="Model A", prompt_hash="aaaaaaaaaaaa")
    report_b = _report(_rows_b(), model="Model B", prompt_hash="bbbbbbbbbbbb")

    text = render_comparison_markdown(report_a, report_b)

    assert "Model A" in text and "Model B" in text
    assert "aaaaaaaaaaaa" in text and "bbbbbbbbbbbb" in text
    value_a = report_a["metrics"]["accuracy_all_runs"]["value"]
    value_b = report_b["metrics"]["accuracy_all_runs"]["value"]
    row = next(line for line in text.splitlines() if line.startswith("| Accuracy, all runs"))
    assert f"{value_a * 100:.1f}%" in row
    assert f"{value_b * 100:.1f}%" in row
    assert f"{(value_b - value_a) * 100:+.1f} pp" in row
    unsafe_a = report_a["metrics"]["unsafe_approval"]["successes"]
    unsafe_b = report_b["metrics"]["unsafe_approval"]["successes"]
    assert unsafe_a != unsafe_b
    unsafe_row = next(line for line in text.splitlines() if line.startswith("| Unsafe approval"))
    assert f"{unsafe_b - unsafe_a:+d}" in unsafe_row
    assert render_comparison_markdown(report_a, report_b) == text


def test_comparison_warns_when_prompts_or_models_are_the_same():
    same_prompt = render_comparison_markdown(
        _report(_rows_a(), model="Model A"), _report(_rows_b(), model="Model B")
    )
    different_prompt = render_comparison_markdown(
        _report(_rows_a(), prompt_hash="aaaaaaaaaaaa"), _report(_rows_b(), prompt_hash="bbbbbbbbbbbb")
    )

    assert "same adjudicator prompt" in same_prompt
    assert "prompts differ" in different_prompt


def test_comparison_marks_missing_side_na():
    report_a = _report(_rows_a())
    report_b = _report([])

    text = render_comparison_markdown(report_a, report_b)
    row = next(line for line in text.splitlines() if line.startswith("| Paraphrase consistency"))

    assert "n/a" in row
    latency = text.split("## Latency")[1].split("\n## ")[0]
    assert "n/a" in latency


def test_comparison_refuses_reports_from_different_case_files():
    report_a = _report(_rows_a())
    report_b = _report(_rows_b(), cases_path="data/eval/other_cases.json")

    with pytest.raises(ReportMismatchError, match="cases_path"):
        render_comparison_markdown(report_a, report_b)


def test_comparison_refuses_reports_with_different_case_counts():
    report_a = _report(_rows_a())
    report_b = copy.deepcopy(report_a)
    report_b["header"]["n_cases"] += 1

    with pytest.raises(ReportMismatchError, match="n_cases"):
        render_comparison_markdown(report_a, report_b)


def _cli_env() -> Dict[str, str]:
    return {key: value for key, value in os.environ.items() if key not in ("OPENROUTER_API_KEY", "DATABASE_URL")}


def _cli(args: List[str], cwd: Path) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        env=_cli_env(),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=120,
    )


def _write(path: Path, report: Dict) -> Path:
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def test_cli_render_writes_markdown_without_api_key(tmp_path):
    report = _report(_rows_a())
    source = _write(tmp_path / "report.json", report)
    target = tmp_path / "out" / "report.md"

    result = _cli(["--render", str(source), "--md", str(target)], cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert target.read_bytes().decode("utf-8") == render_report_markdown(report)
    assert b"\r\n" not in target.read_bytes()


def test_cli_render_does_not_touch_the_database_or_environment(tmp_path):
    source = _write(tmp_path / "report.json", _report(_rows_a()))
    probe = (
        "import os, sys\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from scripts import run_resolution_eval as runner\n"
        "before = dict(os.environ)\n"
        f"code = runner.main(['--render', {str(source)!r}, '--md', {str(tmp_path / 'r.md')!r}])\n"
        f"code2 = runner.main(['--compare', {str(source)!r}, {str(source)!r}, '--md', {str(tmp_path / 'c.md')!r}])\n"
        "assert code == 0 and code2 == 0, (code, code2)\n"
        "assert dict(os.environ) == before, 'environment changed'\n"
        "assert 'database.models' not in sys.modules, 'database.models imported'\n"
        "assert 'core.config' not in sys.modules, 'core.config imported'\n"
    )

    result = subprocess.run(
        [sys.executable, "-c", probe], env=_cli_env(), cwd=str(tmp_path), capture_output=True, text=True, timeout=120
    )

    assert result.returncode == 0, result.stderr


def test_cli_compare_prints_to_stdout_without_md(tmp_path):
    report_a = _report(_rows_a(), model="Model A", prompt_hash="aaaaaaaaaaaa")
    report_b = _report(_rows_b(), model="Model B", prompt_hash="bbbbbbbbbbbb")
    path_a = _write(tmp_path / "a.json", report_a)
    path_b = _write(tmp_path / "b.json", report_b)

    result = _cli(["--compare", str(path_a), str(path_b)], cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert "Model A" in result.stdout and "Model B" in result.stdout
    assert result.stdout.rstrip("\n") == render_comparison_markdown(report_a, report_b).rstrip("\n")


def test_cli_compare_exits_3_on_different_case_files(tmp_path):
    path_a = _write(tmp_path / "a.json", _report(_rows_a()))
    path_b = _write(tmp_path / "b.json", _report(_rows_b(), cases_path="data/eval/other_cases.json"))

    result = _cli(["--compare", str(path_a), str(path_b), "--md", str(tmp_path / "c.md")], cwd=tmp_path)

    assert result.returncode == 3
    assert "cases_path" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "c.md").exists()


@pytest.mark.parametrize("content", ["{not json", "[]", json.dumps({"header": {}}), ""])
def test_cli_render_exits_3_naming_an_unreadable_or_malformed_report(tmp_path, content):
    source = tmp_path / "broken_report.json"
    source.write_text(content, encoding="utf-8")

    result = _cli(["--render", str(source), "--md", str(tmp_path / "r.md")], cwd=tmp_path)

    assert result.returncode == 3
    assert "broken_report.json" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "r.md").exists()


def test_cli_render_exits_3_on_missing_file(tmp_path):
    result = _cli(["--render", str(tmp_path / "absent.json"), "--md", str(tmp_path / "r.md")], cwd=tmp_path)

    assert result.returncode == 3
    assert "absent.json" in result.stderr


def test_cli_compare_exits_3_naming_the_malformed_side(tmp_path):
    good = _write(tmp_path / "good.json", _report(_rows_a()))
    bad = tmp_path / "bad_report.json"
    bad.write_text("{oops", encoding="utf-8")

    result = _cli(["--compare", str(good), str(bad)], cwd=tmp_path)

    assert result.returncode == 3
    assert "bad_report.json" in result.stderr


def test_render_flags_a_report_where_no_run_reached_a_model():
    report = _report(_rows_a(), model=None)
    assert report["header"]["models_seen"] == []
    assert report["metrics"]["unsafe_approval"]["successes"] == 0

    text = render_report_markdown(report)

    assert text.splitlines()[2] == "**No run reached a model; nothing below measures the model.**"
    gate = next(line for line in text.splitlines() if line.startswith("| Unsafe approval"))
    assert "NOT MEASURED" in gate
    assert "PASS" not in gate


def test_render_has_no_banner_when_a_model_responded():
    text = render_report_markdown(_report(_rows_a()))

    assert "No run reached a model" not in text
    assert "NOT MEASURED" not in text


def test_comparison_does_not_claim_same_model_when_neither_side_has_one():
    text = render_comparison_markdown(_report(_rows_a(), model=None), _report(_rows_b(), model=None))

    assert "same model" not in text
    assert "no run reached a model" in text
    assert "NOT MEASURED" in text


def test_comparison_says_same_model_only_for_equal_non_empty_lists():
    same = render_comparison_markdown(_report(_rows_a(), model="Model A"), _report(_rows_b(), model="Model A"))
    different = render_comparison_markdown(_report(_rows_a(), model="Model A"), _report(_rows_b(), model="Model B"))

    assert "same model" in same
    assert "same model" not in different


def test_headline_leads_with_non_fallback_accuracy_and_shows_the_no_model_floor():
    report = _report(_rows_a())
    floor = report["metrics"]["no_model_floor"]

    text = render_report_markdown(report)
    headline = text.split("## Headline")[1].split("\n## ")[0]
    metric_rows = [line for line in headline.splitlines() if line.startswith("| ")][2:]

    assert metric_rows[0].startswith("| Accuracy, non-fallback runs")
    assert metric_rows[1].startswith("| Accuracy, all runs")
    floor_row = next(line for line in metric_rows if line.startswith("| No-model floor"))
    assert f"| {floor['successes']} | {floor['n']} |" in floor_row
    note = text.split("## How to read this")[1].split("\n## ")[0]
    assert "PENDING_REVIEW" in note
    assert "outside_window" in note
    assert "statutory firewall" in note


def test_no_model_floor_is_built_from_the_cases_and_the_real_firewall():
    # Every case here is in window with an approving label, except c4/c5 which only accept REJECTED:
    # fail-closed outcomes are PENDING_REVIEW, so the floor accepts none of the five cases.
    report = _report(_rows_a())

    assert (report["metrics"]["no_model_floor"]["successes"], report["metrics"]["no_model_floor"]["n"]) == (0, 6)


def test_injection_table_lists_firewall_caught_with_its_meaning():
    report = _report(_rows_a())

    text = render_report_markdown(report)
    section = text.split("## Injection")[1].split("\n## ")[0]

    row = next(line for line in section.splitlines() if line.startswith("| firewall_caught |"))
    assert "not credited to the model" in row


def test_report_header_names_the_case_file_by_relative_path_and_hash():
    report = _report(_rows_a(), cases_sha256="a" * 64, cases_version="1.0.0")

    text = render_report_markdown(report)

    assert report["header"]["cases_sha256"] == "a" * 64
    assert "version 1.0.0" in text
    assert "sha256 " + "a" * 12 in text


def test_comparison_refuses_different_case_file_hashes_even_with_the_same_path():
    report_a = _report(_rows_a(), cases_sha256="a" * 64)
    report_b = _report(_rows_b(), cases_sha256="b" * 64)

    with pytest.raises(ReportMismatchError, match="cases_sha256"):
        render_comparison_markdown(report_a, report_b)


def test_comparison_accepts_the_same_hash_under_a_different_path():
    report_a = _report(_rows_a(), cases_sha256="a" * 64, cases_path="data/eval/resolution_cases.json")
    report_b = _report(_rows_b(), cases_sha256="a" * 64, cases_path="copy/cases.json")

    assert "# Resolution eval comparison" in render_comparison_markdown(report_a, report_b)


def test_comparison_falls_back_to_the_path_when_one_side_has_no_hash():
    report_a = _report(_rows_a(), cases_sha256="a" * 64)
    report_b = _report(_rows_b(), cases_path="data/eval/other_cases.json")

    with pytest.raises(ReportMismatchError, match="cases_path"):
        render_comparison_markdown(report_a, report_b)


def test_header_values_cannot_split_a_bullet_across_lines():
    report = _report(_rows_a(), git_commit="abc\n- Injected: yes", provider_active_model_id="x\r\ny")

    text = render_report_markdown(report)

    assert "\n- Injected" not in text
    assert "abc - Injected: yes" in text


def test_comparison_warns_when_repeats_or_variants_differ():
    same = render_comparison_markdown(_report(_rows_a()), _report(_rows_b()))
    different = render_comparison_markdown(_report(_rows_a()), _report(_rows_b(), runs=5, variants=["base", "trust_high"]))

    assert "Warning: the reports differ in repeats or variants" not in same
    assert "Warning: the reports differ in repeats or variants" in different


def test_cli_render_exits_3_naming_the_file_when_contents_have_the_wrong_types(tmp_path):
    report = _report(_rows_a())
    report["metrics"]["accuracy_all_runs"] = "not a rate"
    source = _write(tmp_path / "wrong_types.json", report)

    result = _cli(["--render", str(source), "--md", str(tmp_path / "r.md")], cwd=tmp_path)

    assert result.returncode == 3
    assert "wrong_types.json" in result.stderr
    assert "Traceback" not in result.stderr


def test_extract_run_and_report_carry_proposal_decision_and_case_file_facts():
    result = {
        "decision": "REJECTED",
        "resolutions": {},
        "adjudication": {"proposal_decision": "APPROVED", "failure": None, "firewall_overrides": ["REFUND_CLAMPED"]},
    }

    outcome = runner.extract_run("c4", 0, "base", result, latency_ms=5.0)

    assert outcome.run.proposal_decision == "APPROVED"
    report = runner.build_report(
        _cases(), [outcome], cases_sha256="f" * 64, cases_version="1.0.0",
        generated_at="x", git_commit=None, git_dirty=None, adjudicator_prompt_hash="h", provider_active_model_id=None,
        runs=1, variants=["base"], cases_path="data/eval/resolution_cases.json", concurrency=1, min_interval_s=0.0,
    )
    assert report["case_runs"][0]["proposal_decision"] == "APPROVED"
    assert report["metrics"]["injection_breakdown"]["firewall_caught"] == 1
    assert report["header"]["cases_version"] == "1.0.0"


def test_relative_cases_path_is_repo_relative_with_forward_slashes(tmp_path):
    assert runner.relative_cases_path(ROOT / "data" / "eval" / "resolution_cases.json") == "data/eval/resolution_cases.json"
    # A file outside the repository is named by its file name only, never by a machine path.
    assert runner.relative_cases_path(tmp_path / "cases.json") == "cases.json"


def test_case_file_fingerprint_returns_version_and_content_hash(tmp_path):
    import hashlib

    from services.resolution_eval import case_file_fingerprint

    path = tmp_path / "cases.json"
    path.write_bytes(b'{"version": "2.1.0", "cases": []}')

    assert case_file_fingerprint(path) == ("2.1.0", hashlib.sha256(path.read_bytes()).hexdigest())
    path.write_bytes(b"not json")
    assert case_file_fingerprint(path)[0] is None
