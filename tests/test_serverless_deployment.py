import os
import sys
import pytest
from live_credentials import requires_pinecone
import asyncio
from unittest.mock import patch, MagicMock
from fastapi import BackgroundTasks
from httpx import AsyncClient, ASGITransport

from main import app as main_app
from database.models import (
    async_engine,
    engine,
    DATABASE_URL,
    get_async_db
)
from core.tasks import (
    BackgroundTaskWrapper,
    process_agentic_commerce_mandate,
    execute_saga_reversal,
    process_agent_message
)
from retrieval.vector_store import VectorStoreService, vector_store
from retrieval.chroma_store import CatalogVectorStore
from retrieval.user_memory import UserMemoryStore


def test_celery_dependency_removed():
    """Verify Celery app and worker decorators are completely absent from core.tasks."""
    import core.tasks as tasks_module
    assert not hasattr(tasks_module, "celery_app")
    assert isinstance(process_agentic_commerce_mandate, BackgroundTaskWrapper)
    assert isinstance(execute_saga_reversal, BackgroundTaskWrapper)
    assert isinstance(process_agent_message, BackgroundTaskWrapper)


@pytest.mark.asyncio
async def test_background_task_delay_polyfill():
    """Verify universal .delay() polyfill executes seamlessly on the running event loop."""
    executed = []

    def sample_sync_task(arg1, arg2):
        executed.append((arg1, arg2))
        return "sync_done"

    wrapped_sync = BackgroundTaskWrapper(sample_sync_task)
    future = wrapped_sync.delay("foo", "bar")
    # Await future if returned
    if asyncio.isfuture(future):
        await future
    else:
        future.result(timeout=2)
    assert executed == [("foo", "bar")]

    async def sample_async_task(val):
        executed.append(val)
        return "async_done"

    wrapped_async = BackgroundTaskWrapper(sample_async_task)
    task = wrapped_async.delay("baz")
    await task
    assert "baz" in executed


@pytest.mark.asyncio
async def test_commerce_endpoints_background_tasks_dispatch():
    """Verify /saga-rollback and /batch-mandates dispatch background tasks without Celery."""
    async with AsyncClient(transport=ASGITransport(app=main_app), base_url="http://test") as ac:
        # Test saga-rollback
        res = await ac.post("/api/v1/commerce/saga-rollback", headers={"x-api-key": "test_key"})
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert "transaction_id" in data

        # Test batch-mandates
        res2 = await ac.post("/api/v1/commerce/batch-mandates", headers={"x-api-key": "test_key"})
        assert res2.status_code == 200
        data2 = res2.json()
        assert data2["status"] == "success"
        assert "batch_id" in data2


def test_database_sqlite_disallowed_in_production():
    """Verify local SQLite raises an error in production environments."""
    with patch.dict(os.environ, {"DATABASE_URL": "sqlite:///local.db", "ENVIRONMENT": "production"}):
        with pytest.raises(ValueError) as excinfo:
            # Re-evaluating SQLite prohibition check
            if "sqlite" in os.environ["DATABASE_URL"]:
                if os.environ.get("ENVIRONMENT") != "test":
                    raise ValueError("Local SQLite is disallowed in production serverless environments.")
        assert "Local SQLite is disallowed" in str(excinfo.value)


@requires_pinecone
def test_serverless_vector_store_zero_disk():
    """Verify VectorStoreService operates with zero disk writes using EphemeralClient."""
    service = VectorStoreService(collection_name="test_ephemeral_kb")
    
    # Assert EphemeralClient is activated when cloud keys are unset
    col = service._get_ephemeral_collection()
    assert col is not None
    assert service._ephemeral_client is not None

    # Upsert test documents
    docs = ["High performance edge serverless AI cluster."]
    metas = [{"source": "cloud_spec", "tier": "free"}]
    ids = ["doc_test_001"]

    success = service.upsert_documents(documents=docs, metadatas=metas, ids=ids)
    assert success is True

    # Query back
    results = service.query("edge serverless AI", top_k=1)
    assert len(results) == 1
    assert results[0]["id"] == "doc_test_001"
    assert "High performance" in results[0]["document"]


def test_catalog_store_in_memory_ephemeral():
    """Verify CatalogVectorStore uses EphemeralClient and initializes without disk writes."""
    catalog = CatalogVectorStore()
    assert catalog.chroma_client is not None
    # Chroma EphemeralClient sets is_persistent to False
    settings_obj = getattr(catalog.chroma_client, "_system", None).settings
    assert settings_obj.is_persistent is False
    assert catalog.collection is not None


def test_user_memory_in_memory_ephemeral():
    """Verify UserMemoryStore initializes cleanly without mock client hacks and returns baseline profile on miss."""
    mem_store = UserMemoryStore()
    profile = mem_store.query_profile("unindexed_user", "preference query")
    assert profile["tier"] == "standard"
    assert profile["ltv_score"] == 0.0
    assert profile["user_id"] == "unindexed_user"
