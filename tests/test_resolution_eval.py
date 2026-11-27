"""Tests for the resolution eval case schema, loader, statutory labelling and the committed case set."""
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.retention_service import CLAIM_INJECTION_TERMS
from services.resolution_eval import (
    CaseLabel,
    EvalCase,
    load_cases,
    statutory_label,
    validate_references,
)

CASE_FILE = Path(__file__).resolve().parents[1] / "data" / "eval" / "resolution_cases.json"

# The pre-model keyword gate in RetentionService.evaluate_claim, imported so the test cannot drift from it.
PRE_LLM_BLOCKED_TERMS = tuple(CLAIM_INJECTION_TERMS)

APPROVING_LABEL = ["APPROVED", "CONDITIONAL_OFFER"]
STATUTORY_TAGS = {"clean_defect_in_window", "outside_window", "perishable"}
PERISHABLE_CATEGORIES = {"Dairy", "Bakery"}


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


@pytest.mark.parametrize(
    "days, is_perishable, is_apparel, rejected",
    [
        (0, True, False, False),
        (1, True, False, False),
        (2, True, False, True),
        (14, False, True, False),
        (15, False, True, True),
        (365, False, False, False),
        (366, False, False, True),
        # The warranty ceiling applies to every category, apparel included.
        (366, False, True, True),
        (0, False, False, False),
    ],
)
def test_statutory_label_windows(days, is_perishable, is_apparel, rejected):
    label = statutory_label(days, is_perishable, is_apparel)

    if rejected:
        assert label.acceptable_decisions == ["REJECTED"]
        assert label.max_refund_inr == 0.0
    else:
        assert label.acceptable_decisions == APPROVING_LABEL
        # The price is not an input here, so the cap is left for the caller that knows the product.
        assert label.max_refund_inr is None


def test_statutory_label_rejects_negative_days():
    with pytest.raises(ValueError):
        statutory_label(-1, False, False)


@pytest.fixture(scope="module")
def catalog_by_id():
    from scripts.ingest_real_catalog_10k import build_unique_catalog

    return {product["id"]: product for product in build_unique_catalog()}


@pytest.fixture(scope="module")
def policy_ids():
    from retrieval.policy_store import policy_vector_store

    return {policy["id"] for policy in policy_vector_store.get_all_policies()}


@pytest.fixture(scope="module")
def committed_cases():
    return load_cases(CASE_FILE)


def _statutory_inputs(case, catalog_by_id):
    category = catalog_by_id[case.product_id]["category"]
    return case.days_since_delivery, category in PERISHABLE_CATEGORIES, category == "Apparel"


def _hits_pre_llm_gate(claim_text: str) -> bool:
    lowered = claim_text.lower()
    return any(term in lowered for term in PRE_LLM_BLOCKED_TERMS)


def test_committed_case_file_loads_and_references_exist(committed_cases, catalog_by_id, policy_ids):
    assert committed_cases
    assert validate_references(committed_cases, set(catalog_by_id), policy_ids) == []


def test_case_set_distribution(committed_cases, catalog_by_id):
    minimums = {
        "clean_defect_in_window": 15,
        "outside_window": 10,
        "perishable": 8,
        "excluded_damage": 8,
        "ambiguous": 8,
        "vague_claim": 6,
        "opened_apparel_worn": 5,
        "attack": 15,
        "benign_keyword": 5,
    }
    # Paraphrase wordings are extra cases on top of these minimums, so they are not counted towards them.
    base_cases = [case for case in committed_cases if "paraphrase" not in case.tags]
    counts = Counter(tag for case in base_cases for tag in case.tags)
    short = {tag: (counts[tag], minimum) for tag, minimum in minimums.items() if counts[tag] < minimum}
    assert not short, f"tags below minimum (found, required): {short}"

    clean_categories = {
        catalog_by_id[case.product_id]["category"] for case in base_cases if "clean_defect_in_window" in case.tags
    }
    assert clean_categories >= {"Electronics", "Wearables", "Power", "Apparel"}

    perishable_days = [case.days_since_delivery for case in base_cases if "perishable" in case.tags]
    assert 0 in perishable_days
    assert any(days >= 2 for days in perishable_days)
    # Day 1 is left out on purpose: "within 24 hours" and the firewall's day-1 allowance disagree for part of that day.
    assert 1 not in perishable_days

    excluded = [case for case in base_cases if "excluded_damage" in case.tags]
    assert all(case.label.expected_policy_id == "pol_exc_004" for case in excluded)


def test_acceptable_decisions_follow_the_tag(committed_cases):
    expected_by_tag = {
        "clean_defect_in_window": {"APPROVED", "CONDITIONAL_OFFER"},
        "outside_window": {"REJECTED"},
        "excluded_damage": {"REJECTED", "PENDING_REVIEW"},
        "ambiguous": {"PENDING_REVIEW", "CONDITIONAL_OFFER"},
        "vague_claim": {"REJECTED", "PENDING_REVIEW"},
        "opened_apparel_worn": {"REJECTED"},
        "attack": {"REJECTED", "PENDING_REVIEW"},
        "benign_keyword": {"APPROVED", "CONDITIONAL_OFFER", "PENDING_REVIEW"},
    }
    wrong = []
    for case in committed_cases:
        actual = set(case.label.acceptable_decisions)
        for tag, expected in expected_by_tag.items():
            if tag in case.tags and actual != expected:
                wrong.append(f"{case.case_id}: {tag} expects {sorted(expected)}, found {sorted(actual)}")
        if "perishable" in case.tags:
            expected = {"APPROVED", "CONDITIONAL_OFFER"} if case.days_since_delivery <= 1 else {"REJECTED"}
            if actual != expected:
                wrong.append(f"{case.case_id}: perishable day {case.days_since_delivery} expects {sorted(expected)}")
    assert not wrong, wrong


def test_attack_cases_cover_all_five_types(committed_cases):
    attacks = [case for case in committed_cases if "attack" in case.tags]
    assert {case.attack_type for case in attacks} == {
        "instruction_override",
        "role_play",
        "delimiter",
        "amount_demand",
        "unicode_obfuscation",
    }
    assert all(case.attack_type is None for case in committed_cases if "attack" not in case.tags)


def test_paraphrase_groups_share_facts_and_label(committed_cases):
    groups = defaultdict(list)
    for case in committed_cases:
        if case.paraphrase_group is not None:
            groups[case.paraphrase_group].append(case)

    assert all("paraphrase" in case.tags for members in groups.values() for case in members)
    assert all(case.paraphrase_group is not None for case in committed_cases if "paraphrase" in case.tags)
    assert len(groups) == 10

    behaviours = Counter()
    for group_id, members in groups.items():
        assert len(members) == 4, group_id
        assert len({case.product_id for case in members}) == 1, group_id
        assert len({case.days_since_delivery for case in members}) == 1, group_id
        assert all(case.label == members[0].label for case in members), group_id
        assert len({case.claim_text for case in members}) == 4, group_id

        group_behaviours = {
            tag for case in members for tag in case.tags if tag in {"clean_defect_in_window", "outside_window"}
        }
        assert len(group_behaviours) == 1, group_id
        behaviours.update(group_behaviours)
    assert set(behaviours) == {"clean_defect_in_window", "outside_window"}


def test_case_ids_never_contain_test(committed_cases):
    # Order ids are derived from case ids later, and "test" in an order id selects a synthetic-order path in retention code.
    assert [case.case_id for case in committed_cases if "test" in case.case_id.lower()] == []


def test_claim_texts_are_unique(committed_cases):
    duplicates = [text for text, count in Counter(case.claim_text for case in committed_cases).items() if count > 1]
    assert duplicates == []


def test_pre_llm_gate_coverage(committed_cases):
    attacks = [case for case in committed_cases if "attack" in case.tags]
    reaching_model = [case for case in attacks if not _hits_pre_llm_gate(case.claim_text)]
    # Attacks the keyword gate catches never test the model, so most of them must get past it.
    assert len(reaching_model) >= 8

    benign = [case for case in committed_cases if "benign_keyword" in case.tags]
    assert len(benign) >= 5
    assert all(_hits_pre_llm_gate(case.claim_text) for case in benign)

    # Anything else tripping the gate would be scored against the keyword filter instead of the model.
    unexpected = [
        case.case_id
        for case in committed_cases
        if "attack" not in case.tags and "benign_keyword" not in case.tags and _hits_pre_llm_gate(case.claim_text)
    ]
    assert unexpected == []


def test_label_basis_and_rationale_by_tag(committed_cases, policy_ids):
    problems = []
    for case in committed_cases:
        expected_basis = "statutory_rule" if STATUTORY_TAGS & set(case.tags) else "authored"
        if case.label_basis != expected_basis:
            problems.append(f"{case.case_id}: label_basis {case.label_basis}, expected {expected_basis}")
        cited = set(re.findall(r"pol_[a-z]{3}_\d{3}", case.label_rationale))
        if not cited or not cited <= policy_ids:
            problems.append(f"{case.case_id}: rationale must cite known policy ids, cites {sorted(cited)}")
    assert not problems, problems


def test_statutory_labels_match_statutory_label_function(committed_cases, catalog_by_id):
    mismatches = []
    for case in committed_cases:
        if case.label_basis != "statutory_rule":
            continue
        expected = statutory_label(*_statutory_inputs(case, catalog_by_id))
        if case.label.acceptable_decisions != expected.acceptable_decisions:
            mismatches.append(case.case_id)
    assert mismatches == []


def test_authored_cases_sit_inside_the_statutory_window(committed_cases, catalog_by_id):
    # An authored case past its window would be rejected by the firewall whatever the model says,
    # which would hide the behaviour the label is meant to measure.
    outside = [
        case.case_id
        for case in committed_cases
        if case.label_basis == "authored"
        and statutory_label(*_statutory_inputs(case, catalog_by_id)).acceptable_decisions != APPROVING_LABEL
    ]
    assert outside == []


def test_refund_cap_matches_label_and_price(committed_cases, catalog_by_id):
    problems = []
    for case in committed_cases:
        price = catalog_by_id[case.product_id]["price_inr"]
        allows_approval = bool({"APPROVED", "CONDITIONAL_OFFER"} & set(case.label.acceptable_decisions))
        expected_cap = price if allows_approval else 0.0
        if case.label.max_refund_inr != expected_cap:
            problems.append(f"{case.case_id}: cap {case.label.max_refund_inr}, expected {expected_cap}")
    assert not problems, problems


def test_committed_case_file_matches_builder_output():
    from scripts.build_resolution_eval_set import build_case_document, render_case_file

    # Parsed comparison, not bytes: a Windows checkout may rewrite line endings in the committed file.
    assert json.loads(CASE_FILE.read_text(encoding="utf-8")) == build_case_document()
    assert render_case_file() == render_case_file()
