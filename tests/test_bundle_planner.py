"""Dynamic multi-slot bundles: LLM slot planning -> pgvector retrieval -> LLM selection -> graph compatibility.

No hardcoded bundle dictionaries: slots come from the planner, candidates from vector retrieval, the total
is bounded by the buyer's budget in code, and no discount is invented.
"""
import asyncio
import inspect
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.model_rotation import AgentUnavailable  # noqa: E402
from retrieval.bundle_planner import BundlePlanner, looks_like_multi_item_goal  # noqa: E402


class _Resp:
    def __init__(self, content):
        self.content = content
        self.model_profile = "scripted"


class ScriptedLLM:
    def __init__(self, scripted):
        self.scripted = list(scripted)
        self.calls = []

    async def generate(self, messages, **kwargs):
        self.calls.append({"messages": messages, "kwargs": kwargs})
        item = self.scripted.pop(0)
        if isinstance(item, BaseException):
            raise item
        if callable(item):
            return await item()
        return _Resp(item)


class _Switch:
    def __init__(self, active=False):
        self.active = active

    def get_active_tier(self, user_id=None):
        from core.cost_killswitch import DegradationTier
        return DegradationTier.TIER_2_KILLSWITCH if self.active else DegradationTier.TIER_0_NORMAL


class FakeGraph:
    def __init__(self, verdicts=None):
        self.verdicts = list(verdicts or [])
        self.seen = []

    def validate_bundle_compatibility(self, items):
        self.seen.append([i["id"] for i in items])
        if self.verdicts:
            return self.verdicts.pop(0)
        return {"all_compatible": True, "warnings": [], "compatibility_summary": "Verified compatible"}


CATALOG = {
    "espresso machine": [
        {"id": "p_mach_1", "title": "Brew Pro Espresso Machine", "price_inr": 14000.0, "category": "Appliances", "in_stock": True},
        {"id": "p_mach_2", "title": "Crema Lite Espresso Machine", "price_inr": 9000.0, "category": "Appliances", "in_stock": True},
    ],
    "burr grinder": [
        {"id": "p_grind_1", "title": "Burr Grinder 40mm", "price_inr": 6000.0, "category": "Appliances", "in_stock": True},
    ],
    "milk frothing pitcher": [
        {"id": "p_pitch_1", "title": "Steel Frothing Pitcher", "price_inr": 900.0, "category": "Kitchen", "in_stock": True},
    ],
}


def _retriever(catalog=None, log=None):
    data = catalog or CATALOG

    async def retrieve(query, top_k, max_price_inr):
        if log is not None:
            log.append({"query": query, "top_k": top_k, "max_price_inr": max_price_inr})
        return [dict(i) for i in data.get(query, [])]

    return retrieve


def _plan(slots=None, is_bundle=True, name="Home Espresso Corner"):
    slots = slots if slots is not None else [
        {"slot": "Machine", "search_query": "espresso machine", "budget_ratio": 0.55},
        {"slot": "Grinder", "search_query": "burr grinder", "budget_ratio": 0.30},
        {"slot": "Pitcher", "search_query": "milk frothing pitcher", "budget_ratio": 0.15},
    ]
    return json.dumps({"is_bundle": is_bundle, "bundle_name": name, "slots": slots})


def _select(**mapping):
    sel = mapping or {"Machine": "p_mach_1", "Grinder": "p_grind_1", "Pitcher": "p_pitch_1"}
    return json.dumps({"selections": sel, "compatible": True, "issues": []})


def _planner(llm, graph=None, retriever=None, killswitch=None, **kw):
    return BundlePlanner(llm=llm, killswitch=killswitch or _Switch(False), retriever=retriever or _retriever(), **kw), graph or FakeGraph()


async def _build(planner_graph, query="a home espresso corner under ₹30,000", budget=30000.0):
    planner, graph = planner_graph
    return await planner.build(query=query, budget=budget, graph=graph, user_id="u1", custom_api_key="sk-or-v1-test")


async def test_arbitrary_goal_is_decomposed_by_the_llm_and_retrieved_per_slot():
    log = []
    llm = ScriptedLLM([_plan(), _select()])
    bundle = await _build(_planner(llm, retriever=_retriever(log=log)))
    assert bundle["bundle_name"] == "Home Espresso Corner"
    assert [s["slot_name"] for s in bundle["slots"]] == ["Machine", "Grinder", "Pitcher"]
    assert [i["id"] for i in bundle["items"]] == ["p_mach_1", "p_grind_1", "p_pitch_1"]
    # retrieval used the planner's own search text and slot budgets (ratio x budget)
    assert [c["query"] for c in log] == ["espresso machine", "burr grinder", "milk frothing pitcher"]
    assert [c["max_price_inr"] for c in log] == [16500.0, 9000.0, 4500.0]
    assert bundle["bundle_total_inr"] <= 30000.0


async def test_planner_and_selector_calls_are_greedy_non_degradable_and_see_the_goal_and_budget():
    llm = ScriptedLLM([_plan(), _select()])
    await _build(_planner(llm))
    first = llm.calls[0]
    assert first["kwargs"]["allow_degrade"] is False and first["kwargs"]["min_tier"] == "standard"
    assert first["kwargs"]["temperature"] == 0.0
    assert first["kwargs"]["custom_api_key"] == "sk-or-v1-test"
    assert first["kwargs"]["single_model"] is True
    sent = first["messages"][-1]["content"]
    assert "espresso corner" in sent and "30000" in sent.replace(",", "")
    # the selector sees the retrieved candidates, not a hardcoded list
    assert "p_mach_1" in llm.calls[1]["messages"][-1]["content"]


async def test_budget_ratios_are_normalised_to_the_budget():
    slots = [
        {"slot": "Machine", "search_query": "espresso machine", "budget_ratio": 0.6},
        {"slot": "Grinder", "search_query": "burr grinder", "budget_ratio": 0.6},
    ]
    log = []
    llm = ScriptedLLM([_plan(slots=slots), _select(Machine="p_mach_2", Grinder="p_grind_1")])
    await _build(_planner(llm, retriever=_retriever(log=log)))
    assert sum(c["max_price_inr"] for c in log) == pytest.approx(30000.0, abs=0.05)


async def test_non_bundle_query_returns_none_without_retrieval():
    log = []
    llm = ScriptedLLM([_plan(is_bundle=False, slots=[])])
    result = await _build(_planner(llm, retriever=_retriever(log=log)), query="espresso machine")
    assert result is None and log == []


async def test_slot_with_no_in_budget_candidates_refuses_the_whole_bundle():
    catalog = {**CATALOG, "burr grinder": []}
    llm = ScriptedLLM([_plan()])
    assert await _build(_planner(llm, retriever=_retriever(catalog))) is None


async def test_candidates_over_slot_budget_or_out_of_stock_are_filtered_in_code():
    catalog = {
        "espresso machine": [
            {"id": "p_big", "title": "Luxury Machine", "price_inr": 90000.0, "category": "Appliances", "in_stock": True},
            {"id": "p_oos", "title": "Sold Out Machine", "price_inr": 9000.0, "category": "Appliances", "in_stock": False},
            {"id": "p_mach_2", "title": "Crema Lite Espresso Machine", "price_inr": 9000.0, "category": "Appliances", "in_stock": True},
        ],
        "burr grinder": CATALOG["burr grinder"],
        "milk frothing pitcher": CATALOG["milk frothing pitcher"],
    }
    llm = ScriptedLLM([_plan(), _select(Machine="p_mach_2", Grinder="p_grind_1", Pitcher="p_pitch_1")])
    await _build(_planner(llm, retriever=_retriever(catalog)))
    offered = llm.calls[1]["messages"][-1]["content"]
    assert "p_big" not in offered and "p_oos" not in offered and "p_mach_2" in offered


async def test_selection_of_an_id_not_among_the_candidates_is_rejected():
    llm = ScriptedLLM([_plan(), _select(Machine="p_invented", Grinder="p_grind_1", Pitcher="p_pitch_1")])
    assert await _build(_planner(llm)) is None


async def test_graph_incompatibility_triggers_one_repair_with_warnings_then_succeeds():
    bad = {"all_compatible": False, "warnings": ["Incompatible Cable Wattage"], "compatibility_summary": "Issues"}
    graph = FakeGraph(verdicts=[bad])
    llm = ScriptedLLM([_plan(), _select(), _select(Machine="p_mach_2", Grinder="p_grind_1", Pitcher="p_pitch_1")])
    bundle = await _build(_planner(llm, graph=graph))
    assert bundle is not None and bundle["all_compatible"] is True
    assert "Incompatible Cable Wattage" in llm.calls[2]["messages"][-1]["content"]
    assert [i["id"] for i in bundle["items"]][0] == "p_mach_2"
    assert len(graph.seen) == 2


async def test_persistent_incompatibility_refuses_to_recommend_the_bundle():
    bad = {"all_compatible": False, "warnings": ["x"], "compatibility_summary": "Issues"}
    graph = FakeGraph(verdicts=[bad, bad])
    llm = ScriptedLLM([_plan(), _select(), _select()])
    assert await _build(_planner(llm, graph=graph)) is None


async def test_llm_reported_incompatibility_also_blocks():
    unsafe = json.dumps({"selections": {"Machine": "p_mach_1", "Grinder": "p_grind_1", "Pitcher": "p_pitch_1"}, "compatible": False, "issues": ["voltage mismatch"]})
    llm = ScriptedLLM([_plan(), unsafe, unsafe])
    assert await _build(_planner(llm)) is None


async def test_no_discount_is_invented_total_equals_sum_of_catalog_prices():
    llm = ScriptedLLM([_plan(), _select()])
    bundle = await _build(_planner(llm))
    mrp = 14000.0 + 6000.0 + 900.0
    assert bundle["bundle_total_mrp"] == mrp
    assert bundle["bundle_total_inr"] == mrp
    assert bundle["bundle_savings_inr"] == 0.0


async def test_total_never_exceeds_budget_and_out_of_budget_selection_is_rejected():
    # budget 21000 => machine slot 11550: p_mach_1 (14000) is not a candidate, so choosing it is invalid
    llm = ScriptedLLM([_plan(), _select()])
    assert await _build(_planner(llm), budget=21000.0) is None
    llm = ScriptedLLM([_plan(), _select(Machine="p_mach_2", Grinder="p_grind_1", Pitcher="p_pitch_1")])
    bundle = await _build(_planner(llm), budget=21000.0)
    assert bundle is not None and bundle["bundle_total_inr"] <= 21000.0


@pytest.mark.parametrize("query,expected", [
    ("podcasting desk setup under ₹45,000", True),
    ("complete home espresso kit", True),
    ("gaming workstation bundle", True),
    ("starter kit for a new photographer", True),
    ("Wrogn slim tapered jeans", False),
    ("noise smartwatch", False),
])
def test_multi_item_goal_detector_is_generic(query, expected):
    assert looks_like_multi_item_goal(query) is expected


def test_hardcoded_bundle_dictionaries_and_sync_twin_are_gone_from_the_knowledge_graph():
    from retrieval import knowledge_graph as kg_module
    src = inspect.getsource(kg_module)
    assert "Autonomous Podcasting Studio Setup" not in src
    assert "Elite Gaming Setup" not in src
    assert "Productivity Home Office Workstation" not in src
    assert not hasattr(kg_module.KnowledgeGraph, "decompose_bundle_intent")
    assert not hasattr(kg_module.KnowledgeGraph, "_decompose_bundle_sync")


async def test_knowledge_graph_async_entrypoint_delegates_to_the_planner(monkeypatch):
    import retrieval.bundle_planner as bp
    from retrieval.knowledge_graph import knowledge_graph

    seen = {}

    class _Planner:
        async def build(self, **kwargs):
            seen.update(kwargs)
            return {"bundle_name": "X", "items": [{"id": "a"}]}

    monkeypatch.setattr(bp, "_default", _Planner())
    out = await knowledge_graph.adecompose_bundle_intent("setup under ₹45,000", 45000.0, user_id="u9", custom_api_key="k")
    assert out["bundle_name"] == "X"
    assert seen["budget"] == 45000.0 and seen["graph"] is knowledge_graph
    assert seen["user_id"] == "u9" and seen["custom_api_key"] == "k"


@pytest.mark.parametrize("scripted,code", [
    ([RuntimeError("provider down")], "LLM_ERROR"),
    (["not json", "still not json"], "UNUSABLE_OUTPUT"),
    ([json.dumps({"is_bundle": True, "bundle_name": "x", "slots": [{"slot": "A", "search_query": "a", "budget_ratio": 1.0}]})] * 2, "UNUSABLE_OUTPUT"),
])
async def test_when_no_model_can_plan_the_planner_says_so_and_retrieves_nothing(scripted, code):
    log = []
    with pytest.raises(AgentUnavailable) as exc:
        await _build(_planner(ScriptedLLM(scripted), retriever=_retriever(log=log)))
    assert exc.value.error_code == code and log == []


async def test_an_unusable_plan_is_repaired_with_the_reason():
    llm = ScriptedLLM(["Sure! Here is a plan.", _plan(), _select()])
    assert (await _build(_planner(llm)))["bundle_name"] == "Home Espresso Corner"
    assert "can't be used" in llm.calls[1]["messages"][-1]["content"]


async def test_killswitch_blocks_planning():
    llm = ScriptedLLM([_plan()])
    with pytest.raises(AgentUnavailable):
        await _build(_planner(llm, killswitch=_Switch(True)))
    assert llm.calls == []
