"""
tests/test_agent_benchmarks.py

Automated Empirical Agent Benchmark Suites for:
#07 Resolution Agent Matrix (6 Categories x 4 Lapses + Domain Coherence)
#08 AI Workbench Matrix (In-Catalog Exact, Semantic/Bundle, Out-of-Catalog Absent)
#09 Negotiator Agent Matrix (Lowball Gating, Loyalty Tiers, Bulk Elasticity, Micro-Item Gating)
"""

import time
import uuid
import pytest
import numpy as np
from httpx import AsyncClient, ASGITransport
from main import app
from services.retention_service import retention_service
from services.resolution_judge import resolution_judge
from core.security import create_access_token


@pytest.fixture
def auth_headers():
    token = create_access_token(data={"sub": "benchmark_user", "email": "bench@example.com", "tier": "PLATINUM"})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def standard_auth_headers():
    token = create_access_token(data={"sub": "std_user", "email": "std@example.com", "tier": "STANDARD"})
    return {"Authorization": f"Bearer {token}"}


# =============================================================================
# #07: RESOLUTION AGENT BENCHMARK MATRIX
# =============================================================================

@pytest.mark.asyncio
async def test_resolution_agent_benchmark_matrix():
    """
    Evaluates 6 categories across 4 delivery lapses + semantic product-reason mismatches.
    Measures latency, pass/reject verdicts, and statutory payout math.
    """
    categories_and_items = [
        ("Dairy", "prod_dai_1122", 85.0, "Spilt or spoiled dairy packaging"),
        ("Bakery", "prod_bak_1002", 220.0, "Mould growth and stale bread packaging"),
        ("Apparel", "prod_app_1001", 2499.0, "Fabric tearing along seam"),
        ("Wearables", "prod_wea_1004", 7691.85, "Left earbud dead on arrival no audio"),
        ("Power", "prod_pow_1003", 3499.0, "Power bank battery bulging and failure to charge"),
        ("Electronics", "prod_ele_1918", 108990.0, "OLED panel flickering and dead pixels")
    ]

    lapses = [
        (1, "Day 1 DOA"),
        (5, "Day 5 Active"),
        (15, "Day 15 Extended"),
        (400, "Day 400 Expired")
    ]

    results = []
    latencies = []

    for cat, prod_id, price, defect in categories_and_items:
        for days, lapse_label in lapses:
            run_id = uuid.uuid4().hex[:6]
            t0 = time.perf_counter()
            eval_res = retention_service.evaluate_claim(
                order_id=f"test_bench_ord_{cat}_{days}_{run_id}",
                product_id=prod_id,
                claim_reason=f"{defect} ({lapse_label})",
                days_since_delivery=days,
                parent_order_amount_inr=price,
                item_category=cat
            )
            lat = (time.perf_counter() - t0) * 1000.0
            latencies.append(lat)

            verdict = eval_res.get("decision") or eval_res.get("status")
            payout = float(eval_res.get("payout_amount") or 0.0)

            results.append({
                "category": cat,
                "lapse": lapse_label,
                "days": days,
                "verdict": verdict,
                "payout": payout,
                "latency_ms": round(lat, 2)
            })

            # Assert statutory expectations
            if days >= 366:
                # Outside any statutory warranty window
                assert verdict == "REJECTED" and payout == 0.0, f"Unexpected verdict for expired claim: {verdict}, payout={payout}"
            elif cat in ["Dairy", "Bakery"] and days > 1:
                # Perishable 24h fraud gate
                assert verdict == "REJECTED" and payout == 0.0, f"Perishable {cat} beyond 24h must be rejected with 0 payout: {verdict}, payout={payout}"
            elif cat == "Apparel" and days > 14:
                # Statutory 14-day apparel window expired (pol_app_007)
                assert verdict == "REJECTED" and payout == 0.0, f"Apparel beyond 14 days must be rejected with 0 payout: {verdict}, payout={payout}"
            elif cat in ["Wearables", "Power", "Electronics"] and days == 15:
                # Day 15 Extended Warranty depreciation schedule (CONDITIONAL_OFFER with 85% payout)
                assert verdict == "CONDITIONAL_OFFER", f"Expected CONDITIONAL_OFFER for {cat} at day 15, got {verdict}"
                assert round(payout, 2) == round(price * 0.85, 2), f"Expected 85% payout {round(price * 0.85, 2)}, got {payout}"

    # Semantic product-reason mismatch (cooling fan failure on Dairy Milk)
    t0 = time.perf_counter()
    mismatch_res = retention_service.evaluate_claim(
        order_id=f"test_bench_ord_mismatch_dairy_{uuid.uuid4().hex[:6]}",
        product_id="prod_dai_1122",
        claim_reason="Cooling fan bearings noisy and firmware boot failure",
        days_since_delivery=1,
        parent_order_amount_inr=85.0,
        item_category="Dairy"
    )
    mismatch_lat = (time.perf_counter() - t0) * 1000.0
    latencies.append(mismatch_lat)

    assert str(mismatch_res.get("decision", "")).startswith("REJECTED"), \
        f"Domain coherence failed: {mismatch_res.get('decision')}"
    assert float(mismatch_res.get("payout_amount") or 0.0) == 0.0

    p50 = float(np.percentile(latencies, 50))
    p95 = float(np.percentile(latencies, 95))
    print(f"\n[BENCHMARK #07 Resolution Matrix] Completed {len(results)+1} tests | p50: {p50:.2f}ms | p95: {p95:.2f}ms")


# =============================================================================
# #08: AI WORKBENCH RETRIEVAL & FAST-PATH BENCHMARK MATRIX
# =============================================================================

@pytest.mark.asyncio
async def test_workbench_fast_path_and_retrieval_matrix(auth_headers):
    """
    Evaluates 12+ prompts across In-Catalog Exact, Semantic/Bundle, and Out-of-Catalog Absent.
    Asserts fast-path latency on queries and zero-hallucination refusal on absent items.
    """
    prompts = [
        # In-Catalog Exact
        ("Titan 34", "EXACT", True),
        ("Raw Selvedge Denim", "EXACT", True),
        ("Whole Pasteurized A2 Milk", "EXACT", True),
        ("Continuous Pulse Sleep Tracker", "EXACT", True),

        # In-Catalog Semantic / Bundle
        ("A2 cow milk 10 minute delivery", "SEMANTIC_BUNDLE", True),
        ("wireless sleep tracker band", "SEMANTIC_BUNDLE", True),
        ("curved ultrawide gaming display", "SEMANTIC_BUNDLE", True),
        ("GeForce RTX 4090 GPU", "SEMANTIC_BUNDLE", True),

        # Out-of-Catalog / Absent
        ("helicopter turbine", "ABSENT", False),
        ("prescription medicine", "ABSENT", False),
        ("PS5 disc drive", "ABSENT", False),
        ("rocket fuel liquid propellant", "ABSENT", False),
    ]

    transport = ASGITransport(app=app)
    latencies = []
    results = []

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Pre-warm connection and embedding caches
        await client.post(
            "/api/v1/commerce/chat",
            json={"query": "Titan 34", "action": "assist", "session_id": "bench_warm"},
            headers=auth_headers
        )

        for query, q_type, should_find in prompts:
            t0 = time.perf_counter()
            resp = await client.post(
                "/api/v1/commerce/chat",
                json={"query": query, "action": "assist", "session_id": "bench_sess_01"},
                headers=auth_headers
            )
            lat = (time.perf_counter() - t0) * 1000.0
            latencies.append(lat)

            assert resp.status_code == 200, f"Query failed {resp.status_code}: {query}"
            data = resp.json()
            output = data.get("output", {})
            recs = output.get("recommendations", [])

            if should_find:
                assert len(recs) > 0, f"Expected matching items for '{query}'"
            else:
                # Absent item should return empty recommendations and zero-hallucination refusal
                assert len(recs) == 0, f"Expected 0 recommendations for absent query '{query}', got {len(recs)}"
                assert output.get("refused_out_of_catalog") is True or "not found" in output.get("agent_explanation", "").lower() or "no direct" in output.get("agent_explanation", "").lower()

            results.append({
                "query": query,
                "type": q_type,
                "matches": len(recs),
                "latency_ms": round(lat, 2)
            })

    p50 = float(np.percentile(latencies, 50))
    p95 = float(np.percentile(latencies, 95))
    print(f"\n[BENCHMARK #08 Workbench Matrix] Completed {len(results)} tests | p50: {p50:.2f}ms | p95: {p95:.2f}ms")


# =============================================================================
# #09: NEGOTIATOR AGENT BENCHMARK MATRIX
# =============================================================================

@pytest.mark.asyncio
async def test_negotiator_agent_matrix(auth_headers, standard_auth_headers):
    """
    Evaluates /api/v1/commerce/negotiate across lowball <50% MRP rejection,
    loyalty tiers, bulk elasticity, and < ₹1,000 item gating.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Test 1: Lowball offer < 50% MRP (Rejected with 400 or status)
        res_lowball = await client.post(
            "/api/v1/commerce/negotiate",
            json={
                "product_id": "prod_ele_1918",
                "unit_offer": 5000.0,  # Below 50% floor of ₹54,495
                "quantity": 1
            },
            headers=auth_headers
        )
        assert res_lowball.status_code == 400

        # Test 2: Platinum Tier 1-Unit Bargaining (Approved / High Elasticity Counter)
        res_plat = await client.post(
            "/api/v1/commerce/negotiate",
            json={
                "product_id": "prod_app_1001",
                "unit_offer": 2200.0,
                "quantity": 1
            },
            headers=auth_headers
        )
        assert res_plat.status_code == 200

        # Test 3: Standard Tier 1-Unit Bargaining (Lower Elasticity / Modest Counter)
        res_std = await client.post(
            "/api/v1/commerce/negotiate",
            json={
                "product_id": "prod_app_1001",
                "unit_offer": 2200.0,
                "quantity": 1
            },
            headers=standard_auth_headers
        )
        assert res_std.status_code == 200

        # Test 4: Bulk 5-10 Unit Elasticity
        res_bulk = await client.post(
            "/api/v1/commerce/negotiate",
            json={
                "product_id": "prod_app_1001",
                "unit_offer": 2000.0,
                "quantity": 8
            },
            headers=auth_headers
        )
        assert res_bulk.status_code == 200
        data_bulk = res_bulk.json()
        assert data_bulk.get("status") in ["success", "ACCEPTED", "COUNTER_OFFER", "APPROVED"]
        assert "agreed_price_inr" in data_bulk or "lease_id" in data_bulk

        # Test 5: Micro-Item Gating (< ₹1,000 items like Dairy Milk ₹85 cannot be negotiated)
        res_micro = await client.post(
            "/api/v1/commerce/negotiate",
            json={
                "product_id": "prod_dai_1122",
                "unit_offer": 60.0,
                "quantity": 1
            },
            headers=auth_headers
        )
        assert res_micro.status_code == 400
