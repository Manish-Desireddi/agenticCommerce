"""Inventory holds must never be granted against stock the system cannot confirm exists."""
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.inventory_lock import InventoryLockManager  # noqa: E402

UNKNOWN_SKU = "prod_not_in_any_catalog_000"


@pytest.mark.asyncio
async def test_unknown_sku_is_rejected_instead_of_assumed_in_stock():
    with pytest.raises(HTTPException) as exc:
        await InventoryLockManager()._get_stock_quantity_async(UNKNOWN_SKU)
    assert exc.value.status_code == 404


def test_unknown_sku_is_rejected_on_the_sync_path():
    with pytest.raises(HTTPException) as exc:
        InventoryLockManager()._get_stock_quantity(UNKNOWN_SKU)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_unreachable_stock_store_fails_closed_with_503(monkeypatch):
    import database.models as models

    def broken_session():
        raise ConnectionError("database unreachable")

    monkeypatch.setattr(models, "AsyncSessionLocal", broken_session)
    with pytest.raises(HTTPException) as exc:
        await InventoryLockManager()._get_stock_quantity_async(UNKNOWN_SKU)
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_hold_acquisition_does_not_reach_redis_for_an_unknown_sku(monkeypatch):
    import services.inventory_lock as inv

    async def redis_must_not_be_called():
        raise AssertionError("a hold was attempted against unconfirmed stock")

    monkeypatch.setattr(inv, "get_async_redis_client", redis_must_not_be_called)
    with pytest.raises(HTTPException) as exc:
        await InventoryLockManager().acquire_lock_async(UNKNOWN_SKU, 1, holder_id="shopper_a")
    assert exc.value.status_code == 404


STOCK_SKU = "prod_stock_endpoint_test"


@pytest.fixture
def stocked_product():
    from database.models import SessionLocal, ProductRecord
    from sqlalchemy import text

    def _make(stock):
        with SessionLocal() as db:
            db.execute(text("DELETE FROM products WHERE id = :p"), {"p": STOCK_SKU})
            db.add(ProductRecord(id=STOCK_SKU, sku=STOCK_SKU, title="Stock endpoint kettle", category="Home",
                                 price_inr=999.0, stock_quantity=stock, in_stock=stock > 0))
            db.commit()

    yield _make
    with SessionLocal() as db:
        db.execute(text("DELETE FROM products WHERE id = :p"), {"p": STOCK_SKU})
        db.commit()


def _holds(monkeypatch, entries):
    import json
    import services.inventory_lock as inv

    class _Redis:
        async def hgetall(self, key):
            return {h: json.dumps(e) for h, e in entries.items()} if key == f"inv_holds:{STOCK_SKU}" else {}

    async def client():
        return _Redis()

    monkeypatch.setattr(inv, "get_async_redis_client", client)


def test_stock_endpoint_reports_database_stock_minus_live_holds(stocked_product, monkeypatch):
    import time
    from fastapi.testclient import TestClient
    from main import app
    stocked_product(5)
    now = time.time()
    _holds(monkeypatch, {"shopper_a": {"qty": 2, "expires_at": now + 60}, "shopper_b": {"qty": 9, "expires_at": now - 1}})
    body = TestClient(app).get(f"/api/v1/commerce/product/{STOCK_SKU}/stock").json()
    # The field the product page reads; it used to be missing, so every product showed "In Stock & Verified".
    assert body["available_stock"] == 3 and body["total_stock"] == 5 and body["active_locks"] == 1
    assert body["in_stock"] is True and body["low_stock_warning"] is True


def test_stock_endpoint_shows_a_sold_out_product_as_sold_out(stocked_product, monkeypatch):
    from fastapi.testclient import TestClient
    from main import app
    stocked_product(0)
    _holds(monkeypatch, {})
    body = TestClient(app).get(f"/api/v1/commerce/product/{STOCK_SKU}/stock").json()
    assert body["available_stock"] == 0 and body["in_stock"] is False


def test_stock_endpoint_404s_for_an_unknown_product():
    from fastapi.testclient import TestClient
    from main import app
    assert TestClient(app).get(f"/api/v1/commerce/product/{UNKNOWN_SKU}/stock").status_code == 404
