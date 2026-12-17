"""
Test Suite: OpenRouter Backend Migration & Telemetry Purge
Validates Milestone 1 deliverables per ORIGINAL_REQUEST.md and PROJECT.md:
1. OpenRouter configuration and primary default model (meta-llama/llama-3.1-70b-instruct).
2. Dynamic POST /api/v1/config/openrouter-key atomic .env persistence and runtime state updates.
3. GET /api/v1/config response contract with masked keys and ZERO hardware telemetry fields.
4. Total eradication of hardware probing endpoint (/api/v1/hardware/probe -> 404).
5. Clean GET /api/v1/health response without GPU metrics or hardware targets.
6. Clean agents/tools.py without legacy system_metrics GPU probe.
7. OpenRouter LLMProvider operations, model switching, structured outputs, and offline mock fallbacks.
"""

import os
import sys
import json
import pytest
from live_credentials import requires_live_services
from typing import Dict, Any
from unittest.mock import patch, AsyncMock

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi.testclient import TestClient
from main import app
from core.config import settings, Settings, DynamicConfigUpdate
from core.config import is_free_model_id
from core.llm_provider import llm_provider, LLMProviderConfig, LLMResponse
from agents.tools import unified_tool_registry

client = TestClient(app)


# ==============================================================================
# 1. OpenRouter Configuration & Zero Hardware Attributes
# ==============================================================================

class TestOpenRouterConfiguration:
    """Verifies core/config.py contains OpenRouter parameters and zero legacy hardware telemetry."""

    def test_openrouter_default_settings(self):
        """Verifies OpenRouter base URL and default model configuration."""
        assert hasattr(settings, "openrouter_api_key")
        assert settings.openrouter_base_url == "https://openrouter.ai/api/v1"
        assert settings.openrouter_default_model == "openrouter/free"

    def test_zero_hardware_attributes_in_settings(self):
        """Asserts legacy hardware fields are completely eradicated from Settings."""
        forbidden_fields = ["hardware_target", "cuda_device", "max_vram_gb", "load_in_4bit"]
        for field in forbidden_fields:
            assert not hasattr(settings, field), f"Legacy field '{field}' must not exist in Settings."

    def test_zero_hardware_attributes_in_dynamic_config_update(self):
        """Asserts DynamicConfigUpdate model has no legacy hardware fields."""
        fields = DynamicConfigUpdate.model_fields.keys()
        assert "hardware_target" not in fields
        assert "load_in_4bit" not in fields


# ==============================================================================
# 2. Key Persistence Endpoint (POST /api/v1/config/openrouter-key)
# ==============================================================================

from core.security import create_access_token

@pytest.fixture
def admin_headers():
    token = create_access_token({"sub": "admin_user_01", "role": "merchant_admin", "tier": "enterprise"})
    return {"Authorization": f"Bearer {token}"}


class TestOpenRouterKeyPersistence:
    """Verifies POST /api/v1/config/openrouter-key securely updates .env and runtime state."""

    @pytest.fixture(autouse=True)
    def setup_env_backup(self):
        """Back up and restore .env and environment variable during key persistence tests."""
        env_path = os.path.join(PROJECT_ROOT, ".env")
        original_env_content = None
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                original_env_content = f.read()

        original_api_key = settings.openrouter_api_key
        original_os_env = os.environ.get("OPENROUTER_API_KEY")

        yield

        # Teardown / Restore
        if original_env_content is not None:
            with open(env_path, "w", encoding="utf-8") as f:
                f.write(original_env_content)
        settings.openrouter_api_key = original_api_key
        if original_os_env is not None:
            os.environ["OPENROUTER_API_KEY"] = original_os_env
        elif "OPENROUTER_API_KEY" in os.environ:
            del os.environ["OPENROUTER_API_KEY"]

    def test_post_openrouter_key_persists_and_masks(self, admin_headers):
        """Posting a new key updates per-user record and returns masked key without mutating global settings."""
        test_key = "sk-or-v1-99887766554433221100aabbccddeeff"
        prev_global_key = settings.openrouter_api_key
        response = client.post(
            "/api/v1/config/openrouter-key",
            json={"openrouter_api_key": test_key},
            headers=admin_headers
        )
        assert response.status_code == 200, f"Error: {response.status_code} -> {response.text}"
        data = response.json()
        assert data.get("success") is True
        assert "masked_key" in data
        assert data["masked_key"].startswith("sk-or-v1")
        assert "••••••••" in data["masked_key"]
        assert test_key not in data["masked_key"]  # Full key is never leaked in response

        # Verify per-user isolation: global settings must NOT be mutated
        assert settings.openrouter_api_key == prev_global_key

        # The key is persisted per user, encrypted at rest: the plaintext never appears in the column.
        from core.secret_box import decrypt_secret
        from database.models import SessionLocal, UserSettingsRecord
        with SessionLocal() as db:
            assert db.query(UserSettingsRecord).filter(UserSettingsRecord.openrouter_api_key == test_key).first() is None
            sealed = [r.openrouter_api_key for r in db.query(UserSettingsRecord).all()
                      if r.openrouter_api_key and r.openrouter_api_key.startswith("enc:v1:")]
            assert test_key in [decrypt_secret(v) for v in sealed]

    def test_post_empty_openrouter_key_returns_400(self, admin_headers):
        """Posting an empty or whitespace key returns 400 Bad Request."""
        response = client.post(
            "/api/v1/config/openrouter-key",
            json={"openrouter_api_key": "   "},
            headers=admin_headers
        )
        assert response.status_code == 400


# ==============================================================================
# 3. Dynamic Config Endpoints (GET, PATCH, POST /reset)
# ==============================================================================

class TestDynamicConfigEndpoints:
    """Verifies GET /api/v1/config and mutations return zero hardware telemetry."""

    def test_get_config_contains_zero_hardware_telemetry(self):
        """GET /api/v1/config must return OpenRouter fields and strictly zero hardware keys."""
        response = client.get("/api/v1/config")
        assert response.status_code == 200, f"Error: {response.status_code} -> {response.text}"
        data = response.json()

        # Required OpenRouter fields
        assert "environment" in data
        assert "active_model_id" in data
        assert "default_model" in data
        assert "has_openrouter_key" in data
        assert "masked_key" in data
        assert "available_models" in data
        assert isinstance(data["available_models"], list)

        # Zero Hardware Telemetry validation
        forbidden_keys = [
            "hardware_target", "cuda_device", "max_vram_gb", "load_in_4bit",
            "primary_gpu", "available_targets", "vram_total_gb", "gpu_metrics"
        ]
        for key in forbidden_keys:
            assert key not in data, f"Forbidden hardware telemetry key '{key}' found in GET /api/v1/config"

    def test_patch_config_updates_parameters_cleanly(self, admin_headers):
        """PATCH /api/v1/config updates limits and parameters without hardware fields."""
        payload = {
            "transaction_single_limit_inr": 45000.0,
            "temperature": 0.5,
            "max_tokens": 1024,
            "debug": True
        }
        response = client.patch("/api/v1/config", json=payload, headers=admin_headers)
        assert response.status_code == 200, f"Error: {response.status_code} -> {response.text}"
        data = response.json()
        assert data.get("status") == "success"
        active = data.get("active_config", {})
        assert active.get("transaction_single_limit_inr") == 45000.0
        assert active.get("temperature") == 0.5
        assert "hardware_target" not in active
        assert "load_in_4bit" not in active

    def test_reset_config_restores_defaults_cleanly(self, admin_headers):
        """POST /api/v1/config/reset restores system defaults without hardware fields."""
        response = client.post("/api/v1/config/reset", headers=admin_headers)
        assert response.status_code == 200, f"Error: {response.status_code} -> {response.text}"
        data = response.json()
        assert data.get("status") == "success"
        active = data.get("active_config", {})
        assert active.get("transaction_single_limit_inr") == 250000.0
        assert "hardware_target" not in active


# ==============================================================================
# 4. Hardware Telemetry & Probe Eradication
# ==============================================================================

class TestHardwareTelemetryEradication:
    """Verifies /api/v1/hardware route is unmounted and health endpoint is clean."""

    def test_hardware_probe_returns_404(self):
        """GET /api/v1/hardware/probe must return 404 Not Found."""
        response = client.get("/api/v1/hardware/probe")
        assert response.status_code == 404

    @requires_live_services
    def test_health_check_has_zero_gpu_metrics(self):
        """GET /api/v1/health returns healthy status and zero GPU/hardware dictionaries."""
        response = client.get("/api/v1/health")
        assert response.status_code == 200, f"Error: {response.status_code} -> {response.text}"
        data = response.json()
        assert data.get("status") == "healthy"
        assert "hardware" not in data
        assert "gpu_metrics" not in data
        assert "cuda_device" not in data
        assert "load_in_4bit" not in data
        assert "inference_params" in data
        assert "default_model" in data["inference_params"]

    def test_system_metrics_tool_removed_from_registry(self):
        """unified_tool_registry does not contain system_metrics GPU probe tool."""
        tools = [t["name"] for t in unified_tool_registry.get_all_schemas()]
        assert "system_metrics" not in tools


# ==============================================================================
# 5. OpenRouter LLM Provider Operations & Fallback
# ==============================================================================

class TestOpenRouterLLMProvider:
    """Verifies core/llm_provider.py registers OpenRouter models and executes cleanly."""

    def test_model_registry_contains_openrouter_defaults(self):
        """Registry contains primary OpenRouter models with cloud categorization."""
        available = llm_provider.list_available_models()
        provider_ids = [m.provider_id for m in available]
        assert "openrouter/free" in provider_ids
        # Free tier only: no registered model may be billable.
        assert all(is_free_model_id(pid) for pid in provider_ids)

        active = llm_provider.get_active_model()
        assert active.category == "cloud"

    def test_model_switching(self):
        """Switching active model updates provider and settings state."""
        new_model = "openrouter/meta-llama/llama-3.3-70b-instruct:free"
        switched = llm_provider.set_active_model(new_model)
        assert switched.provider_id == new_model
        assert llm_provider.active_model_id == new_model
        assert settings.active_model_id in (new_model, new_model.replace("openrouter/", ""))

        # Switching to unknown model raises ValueError
        with pytest.raises(ValueError):
            llm_provider.set_active_model("nonexistent-model/xyz")

        # Paid models are refused even when the id is well formed
        with pytest.raises(ValueError):
            llm_provider.set_active_model("openrouter/meta-llama/llama-3.1-70b-instruct")

        # Reset back to the router
        llm_provider.set_active_model("openrouter/free")

    @pytest.mark.asyncio
    async def test_openrouter_direct_missing_key_fails_closed(self, monkeypatch):
        """Calling OpenRouter without an API key fails-closed instead of generating fake mock output."""
        monkeypatch.setattr(settings, "openrouter_api_key", None)
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        messages = [{"role": "user", "content": "Hello"}]
        with pytest.raises(ValueError, match="No OpenRouter API key provided"):
            await llm_provider._call_openrouter_direct(
                model_id="openrouter/meta-llama/llama-3.3-70b-instruct:free",
                messages=messages,
                response_format=None,
                temperature=0.0,
                max_tokens=100,
                api_key=None,
            )

    @pytest.mark.asyncio
    async def test_openrouter_direct_response_parsing(self, monkeypatch):
        """Direct OpenRouter REST endpoint parses standard response schema into LLMResponse."""
        fake_response_data = {
            "choices": [{
                "message": {"content": "{\"status\": \"ok\"}"},
                "finish_reason": "stop"
            }],
            "usage": {
                "prompt_tokens": 12,
                "completion_tokens": 6,
                "total_tokens": 18
            }
        }
        class FakeResponse:
            status_code = 200
            def json(self):
                return fake_response_data

        class FakeClient:
            async def post(self, url, headers=None, json=None):
                return FakeResponse()

        monkeypatch.setattr(llm_provider, "_get_http_client", AsyncMock(return_value=FakeClient()))
        res = await llm_provider._call_openrouter_direct(
            model_id="openrouter/meta-llama/llama-3.3-70b-instruct:free",
            messages=[{"role": "user", "content": "ping"}],
            response_format={"type": "json_object"},
            temperature=0.0,
            max_tokens=100,
            api_key="sk-or-v1-testkey"
        )
        assert isinstance(res, LLMResponse)
        assert res.content == "{\"status\": \"ok\"}"
        assert res.token_usage["prompt_tokens"] == 12
        assert res.token_usage["completion_tokens"] == 6

    @pytest.mark.asyncio
    async def test_openrouter_direct_api_error_handling(self, monkeypatch):
        """HTTP error from OpenRouter API raises RuntimeError fail-closed."""
        class ErrorResponse:
            status_code = 502
            text = "Bad gateway"

        class ErrorClient:
            async def post(self, url, headers=None, json=None):
                return ErrorResponse()

        monkeypatch.setattr(llm_provider, "_get_http_client", AsyncMock(return_value=ErrorClient()))
        with pytest.raises(RuntimeError, match="OpenRouter API call failed"):
            await llm_provider._call_openrouter_direct(
                model_id="openrouter/meta-llama/llama-3.3-70b-instruct:free",
                messages=[{"role": "user", "content": "ping"}],
                response_format=None,
                temperature=0.0,
                max_tokens=100,
                api_key="sk-or-v1-testkey"
            )

    @pytest.mark.asyncio
    async def test_legacy_generate_agent_response_wrapper(self):
        """Asynchronous generate_agent_response() compatibility wrapper executes cleanly."""
        res = await llm_provider.generate_agent_response(
            system_prompt="You are a customer assistant.",
            user_query="How do I track my order?",
            context="Order status: shipped"
        )
        assert isinstance(res, dict)
        assert "response" in res
        assert "latency_ms" in res
        assert "model_profile" in res
        assert res.get("quantization") == "openrouter-cloud"
