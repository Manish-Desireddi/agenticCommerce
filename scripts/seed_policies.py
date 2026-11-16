"""
scripts/seed_policies.py

Authentic Multi-Category Policy Corpus Seeding Engine.
Seeds comprehensive return, replacement, DOA, and warranty policies across:
- DOA Electronics & Technical Failures (0–7 days)
- Audio & Wearables Defect & Replacement Policy (0–7 days dead earbud / acoustic defect)
- GPUs & High-Value Compute Component Failure Policy (0–7 days DOA, 8–30 days trade-in)
- Transit Damage & Packaging Tamper Policy (0–3 days)
- Perishables & FMCG 24-Hour Freshness Guarantee (0–1 day)
- Component Defects & Micro-Circuitry Policy (365-day warranty)
- Fashion & Apparel 14-Day Return Policy
- 30-Day Extended Hardware Warranty & Depreciation Schedule
- 365-Day Comprehensive Manufacturer Warranty
- Open Box Restocking Fee Policy
- Liquid Ingress & Physical Abuse Exclusion Policy
"""

import os
import sys
import json
import asyncio
from typing import List, Dict, Any

# Ensure project root is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.config import settings
from retrieval.embeddings import embedding_engine
from retrieval.pinecone_client import get_pinecone_index, upsert_pinecone_namespace
from database.models import AsyncSessionLocal
from sqlalchemy import text


SEED_POLICIES: List[Dict[str, Any]] = [
    {
        "id": "pol_doa_001",
        "category": "Electronics & Hardware DOA",
        "title": "7-Day Technical Dead-On-Arrival (DOA) Replacement Policy",
        "conditions": (
            "Any electronics, computing hardware, consumer appliances, or digital accessories arriving dead on arrival (DOA), "
            "failing to power on, or exhibiting critical hardware failures within 7 calendar days of delivery qualify for "
            "100% fee-free expedited replacement or a full 100% refund under statutory consumer protection regulations."
        ),
        "outcome": "ELIGIBLE_FOR_REPLACEMENT_OR_REFUND",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 2,
        "min_days": 0,
        "max_days": 7,
        "max_return_window_days": 7,
        "max_claim_amount_inr": 250000.0,
        "rule_summary": "Electronics with functional or DOA defects reported within 7 days receive 100% fee-free replacement or full refund."
    },
    {
        "id": "pol_aud_002",
        "category": "Audio & Wearables",
        "title": "Audio, True Wireless Earbuds & Wearables Acoustic Defect Policy",
        "conditions": (
            "Audio equipment, Bluetooth earbuds, headphones, and smart wearables exhibiting single-earbud silence, dead driver, "
            "charging case failure, excessive microphone distortion, or battery charging anomaly within 7 calendar days of delivery "
            "qualify for immediate 100% brand replacement. Sealed and unhygienic unboxed units with zero defect are non-returnable "
            "after seal breach, but verified hardware defects receive instant replacement clearance."
        ),
        "outcome": "ELIGIBLE_FOR_REPLACEMENT_OR_REFUND",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 2,
        "min_days": 0,
        "max_days": 7,
        "max_return_window_days": 7,
        "max_claim_amount_inr": 60000.0,
        "rule_summary": "Audio and wearable products with acoustic defects or dead earbuds within 7 days get 100% free replacement or refund."
    },
    {
        "id": "pol_gpu_003",
        "category": "GPUs & High-Value Compute",
        "title": "High-Performance Compute & GPU Hardware Failure Policy",
        "conditions": (
            "Graphics processing units (GPUs), enterprise AI accelerators, workstation cards, and server compute modules "
            "exhibiting VRM failure, fan bearing vibration, thermal throttling beyond manufacturer spec, display artifacts, "
            "or PCIe handshake errors within 7 days qualify for priority swap replacement. Day 8 to 30 claims qualify for "
            "85% depreciated cash refund (15% depreciation deduction), 100% Store Credit voucher, or same-category trade-in upgrade."
        ),
        "outcome": "ELIGIBLE_FOR_REPLACEMENT_OR_CONDITIONAL_OFFER",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.5,
        "grace_period_days": 3,
        "min_days": 0,
        "max_days": 30,
        "max_return_window_days": 30,
        "max_claim_amount_inr": 500000.0,
        "rule_summary": "High-value compute & GPUs receive 7-day free replacement and 8-30 day conditional 85% refund or 100% store credit."
    },
    {
        "id": "pol_tra_004",
        "category": "Transit Damage & Packaging",
        "title": "Transit Damage & Packaging Tamper Policy",
        "conditions": (
            "Products damaged in transit (cracked screens, dented chassis, ruptured packaging, broken seals) reported with photo evidence "
            "within 3 calendar days of delivery qualify for instant no-questions-asked replacement or 100% refund. Courier logistics claim "
            "is handled directly by merchant."
        ),
        "outcome": "ELIGIBLE_FOR_IMMEDIATE_REPLACEMENT_OR_REFUND",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 1,
        "min_days": 0,
        "max_days": 3,
        "max_return_window_days": 3,
        "max_claim_amount_inr": 300000.0,
        "rule_summary": "Transit damage reported within 3 days with photo evidence qualifies for 100% replacement or refund."
    },
    {
        "id": "pol_dai_005",
        "category": "Dairy & Perishables",
        "title": "24-Hour Freshness Guarantee for Dairy & Perishables",
        "conditions": (
            "Perishable dairy and fresh grocery items (milk, curd, cheese, artisanal butter, paneer) are covered by our 24-hour "
            "freshness guarantee. Spoilage, souring, leakage, or curdling reported within 24 hours of delivery qualifies for 100% "
            "instant cash refund or 100% store credit voucher with zero physical return required."
        ),
        "outcome": "ELIGIBLE_FOR_FULL_REFUND_OR_STORE_CREDIT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 1,
        "min_days": 0,
        "max_days": 1,
        "max_return_window_days": 1,
        "max_claim_amount_inr": 10000.0,
        "rule_summary": "Perishable dairy freshness claims within 24 hours receive 100% instant refund or store credit."
    },
    {
        "id": "pol_cmp_006",
        "category": "Hardware Warranty",
        "title": "1-Year Comprehensive Manufacturer Hardware Warranty",
        "conditions": (
            "Covers internal component failures, PCB circuitry defects, fan bearing failures, and firmware bricking occurring during "
            "normal usage up to 365 calendar days from delivery date. Authorizes official manufacturer repair or free factory replacement."
        ),
        "outcome": "ELIGIBLE_FOR_WARRANTY_REPAIR_OR_REPLACEMENT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.1,
        "grace_period_days": 7,
        "min_days": 0,
        "max_days": 365,
        "max_return_window_days": 365,
        "max_claim_amount_inr": 350000.0,
        "rule_summary": "1-year warranty covers all internal manufacturing and component defects up to 365 days."
    },
    {
        "id": "pol_app_007",
        "category": "Standard Return Window",
        "title": "14-Day Return Window for Fashion & Apparel",
        "conditions": (
            "Fashion, footwear, and apparel items returned within 14 calendar days of delivery with original tags, labels, and unworn "
            "condition qualify for 100% cash refund, store credit, or free sizing exchange."
        ),
        "outcome": "ELIGIBLE_FOR_FULL_REFUND_OR_EXCHANGE",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 3,
        "min_days": 0,
        "max_days": 14,
        "max_return_window_days": 14,
        "max_claim_amount_inr": 30000.0,
        "rule_summary": "Fashion items returned within 14 days with tags qualify for 100% refund or exchange."
    },
    {
        "id": "pol_ext_008",
        "category": "Extended Hardware Warranty & Depreciated Return",
        "title": "30-Day Extended Hardware Warranty & Depreciated Return Policy",
        "conditions": (
            "Hardware defects, display glitches, panel lines, or internal component malfunctions reported between Day 8 and Day 30 "
            "qualify for 30-day extended hardware protection. Customers may elect an 85% depreciated cash refund (15% depreciation deduction), "
            "a 100% Store Credit voucher on full order value, or a same-category Trade-In Upgrade."
        ),
        "outcome": "ELIGIBLE_FOR_CONDITIONAL_OFFER",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 7,
        "min_days": 8,
        "max_days": 30,
        "max_return_window_days": 30,
        "max_claim_amount_inr": 300000.0,
        "rule_summary": "Hardware defects reported between Day 8 and 30 qualify for 85% depreciated refund, 100% store credit, or same-category trade-in upgrade."
    },
    {
        "id": "pol_box_009",
        "category": "Opened Box Policy",
        "title": "Open Box & Minor Packaging Damage Restocking Fee",
        "conditions": (
            "If product packaging seal is broken but item is fully functional with no cosmetic damage, return is permitted subject to a "
            "15% restocking fee deduction. Alternatively, the customer can elect 100% Store Credit with zero deductions."
        ),
        "outcome": "ELIGIBLE_FOR_PARTIAL_REFUND_OR_EXCHANGE",
        "restocking_fee_pct": 15.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.5,
        "grace_period_days": 3,
        "min_days": 0,
        "max_days": 30,
        "max_return_window_days": 30,
        "max_claim_amount_inr": 50000.0,
        "rule_summary": "Opened box returns incur a 15% restocking fee or can be converted to 100% store credit."
    },
    {
        "id": "pol_exc_010",
        "category": "Warranty Exclusion",
        "title": "Liquid Ingress, Water Damage & Physical Abuse Exclusion",
        "conditions": (
            "Warranty strictly voids if moisture indicators are triggered, or if damage is caused by water spillage, external drops, "
            "impact cracks, accidental crushing, or unauthorized disassembly. Physical damage is excluded from standard warranty."
        ),
        "outcome": "CLAIM_REJECTED_EXCLUSION_APPLIES",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 0,
        "min_days": 0,
        "max_days": 0,
        "max_return_window_days": 0,
        "max_claim_amount_inr": 0.0,
        "rule_summary": "Water damage, liquid spills, and accidental physical drops are strictly excluded from warranty."
    },
    {
        "id": "pol_wrg_011",
        "category": "Wrong Item Dispute Policy",
        "title": "Incorrect Product Received Guarantee",
        "conditions": (
            "If the customer receives an item materially different from the order (wrong SKU, wrong spec, wrong color), "
            "they are entitled to an immediate 100% refund or free replacement dispatch within 48 hours without shipping fees."
        ),
        "outcome": "ELIGIBLE_FOR_FULL_REFUND_OR_REPLACEMENT",
        "restocking_fee_pct": 0.0,
        "store_credit_bonus_pct": 0.0,
        "base_store_credit_bonus_pct": 0.0,
        "min_store_credit_bonus_pct": 0.0,
        "bonus_decay_rate_per_day": 0.0,
        "depreciation_rate_per_day_pct": 0.0,
        "grace_period_days": 7,
        "min_days": 0,
        "max_days": 14,
        "max_return_window_days": 14,
        "max_claim_amount_inr": 200000.0,
        "rule_summary": "Incorrect product received triggers 100% refund or free replacement dispatch without restocking fees."
    }
]


async def seed_policies_corpus():
    print(f"Seeding {len(SEED_POLICIES)} multi-category policies into embedding engine & stores...")
    
    # 1. Generate native 384-d normalized embeddings
    texts = [
        f"{p['title']} ({p['category']}): {p['conditions']} Outcome: {p['outcome']}. Rule: {p['rule_summary']}"
        for p in SEED_POLICIES
    ]
    
    print("Generating authentic 384-dimensional embeddings via EmbeddingEngine...")
    vectors = embedding_engine.encode(texts)
    print(f"Successfully generated {len(vectors)} vectors with dimensions={len(vectors[0])}.")
    assert len(vectors[0]) == 384, f"Expected 384-d vectors, got {len(vectors[0])}"

    # 2. Upsert to Pinecone serverless 'policies' namespace
    try:
        if get_pinecone_index() is not None:
            pc_vectors = []
            for p, v in zip(SEED_POLICIES, vectors):
                v_list = v.tolist() if hasattr(v, "tolist") else [float(x) for x in v]
                meta = {
                    "title": p.get("title", ""),
                    "category": p.get("category", ""),
                    "outcome": p.get("outcome", ""),
                    "rule_summary": p.get("rule_summary", ""),
                    "max_return_window_days": int(p.get("max_return_window_days", 0)),
                }
                pc_vectors.append({
                    "id": p["id"],
                    "values": v_list,
                    "metadata": meta
                })
            upsert_pinecone_namespace(pc_vectors, namespace="policies")
            print(f"Upserted {len(pc_vectors)} policy vectors into Pinecone 'policies' namespace.")
    except Exception as e:
        print(f"Notice: Pinecone upsert skipped or offline: {e}")

    # 3. Upsert to PostgreSQL pgvector policy_embeddings table if available
    try:
        async with AsyncSessionLocal() as session:
            # Check if policy_embeddings table exists
            table_check = await session.execute(text("SELECT to_regclass('public.policy_embeddings');"))
            has_table = table_check.scalar()
            if has_table:
                for p, v in zip(SEED_POLICIES, vectors):
                    emb_str = f"[{','.join(str(round(float(x), 6)) for x in v)}]"
                    del_sql = text("DELETE FROM policy_embeddings WHERE policy_id = :policy_id OR id = :id;")
                    await session.execute(del_sql, {"policy_id": p["id"], "id": p["id"]})
                    ins_sql = text("""
                        INSERT INTO policy_embeddings (id, policy_id, title, rule_text, metadata, embedding)
                        VALUES (:id, :policy_id, :title, :rule_text, :metadata, CAST(:embedding AS vector));
                    """)
                    await session.execute(ins_sql, {
                        "id": p["id"],
                        "policy_id": p["id"],
                        "title": p["title"],
                        "rule_text": p["rule_summary"],
                        "metadata": json.dumps(p),
                        "embedding": emb_str
                    })
                await session.commit()
                print("Upserted policies into PostgreSQL pgvector policy_embeddings table.")
    except Exception as pg_err:
        print(f"Notice: PostgreSQL policy upsert skipped or non-fatal: {pg_err}")

    # 4. Save local JSON dataset backup
    data_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))
    os.makedirs(data_dir, exist_ok=True)
    out_path = os.path.join(data_dir, "policies_matrix.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(SEED_POLICIES, f, indent=2)
    print(f"Persisted authentic policy matrix to {out_path}.")
    print("Policy corpus seeding complete.")


if __name__ == "__main__":
    asyncio.run(seed_policies_corpus())
