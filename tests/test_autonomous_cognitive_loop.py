"""
tests/test_autonomous_cognitive_loop.py

Production Test Suite for Phase 34:
Unified Six-Stage Cognitive Loop across the 6-Agent Specialist Swarm.
"""

import pytest
import asyncio
import time
from core.agent_program import StrategyManager, AgentParadigm, CognitiveStage
from core.mcp_server import mcp_server, CORE_TOOL_SPECS
from core.mcp_client import mcp_client
from core.shadow_router import shadow_router
from retrieval.knowledge_graph import knowledge_graph
from agents.swarm import DYNAMIC_AGENT_REGISTRY, compute_user_loyalty


@pytest.mark.asyncio
async def test_stage_paradigm_routing():
    """Verify StrategyManager routes cognitive queries to COGNITIVE_LOOP paradigm."""
    manager = StrategyManager()
    
    # Negotiation intent
    p1 = manager.select_paradigm("Can you offer a discount on 10 units of Noise smartwatch?")
    assert p1 == AgentParadigm.COGNITIVE_LOOP
    
    # Claim resolution intent
    p2 = manager.select_paradigm("My milk was delivered spoiled yesterday, I need a replacement.")
    assert p2 == AgentParadigm.COGNITIVE_LOOP
    
    # Workstation setup intent
    p3 = manager.select_paradigm("podcasting desk setup under ₹45,000")
    assert p3 == AgentParadigm.COGNITIVE_LOOP


@pytest.mark.asyncio
async def test_declarative_mcp_tool_specs():
    """Verify MCP ToolSpec definitions and availability in MCP server and client."""
    specs = await mcp_client.list_tool_specs()
    assert len(specs) >= 6
    spec_names = {s.get("name") if isinstance(s, dict) else getattr(s, "name", "") for s in specs}
    expected_core = {
        "catalog_discovery",
        "reservation_pricing",
        "policy_checker",
        "tranche_engine",
        "risk_evaluator",
        "knowledge_graph_lookup"
    }
    assert expected_core.issubset(spec_names)

    # Verify MCP Server merges CORE_TOOL_SPECS
    schemas = mcp_server._get_tool_schemas()
    schema_names = {s["name"] for s in schemas}
    assert expected_core.issubset(schema_names)


@pytest.mark.asyncio
async def test_negotiator_dynamic_reservation_pricing(seed_product_costs):
    """Verify MarginOptimizerAgent derives the floor from real unit cost and holds list price otherwise."""
    seed_product_costs({"prod_wea_1004": 2600.0})
    optimizer = DYNAMIC_AGENT_REGISTRY.get("margin_optimizer")
    assert optimizer is not None

    # Wearable with a loaded unit cost: floor derives from cost, not a category guess
    res_wearable = await optimizer.handle_reserve_floor({
        "product_id": "prod_wea_1004",
        "price_inr": 3999.0,
        "category": "Wearables",
        "stock_quantity": 35,
        "user_id": "usr_test_gold"
    })
    assert res_wearable["status"] in ("floor_reserved", "success")
    assert res_wearable["reservation_price"] < 3999.0
    assert res_wearable["floor_available"] is True
    assert res_wearable["unit_cogs_inr"] == 2600.0
    assert res_wearable["cogs_ratio"] == round(2600.0 / 3999.0, 2)
    assert res_wearable["reservation_price"] >= 2600.0
    assert not res_wearable["is_scarce"]
    assert not res_wearable["is_perishable"]

    # Hard Boundary: Perishable item (0% spot discount)
    res_dairy = await optimizer.handle_reserve_floor({
        "product_id": "prod_dai_1122",
        "price_inr": 72.0,
        "category": "Dairy",
        "stock_quantity": 100
    })
    assert res_dairy["is_perishable"] is True
    assert res_dairy["max_discount_pct"] == 0.0
    assert res_dairy["reservation_price"] == 72.0

    # Hard Boundary: Scarce inventory (stock <= 3) (0% spot discount)
    res_scarce = await optimizer.handle_reserve_floor({
        "product_id": "prod_ele_scarce",
        "price_inr": 45000.0,
        "category": "Electronics",
        "stock_quantity": 2
    })
    assert res_scarce["is_scarce"] is True
    assert res_scarce["max_discount_pct"] == 0.0
    assert res_scarce["reservation_price"] == 45000.0


@pytest.mark.asyncio
async def test_discovery_bundle_decomposition_and_4hop_compatibility(monkeypatch):
    """Planner-driven decomposition of a setup query (no hardcoded bundle) + 4-hop rule validation."""
    import json
    import retrieval.bundle_planner as bp

    class _Resp:
        def __init__(self, content):
            self.content = content

    class _LLM:
        def __init__(self):
            self.queue = [
                json.dumps({"is_bundle": True, "bundle_name": "Podcast Desk Kit", "slots": [
                    {"slot": "Microphone", "search_query": "usb xlr podcast microphone", "budget_ratio": 0.5},
                    {"slot": "Boom Arm", "search_query": "microphone boom arm", "budget_ratio": 0.25},
                    {"slot": "Headphones", "search_query": "studio monitor headphones", "budget_ratio": 0.25},
                ]}),
                json.dumps({"selections": {"Microphone": "m1", "Boom Arm": "b1", "Headphones": "h1"}, "compatible": True, "issues": []}),
            ]

        async def generate(self, messages, **kwargs):
            return _Resp(self.queue.pop(0))

    class _Switch:
        def get_active_tier(self, user_id=None):
            from core.cost_killswitch import DegradationTier
            return DegradationTier.TIER_0_NORMAL

    stock = {
        "usb xlr podcast microphone": [{"id": "m1", "title": "Studio Mic", "price_inr": 20000.0, "category": "Audio", "in_stock": True}],
        "microphone boom arm": [{"id": "b1", "title": "Boom Arm", "price_inr": 5000.0, "category": "Audio", "in_stock": True}],
        "studio monitor headphones": [{"id": "h1", "title": "Monitor Headphones", "price_inr": 9000.0, "category": "Audio", "in_stock": True}],
    }

    async def retrieve(query, top_k, max_price_inr):
        return [dict(i) for i in stock.get(query, [])]

    monkeypatch.setattr(bp, "_default", bp.BundlePlanner(llm=_LLM(), killswitch=_Switch(), retriever=retrieve))
    bundle = await knowledge_graph.adecompose_bundle_intent("podcasting desk setup under ₹45,000")
    assert bundle is not None
    assert bundle["bundle_name"] == "Podcast Desk Kit"
    assert len(bundle["items"]) >= 3
    assert bundle["bundle_total_inr"] <= 45000.0
    assert bundle["bundle_savings_inr"] == 0.0
    assert bundle["compatibility"]["all_compatible"] is True

    # Test compatibility validation on 140W GaN charger + standard 60W cable
    compat_warning = knowledge_graph.validate_bundle_compatibility([
        {"id": "prod_pow_12439", "title": "Anker 140W GaN Fast Wall Charger", "category": "Power"},
        {"id": "cable_generic", "title": "Generic 60W USB-C Cable", "category": "Accessories"}
    ])
    assert compat_warning["all_compatible"] is False
    assert any("Incompatible Cable Wattage" in w for w in compat_warning["warnings"])

    # Test compatibility validation on 140W GaN charger + 240W E-marker cable
    compat_valid = knowledge_graph.validate_bundle_compatibility([
        {"id": "prod_pow_12439", "title": "Anker 140W GaN Fast Wall Charger", "category": "Power"},
        {"id": "cable_usbc_240w_emarker", "title": "Anker 240W USB-C to USB-C E-Marker Cable", "category": "Power"}
    ])
    assert compat_valid["all_compatible"] is True


def test_treasury_settlement_and_tranche_escrow():
    """Verify TreasurySettlementAgent enforces <= ₹40,000 ceiling, 3-tranche escrow, and GST breakdown."""
    treasury = DYNAMIC_AGENT_REGISTRY.get("treasury_settlement")
    assert treasury is not None

    # Valid tranche request (₹36,000 <= ₹40,000)
    res_ok = treasury.handle_schedule_tranches({
        "total_amount_inr": 36000.0,
        "hsn_code": "8471",
        "gst_rate": 0.18
    })
    assert res_ok["status"] == "approved"
    assert len(res_ok["tranches"]) == 3
    assert res_ok["tranches"][0]["amount_inr"] == 12000.0
    assert res_ok["tranches"][1]["amount_inr"] == 12000.0
    assert res_ok["tranches"][2]["amount_inr"] == 12000.0
    assert res_ok["tax_breakdown"]["itc_eligible"] is True

    # Breach ceiling (> ₹40,000)
    res_breach = treasury.handle_schedule_tranches({
        "total_amount_inr": 45000.0
    })
    assert res_breach["status"] == "rejected"
    assert res_breach["cap_exceeded"] is True


@pytest.mark.asyncio
async def test_risk_guardrail_agent():
    """Verify RiskGuardrailAgent checks reservation floors and episodic trust."""
    risk_agent = DYNAMIC_AGENT_REGISTRY.get("risk_guardrail")
    assert risk_agent is not None

    # Breach floor
    breach = await risk_agent.handle_evaluate_guardrails({
        "offer_price": 2000.0,
        "reservation_floor": 2500.0,
        "user_id": "usr_normal"
    })
    assert breach["guardrail_passed"] is False
    assert breach["violation"] == "BELOW_RESERVATION_FLOOR"

    # Pass floor
    passed = await risk_agent.handle_evaluate_guardrails({
        "offer_price": 3200.0,
        "reservation_floor": 2500.0,
        "user_id": "usr_normal"
    })
    assert passed["guardrail_passed"] is True


@pytest.mark.asyncio
async def test_shadow_router_llm_judge_and_dpo():
    """Verify non-blocking LLM-as-a-Judge evaluation and DPO preference logging."""
    eval_res = await shadow_router.evaluate_with_judge(
        prompt="I want a 15% discount on Wrogn denim jeans",
        primary_output="We can offer a 10% concession bringing it to ₹1,799 with 14-day warranty compliance and immediate dispatch.",
        candidate_output="Take it for 500 bucks bro."
    )
    assert eval_res["status"] == "success"
    assert eval_res["winner"] == "primary"
    assert eval_res["primary_scores"]["overall"] > eval_res["candidate_scores"]["overall"]
    assert eval_res["dpo_preference_logged"] is True


@pytest.mark.asyncio
async def test_sku_without_cost_row_holds_list_price_fail_closed():
    """No product_costs row => floor unavailable, list price held, zero discount (no category COGS guesses)."""
    optimizer = DYNAMIC_AGENT_REGISTRY.get("margin_optimizer")
    res = await optimizer.handle_reserve_floor({
        "product_id": "prod_wea_no_cost_row",
        "price_inr": 3999.0,
        "category": "Wearables",
        "stock_quantity": 35,
        "user_id": "usr_test_gold",
    })
    assert res["floor_available"] is False
    assert res["hold_reason"] == "FLOOR_UNAVAILABLE"
    assert res["reservation_price"] == 3999.0
    assert res["max_discount_pct"] == 0.0
    assert res["unit_cogs_inr"] is None and res["cogs_ratio"] is None
