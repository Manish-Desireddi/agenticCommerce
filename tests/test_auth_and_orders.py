import pytest
from httpx import AsyncClient, ASGITransport
from main import app
from database.models import init_db

@pytest.fixture(autouse=True)
def setup_test_db():
    init_db()

@pytest.mark.asyncio
async def test_auth_guest_shopper():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.post("/api/v1/auth/guest", json={"guest_id": "usr_guest_shopper_01"})
        assert res.status_code == 200
        data = res.json()
        assert "access_token" in data
        assert data["role"] == "shopper"
        token = data["access_token"]

        # Validate /me
        me_res = await ac.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_res.status_code == 200
        me_data = me_res.json()
        assert me_data["role"] == "shopper"

        # Validate /orders list
        orders_res = await ac.get("/api/v1/orders", headers={"Authorization": f"Bearer {token}"})
        assert orders_res.status_code == 200
        orders_data = orders_res.json()
        assert isinstance(orders_data, list)

@pytest.mark.asyncio
async def test_auth_unified_shopper_audit_access():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.post("/api/v1/auth/guest", json={"guest_id": "usr_guest_shopper_02"})
        assert res.status_code == 200
        data = res.json()
        assert data["role"] == "shopper"
        token = data["access_token"]

        # Validate unified audit trail access for authenticated shopper
        audit_res = await ac.get("/api/v1/commerce/audit-trail", headers={"Authorization": f"Bearer {token}"})
        assert audit_res.status_code == 200

@pytest.mark.asyncio
async def test_public_catalog_unauthenticated():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # Public catalog browsing must return 200 without API key or Bearer token
        res = await ac.get("/api/v1/commerce/catalog")
        assert res.status_code == 200
        data = res.json()
        assert "items" in data

@pytest.mark.asyncio
async def test_guest_auth_available_in_production(monkeypatch):
    from core.config import settings
    monkeypatch.setattr(settings, "environment", "production")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        res = await ac.post("/api/v1/auth/guest")
        assert res.status_code == 200
        data = res.json()
        assert "access_token" in data
        assert data["role"] == "shopper"
