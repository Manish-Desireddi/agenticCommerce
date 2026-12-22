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
