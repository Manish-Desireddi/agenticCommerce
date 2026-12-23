"""Sets: the shopping agent names the parts, code finds them within the budget and says what is missing."""
import pytest

from agents.tools import _number
from retrieval.bundle_planner import plan_set, read_parts
from retrieval.product_kinds import kinds_in, product_kind, wanted_kind


def _p(pid, title, price, **kw):
    return {"id": pid, "title": title, "price_inr": price, "in_stock": True, "category": "Electronics", **kw}


CATALOG = {
    "gaming monitor": [_p("m1", "ViewSonic 27-inch Gaming Monitor", 19990.0), _p("m2", "Acer Nitro 27-inch Gaming Display", 23490.0, specs={"type": "Monitor"})],
    "gaming keyboard": [_p("k1", "Keychron C1 Mechanical Keyboard", 4499.0)],
    "gaming mouse": [_p("s1", "Kingston Fury Gaming SSD", 3000.0), _p("x1", "SteelSeries Rival 5 Gaming Mouse", 5999.0)],
}


def _shop(catalog=None, log=None):
    data = CATALOG if catalog is None else catalog

    async def search(text, cap):
        if log is not None:
            log.append((text, cap))
        if text not in data:
            return {"items": [], "unknown_words": [text]}
        return {"items": [dict(i) for i in data[text] if cap is None or i["price_inr"] <= cap]}

    return search


async def _plan(parts, budget=60000.0, search=None, warnings=()):
    return await plan_set(read_parts(parts, _number), budget, search=search or _shop(), check=lambda items: {"warnings": list(warnings)})


DESK_SETUP = [
    {"part": "Screen", "search": "gaming monitor", "max_price_inr": 30000},
    {"part": "Keyboard", "search": "gaming keyboard", "max_price_inr": 10000},
    {"part": "Mouse", "search": "gaming mouse", "max_price_inr": 8000},
]


async def test_each_part_is_filled_with_that_kind_of_product_and_the_total_is_the_catalog_sum():
    out = await _plan(DESK_SETUP)
    assert [(p["part"], p["id"]) for p in out["suggested_set"]] == [("Screen", "m1"), ("Keyboard", "k1"), ("Mouse", "x1")]
    assert out["total_inr"] == 19990.0 + 4499.0 + 5999.0 and out["missing_parts"] == []
    assert "s1" not in {i["id"] for i in out["items"]}, "an SSD is not a mouse"
    assert "m2" in {i["id"] for i in out["items"]}, "other options stay available to the agent"


async def test_a_part_the_store_does_not_sell_is_reported_and_the_rest_still_comes_back():
    out = await _plan([{"part": "Desk", "search": "gaming desk", "max_price_inr": 20000}] + DESK_SETUP)
    assert len(out["suggested_set"]) == 3
    assert [(m["part"], m["reason"]) for m in out["missing_parts"]] == [("Desk", "The store doesn't sell this.")]


async def test_a_share_that_was_too_small_is_retried_with_what_the_others_left():
    parts = [{"part": "Screen", "search": "gaming monitor", "max_price_inr": 5000}, {"part": "Keyboard", "search": "gaming keyboard", "max_price_inr": 10000}]
    out = await _plan(parts, budget=30000.0)
    assert {p["id"] for p in out["suggested_set"]} == {"m1", "k1"} and out["total_inr"] <= 30000.0


@pytest.mark.parametrize("budget", [20000.0, 26000.0, 31000.0, 60000.0])
async def test_the_total_never_exceeds_the_budget_even_when_the_shares_do(budget):
    greedy = [{**p, "max_price_inr": 50000} for p in DESK_SETUP]
    assert (await _plan(greedy, budget=budget))["total_inr"] <= budget


async def test_parts_without_a_share_split_what_is_left():
    log = []
    await _plan(["gaming keyboard", {"part": "Screen", "search": "gaming monitor", "max_price_inr": 40000}], search=_shop(log=log))
    assert dict(log[:2]) == {"gaming keyboard": 20000.0, "gaming monitor": 40000.0}


async def test_out_of_stock_items_are_left_out_and_warnings_are_passed_on():
    catalog = {**CATALOG, "gaming keyboard": [_p("k0", "Sold Out Keyboard", 100.0, in_stock=False)]}
    out = await _plan(DESK_SETUP, search=_shop(catalog), warnings=["Incompatible Cable Wattage"])
    assert [m["part"] for m in out["missing_parts"]] == ["Keyboard"] and out["compatibility_warnings"] == ["Incompatible Cable Wattage"]


@pytest.mark.parametrize("parts", [None, [], ["one"], ["a", "b", "c", "d", "e", "f", "g"]])
async def test_the_agent_is_told_how_to_name_parts(parts):
    with pytest.raises(ValueError, match="parts must list 2 to 6"):
        await _plan(parts)


@pytest.mark.parametrize("title,kind", [
    ("Rode NTH-100 Studio Monitor Headphones with Cushions", "headphones"), ("Kingston KC3000 2TB NVMe Desktop/Laptop SSD", "ssd"),
    ("Van Heusen Formal Dress Shirt with French Cuffs", "shirt"), ("Anker 737 Power Bank (PowerCore 24K)", "power bank"),
    ("Wrogn Graphic T-Shirt - Black", "t-shirt"), ("Elgato Stream Deck MK.2", None),
])
def test_a_product_is_the_last_kind_its_name_mentions(title, kind):
    assert product_kind({"title": title}) == kind


def test_kinds_read_from_phrases():
    assert wanted_kind("wireless gaming mouse") == "mouse" and wanted_kind("mouse pad") is None
    assert kinds_in("monitors, mice and tees") == ["monitor", "mouse", "t-shirt"]
