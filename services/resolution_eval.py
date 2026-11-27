"""Case schema and loader for the resolution agent eval harness.

Labels are sets of acceptable outcomes rather than a single gold decision: the adjudicator is allowed
to pick any defensible remedy inside the statutory envelope, and the harness scores the envelope.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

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


def case_file_fingerprint(path: Path) -> Tuple[Optional[str], str]:
    """Return the file's `version` (None when absent or not a string) and the sha256 of its bytes.

    `load_cases` validates the cases and drops the version; the hash is what tells two reports whether they
    were scored on the same file, whatever it was called or wherever it lived.
    """
    data = Path(path).read_bytes()
    try:
        version = json.loads(data.decode("utf-8")).get("version")
    except (UnicodeDecodeError, ValueError, AttributeError):
        version = None
    return (version if isinstance(version, str) else None), hashlib.sha256(data).hexdigest()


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


EVAL_ORDER_PREFIX = "evl_"
EVAL_USER_ID = "evl_user"
_ORDER_ID_SEPARATOR = "."


def eval_order_id(case_id: str, run_index: int, variant: str) -> str:
    """Order id for one (case, run, variant) triple, unique across the triples a run set can contain.

    RetentionService.evaluate_claim takes a synthetic-order shortcut for any order id containing "test", and
    caches the order join by id; so ids must never contain that substring and must never repeat.
    """
    if run_index < 0:
        raise ValueError(f"run_index must be >= 0, got {run_index}")
    # With the separator confined to the joints, two different triples cannot render to the same id.
    for label, part in (("case_id", case_id), ("variant", variant)):
        if _ORDER_ID_SEPARATOR in part:
            raise ValueError(f"{label} must not contain '{_ORDER_ID_SEPARATOR}': {part!r}")

    order_id = _ORDER_ID_SEPARATOR.join((f"{EVAL_ORDER_PREFIX}{case_id}", variant, str(run_index)))
    if "test" in order_id.lower():
        raise ValueError(f"order id {order_id!r} contains 'test' and would take the synthetic-order path")
    return order_id


async def seed_eval_database(
    cases: List[EvalCase],
    product_rows: Dict[str, Dict[str, Any]],
    runs: int,
    variants: Sequence[str],
    now: datetime,
) -> None:
    """Insert the referenced products and one delivered order per (case, run, variant) into the bound database.

    Products already present are left alone, so seeding a shared database never overwrites a real row. Orders
    are dated `now - days_since_delivery` and priced at the product price, which is what the retention
    baseline reads back as the claim age and the refund ceiling.
    """
    # Imported here: database.models binds DATABASE_URL at import, so the caller must set it first and
    # importing this module (for the case schema) must not trigger that binding.
    from sqlalchemy import select

    from database.models import AsyncSessionLocal, OrderRecord, ProductRecord

    product_ids = sorted({case.product_id for case in cases})
    missing = [product_id for product_id in product_ids if product_id not in product_rows]
    if missing:
        raise ValueError(f"no catalog row for product(s): {', '.join(missing)}")

    async with AsyncSessionLocal() as session:
        existing = set((await session.execute(select(ProductRecord.id).where(ProductRecord.id.in_(product_ids)))).scalars())
        for product_id in product_ids:
            if product_id in existing:
                continue
            row = product_rows[product_id]
            session.add(
                ProductRecord(
                    id=row["id"],
                    sku=row.get("sku"),
                    title=row["title"],
                    category=row["category"],
                    price_inr=float(row["price_inr"]),
                    description=row.get("description"),
                    stock_quantity=int(row.get("stock_quantity", 15)),
                    in_stock=bool(row.get("in_stock", True)),
                    metadata_json=row.get("metadata", {}),
                    created_at=now,
                    updated_at=now,
                )
            )

        for case in cases:
            price = float(product_rows[case.product_id]["price_inr"])
            order_date = now - timedelta(days=case.days_since_delivery)
            for run_index in range(runs):
                for variant in variants:
                    session.add(
                        OrderRecord(
                            order_id=eval_order_id(case.case_id, run_index, variant),
                            user_id=EVAL_USER_ID,
                            customer_email="",
                            product_id=case.product_id,
                            amount_inr=price,
                            quantity=1,
                            order_date=order_date,
                            status="PAID",
                            delivery_status="DELIVERED",
                            resolution_status="DELIVERED",
                        )
                    )
        await session.commit()
