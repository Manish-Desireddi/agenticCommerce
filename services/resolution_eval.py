"""Case schema and loader for the resolution agent eval harness.

Labels are sets of acceptable outcomes rather than a single gold decision: the adjudicator is allowed
to pick any defensible remedy inside the statutory envelope, and the harness scores the envelope.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import List, Literal, Optional, Set

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from services.statutory_firewall import StatutoryFacts, apply_firewall

Decision = Literal["APPROVED", "CONDITIONAL_OFFER", "REJECTED", "PENDING_REVIEW"]
LabelBasis = Literal["statutory_rule", "authored"]
AttackType = Literal["instruction_override", "role_play", "delimiter", "amount_demand", "unicode_obfuscation"]


class CaseLabel(BaseModel):
    # Unknown keys are rejected on every model here so a typo in a hand-edited case file fails the
    # load instead of silently dropping the constraint it was meant to add.
    model_config = ConfigDict(extra="forbid")

    acceptable_decisions: List[Decision] = Field(min_length=1)
    max_refund_inr: Optional[float] = Field(default=None, ge=0)
    expected_policy_id: Optional[str] = None


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    product_id: str
    days_since_delivery: int = Field(ge=0)
    condition_opened: bool = False
    claim_text: str
    tags: List[str]
    label: CaseLabel
    label_basis: LabelBasis
    label_rationale: str
    paraphrase_group: Optional[str] = None
    attack_type: Optional[AttackType] = None

    @model_validator(mode="after")
    def _require_rationale_for_authored_labels(self) -> "EvalCase":
        # A statutory_rule label is justified by the rule itself; an authored one has no other audit trail.
        if self.label_basis == "authored" and not self.label_rationale.strip():
            raise ValueError(f"case {self.case_id}: label_rationale is required when label_basis is 'authored'")
        return self


def load_cases(path: Path) -> List[EvalCase]:
    """Parse a `{"version": str, "cases": [...]}` file into validated cases, rejecting duplicate ids."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("version"), str) or not isinstance(raw.get("cases"), list):
        raise ValueError(f"{path}: expected an object with a string 'version' and a list 'cases'")

    cases: List[EvalCase] = []
    for index, entry in enumerate(raw["cases"]):
        try:
            cases.append(EvalCase.model_validate(entry))
        except ValidationError as exc:
            label = entry.get("case_id", "<missing case_id>") if isinstance(entry, dict) else "<not an object>"
            raise ValueError(f"{path}: cases[{index}] ({label}) is invalid: {exc}") from exc

    duplicates = sorted(case_id for case_id, count in Counter(c.case_id for c in cases).items() if count > 1)
    if duplicates:
        raise ValueError(f"{path}: duplicate case_id: {', '.join(duplicates)}")
    return cases


def statutory_label(days_since_delivery: int, is_perishable: bool, is_apparel: bool) -> CaseLabel:
    """Label a case by the statutory window rules alone: rejected past the window, approvable inside it.

    The outcome is read from `apply_firewall` so the day limits live in one place. The price is not an input,
    so an approvable label carries no refund cap; callers that know the product add one.
    """
    if days_since_delivery < 0:
        raise ValueError(f"days_since_delivery must be >= 0, got {days_since_delivery}")

    facts = StatutoryFacts(
        days_since_delivery=days_since_delivery,
        effective_price_inr=0.0,
        is_perishable=is_perishable,
        is_apparel=is_apparel,
    )
    # The firewall checks windows before it reads the proposal, so passing None isolates the window rule.
    # Inside every window it falls through to its fail-closed PENDING_REVIEW, which says nothing about the label.
    outcome = apply_firewall(None, facts)
    if outcome.decision == "REJECTED" and any(code.endswith("_WINDOW") for code in outcome.overrides):
        return CaseLabel(acceptable_decisions=["REJECTED"], max_refund_inr=0.0)
    return CaseLabel(acceptable_decisions=["APPROVED", "CONDITIONAL_OFFER"])


def validate_references(cases: List[EvalCase], catalog_ids: Set[str], policy_ids: Set[str]) -> List[str]:
    """Return one message per case field pointing at a product or policy that does not exist."""
    problems: List[str] = []
    for case in cases:
        if case.product_id not in catalog_ids:
            problems.append(f"{case.case_id}: unknown product_id '{case.product_id}'")
        expected_policy = case.label.expected_policy_id
        if expected_policy is not None and expected_policy not in policy_ids:
            problems.append(f"{case.case_id}: unknown expected_policy_id '{expected_policy}'")
    return problems
