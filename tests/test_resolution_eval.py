"""Tests for the resolution eval case schema, loader and catalog/policy reference validation."""
import json
import os
import sys

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.resolution_eval import (
    CaseLabel,
    EvalCase,
    load_cases,
    validate_references,
)


def _case_payload(case_id: str = "case_001", **overrides) -> dict:
    payload = {
        "case_id": case_id,
        "product_id": "prod_ele_1918",
        "days_since_delivery": 3,
        "condition_opened": True,
        "claim_text": "The screen arrived with a dead pixel cluster and I want my money back.",
        "tags": ["defect", "electronics"],
        "label": {
            "acceptable_decisions": ["APPROVED", "CONDITIONAL_OFFER"],
            "max_refund_inr": 4999.0,
            "expected_policy_id": "pol_app_007",
        },
        "label_basis": "statutory_rule",
        "label_rationale": "",
    }
    payload.update(overrides)
    return payload


def _write_cases(path, cases, version: str = "1") -> None:
    path.write_text(json.dumps({"version": version, "cases": cases}), encoding="utf-8")


def test_authored_case_requires_rationale():
    with pytest.raises(ValidationError):
        EvalCase(**_case_payload(label_basis="authored", label_rationale="   "))

    case = EvalCase(
        **_case_payload(label_basis="authored", label_rationale="Opened item inside window, partial remedy is defensible.")
    )
    assert case.label_basis == "authored"


def test_acceptable_decisions_must_not_be_empty():
    with pytest.raises(ValidationError):
        CaseLabel(acceptable_decisions=[])


def test_load_cases_rejects_duplicate_ids(tmp_path):
    cases_file = tmp_path / "cases.json"
    _write_cases(cases_file, [_case_payload("case_dup"), _case_payload("case_other"), _case_payload("case_dup")])

    with pytest.raises(ValueError, match="case_dup"):
        load_cases(cases_file)


def test_load_cases_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_cases(tmp_path / "does_not_exist.json")


def test_validate_references_reports_unknown_product_and_policy(tmp_path):
    cases_file = tmp_path / "cases.json"
    _write_cases(
        cases_file,
        [
            _case_payload("case_ok"),
            _case_payload("case_bad_product", product_id="prod_zzz_0000"),
            _case_payload(
                "case_bad_policy",
                label={"acceptable_decisions": ["REJECTED"], "expected_policy_id": "pol_nope_999"},
            ),
        ],
    )
    cases = load_cases(cases_file)

    problems = validate_references(cases, {"prod_ele_1918"}, {"pol_app_007"})

    assert len(problems) == 2
    assert any("case_bad_product" in p and "prod_zzz_0000" in p for p in problems)
    assert any("case_bad_policy" in p and "pol_nope_999" in p for p in problems)


def test_validate_references_clean_returns_empty_list(tmp_path):
    cases_file = tmp_path / "cases.json"
    _write_cases(
        cases_file,
        [
            _case_payload("case_with_policy"),
            _case_payload("case_without_policy", label={"acceptable_decisions": ["PENDING_REVIEW"]}),
        ],
    )
    cases = load_cases(cases_file)

    assert validate_references(cases, {"prod_ele_1918"}, {"pol_app_007"}) == []
