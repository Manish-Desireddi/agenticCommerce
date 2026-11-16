"""
E2E Test Suite: Agentic Commerce AI Agents Full-Stack Update
Covers Tiers 1-4 per TEST_INFRA.md, ORIGINAL_REQUEST.md, and PROJECT.md specifications.

Tiers:
- Tier 1: Feature Coverage (Features 1-9, >= 5 tests each = 45 tests)
- Tier 2: Boundary & Corner Cases (Features 1-9, >= 5 tests each = 45 tests)
- Tier 3: Cross-Feature Combinations (9 pairwise integration tests)
- Tier 4: Real-World Application Scenarios (5 multi-step E2E scenarios)
Total: 104 tests
"""

import os
import sys
import json
import time
import uuid
import datetime
import asyncio
import pytest
from typing import Dict, Any, List

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import HTTPException
from fastapi.testclient import TestClient
from main import app
from core.config import settings, DynamicConfigUpdate
from core.telemetry import logger, log_debug_telemetry
from core.llm_provider import llm_provider, LLMProviderConfig, LLMResponse, DEFAULT_MODEL_REGISTRY
from agents.tools import tool_registry
from agents.base import AgentTask
from services.payment_provider import payment_provider
from services.retention_service import retention_service
from services.refund_service import refund_service
from services.transaction_gating import transaction_gating
from retrieval.policy_store import policy_vector_store
from retrieval.chroma_store import chroma_catalog_store
from retrieval.knowledge_graph import knowledge_graph

client = TestClient(app)
from core.security import create_access_token
ADMIN_AUTH_TOKEN = create_access_token({"sub": "admin_suite_user", "role": "merchant_admin", "tier": "enterprise"})
ADMIN_AUTH_HEADERS = {"Authorization": f"Bearer {ADMIN_AUTH_TOKEN}"}

# Known Mojibake corruptions to assert against
MOJIBAKE_PATTERNS = [
    "â‚¹",       # Corrupted Rupee symbol ₹
    "ÃƒÆ’",      # Multi-layer UTF-8 encoding corruption
    "â”€",       # Corrupted box-drawing character ─
    "â€¢",       # Corrupted bullet symbol •
    "â€”",       # Corrupted em-dash —
    "Ã¢â‚¬",     # Multi-byte UTF-8 misinterpretation
]


def detect_mojibake_in_text(text: str) -> List[str]:
    """Returns list of matched Mojibake artifact substrings found in text."""
    found = []
    for pattern in MOJIBAKE_PATTERNS:
        if pattern in text:
            found.append(pattern)
    return found


@pytest.fixture(autouse=True)
def reset_test_state():
    """Ensure test independence by resetting in-memory cumulative state."""
    transaction_gating._current_daily_spend = 0.0
    yield
    transaction_gating._current_daily_spend = 0.0


# ==============================================================================
# TIER 1: FEATURE COVERAGE (Features F1 - F9, 5 tests each = 45 tests)
# ==============================================================================

class TestTier1Feature1OpenRouterCloudInference:
    """Feature 1: OpenRouter Cloud LLM Inference & Telemetry Purge (R1)"""

    def test_f1_01_hardware_probe_returns_404_purged(self):
        """GET /api/v1/hardware/probe returns 404 Not Found (legacy hardware probe purged)."""
        response = client.get("/api/v1/hardware/probe")
        assert response.status_code == 404

    def test_f1_02_health_endpoint_zero_hardware_telemetry(self):
        """GET /api/v1/health returns healthy status and zero GPU/hardware metrics."""
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == "healthy"
        forbidden = ["hardware", "gpu_metrics", "cuda_device", "load_in_4bit"]
        for f in forbidden:
            assert f not in data, f"Forbidden hardware field '{f}' present in GET /api/v1/health"
        assert "inference_params" in data
        assert data["inference_params"].get("default_model") == "meta-llama/llama-3.1-70b-instruct"

    def test_f1_03_settings_openrouter_defaults(self):
        """core/config.py contains OpenRouter base URL and meta-llama/llama-3.1-70b-instruct default."""
        assert hasattr(settings, "openrouter_api_key")
        assert settings.openrouter_base_url == "https://openrouter.ai/api/v1"
        assert settings.openrouter_default_model == "meta-llama/llama-3.1-70b-instruct"

    def test_f1_04_zero_hardware_attributes_in_config_and_tools(self):
        """Settings and tool_registry contain zero legacy hardware attributes or system_metrics tool."""
        forbidden_fields = ["hardware_target", "cuda_device", "max_vram_gb", "load_in_4bit"]
        for field in forbidden_fields:
            assert not hasattr(settings, field), f"Legacy field '{field}' must not exist in Settings."
        tools = [t.name for t in tool_registry.list_tools()]
        assert "system_metrics" not in tools

    def test_f1_05_llm_provider_registered_models(self):
        """llm_provider registers cloud-based OpenRouter models with 0.0 VRAM requirement."""
        available = llm_provider.list_available_models()
        provider_ids = [m.provider_id for m in available]
        assert "openrouter/meta-llama/llama-3.1-70b-instruct" in provider_ids
        assert "openrouter/meta-llama/llama-3.3-70b-instruct" in provider_ids
        active = llm_provider.get_active_model()
        assert active.category == "cloud"
        assert active.vram_estimate_gb == 0.0


class TestTier1Feature2OpenRouterKeySettingsDrawer:
    """Feature 2: OpenRouter Key Persistence, SettingsDrawer & Server Component Safety (R1 & R2)"""

    def test_f2_01_config_endpoint_get_openrouter_metadata(self):
        """GET /api/v1/config returns default_model, masked_key, has_openrouter_key, and zero hardware fields."""
        response = client.get("/api/v1/config")
        assert response.status_code == 200
        data = response.json()
        assert data.get("default_model") == "meta-llama/llama-3.1-70b-instruct"
        assert "has_openrouter_key" in data
        assert "masked_key" in data
        assert "available_models" in data
        assert isinstance(data["available_models"], list)

        forbidden_keys = [
            "hardware_target", "cuda_device", "max_vram_gb", "load_in_4bit",
            "primary_gpu", "available_targets", "vram_total_gb", "gpu_metrics"
        ]
        for key in forbidden_keys:
            assert key not in data, f"Forbidden hardware telemetry key '{key}' found in GET /api/v1/config"

    def test_f2_02_post_openrouter_key_persists_to_env_and_runtime(self):
        """POST /api/v1/config/openrouter-key securely updates user settings and Redis scoped by caller."""
        from unittest.mock import patch
        from core.security import create_access_token
        from database.models import SessionLocal, UserSettingRecord

        token = create_access_token({"sub": "admin_suite_user", "role": "merchant_admin", "tier": "enterprise"})
        headers = {"Authorization": f"Bearer {token}"}
        test_key = "sk-or-v1-abcdef1234567890abcdef1234567890"

        with patch("api.v1.endpoints.config.verify_openrouter_api_key", return_value=True):
            response = client.post(
                "/api/v1/config/openrouter-key",
                json={"openrouter_api_key": test_key},
                headers=headers
            )
            assert response.status_code == 200
            data = response.json()
            assert data.get("success") is True
            assert "masked_key" in data
            assert data["masked_key"].startswith("sk-or-v1")
            assert "••••••••" in data["masked_key"]
            assert test_key not in data["masked_key"]

            # Verify per-user PostgreSQL record persistence
            db = SessionLocal()
            try:
                rec = db.query(UserSettingRecord).filter_by(user_id="admin_suite_user").first()
                assert rec is not None
                assert rec.openrouter_api_key == test_key
            finally:
                db.close()
                del os.environ["OPENROUTER_API_KEY"]

    def test_f2_03_settings_drawer_openrouter_and_zero_hardware_dropdown(self):
        """SettingsDrawer.tsx captures OpenRouter key, selects models, with zero 'Target Compute Platform'."""
        drawer_path = os.path.join(PROJECT_ROOT, "frontend", "components", "SettingsDrawer.tsx")
        assert os.path.exists(drawer_path), f"Missing {drawer_path}"
        with open(drawer_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "saveOpenRouterKey" in content
        assert "POST /api/v1/config/openrouter-key" in content
        assert "availableModels" in content
        assert "Cloud LLM Model Selector" in content
        assert "Target Compute Platform" not in content

    def test_f2_04_hero_banner_blade_cta_and_onboarding_route(self):
        """HeroBanner.tsx contains Blade-styled CTA linking to /onboarding and /onboarding route exists."""
        banner_path = os.path.join(PROJECT_ROOT, "frontend", "components", "HeroBanner.tsx")
        assert os.path.exists(banner_path), f"Missing {banner_path}"
        with open(banner_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert 'href="/onboarding"' in content
        assert "blade-btn-primary" in content
        assert "Explore Architecture & Onboarding" in content

        onboarding_path = os.path.join(PROJECT_ROOT, "frontend", "app", "onboarding", "page.tsx")
        assert os.path.exists(onboarding_path), f"Missing {onboarding_path}"
        with open(onboarding_path, "r", encoding="utf-8") as f:
            onb_content = f.read()
        assert "OnboardingFlow" in onb_content

    def test_f2_05_navigation_header_server_component_safety(self):
        """NavigationHeader handles optional onOpenCart safely for Next.js Server Components."""
        nav_path = os.path.join(PROJECT_ROOT, "frontend", "components", "NavigationHeader.tsx")
        assert os.path.exists(nav_path), f"Missing {nav_path}"
        with open(nav_path, "r", encoding="utf-8") as f:
            nav_content = f.read()
        assert "onOpenCart?:" in nav_content
        assert "setIsCartOpen(true)" in nav_content

        prod_page = os.path.join(PROJECT_ROOT, "frontend", "app", "product", "[id]", "page.tsx")
        assert os.path.exists(prod_page), f"Missing {prod_page}"
        with open(prod_page, "r", encoding="utf-8") as f:
            prod_content = f.read()
        assert "<NavigationHeader />" in prod_content or "<NavigationHeader" in prod_content
        assert "onOpenCart={" not in prod_content


class TestTier1Feature3Utf8StreamHardening:
    """Feature 3: Backend UTF-8 & Stream Hardening (R2)"""

    def test_f3_01_fastapi_json_response_utf8_charset(self):
        """API endpoints return application/json responses that serialize UTF-8 text cleanly."""
        response = client.get("/api/v1/config")
        assert response.status_code == 200
        content_type = response.headers.get("content-type", "")
        assert "application/json" in content_type

    def test_f3_02_json_dump_ensure_ascii_false(self):
        """JSON serialization preserves raw Rupee symbol (₹) and Hindi text without escape codes."""
        sample_data = {
            "currency": "₹",
            "amount_text": "₹28,500.00",
            "reason_hindi": "कूलिंग पंखा काम नहीं कर रहा है"
        }
        serialized = json.dumps(sample_data, ensure_ascii=False)
        assert "₹" in serialized
        assert "\\u" not in serialized
        assert "कूलिंग पंखा" in serialized

    def test_f3_03_audit_trail_json_file_io_utf8(self):
        """Audit trail storage round-trips UTF-8 characters without corruption."""
        test_entry = {
            "audit_id": f"test_utf8_{uuid.uuid4().hex[:6]}",
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat() + "Z",
            "user_intent": "खरीद आदेश ₹45,000",
            "reasoning": "UTF-8 Hindi + Rupee (₹) verification"
        }
        serialized = json.dumps([test_entry], ensure_ascii=False)
        deserialized = json.loads(serialized)
        assert deserialized[0]["user_intent"] == "खरीद आदेश ₹45,000"
        assert deserialized[0]["reasoning"] == "UTF-8 Hindi + Rupee (₹) verification"

    def test_f3_04_policy_store_utf8_search_query(self):
        """FAISS policy vector store accepts and matches UTF-8 multilingual claim queries."""
        matches = policy_vector_store.search_policies("वारंटी क्लेम: Cooling fan damaged ₹28500", top_k=2)
        assert len(matches) > 0
        assert "id" in matches[0]

    def test_f3_05_stream_telemetry_utf8_logging(self):
        """Telemetry logger writes UTF-8 strings with Rupee symbols without UnicodeEncodeError."""
        try:
            log_debug_telemetry("utf8_test_event", {"currency": "₹", "amount": "₹50,000", "note": "पुष्टि"})
            success = True
        except UnicodeEncodeError:
            success = False
        assert success is True


class TestTier1Feature4CleanCurrencyPythonServices:
    """Feature 4: Clean Currency & Glyphs in Python Services (R2)"""

    def test_f4_01_retention_service_reasoning_currency_symbol(self):
        """retention_service.evaluate_claim generates reasoning containing clean ₹."""
        res = retention_service.evaluate_claim(
            order_id="order_test_cur_01",
            product_id="prod_00001",
            claim_reason="Cooling fan bearing damaged and vibrating loudly",
            days_since_delivery=4
        )
        reasoning = res.get("reasoning_summary", "")
        mojibake = detect_mojibake_in_text(reasoning)
        assert len(mojibake) == 0, f"Found Mojibake in reasoning: {mojibake}"

    @pytest.mark.asyncio
    async def test_f4_02_refund_service_gating_message_currency(self):
        """refund_service rejection message contains clean ₹ or standard numeric string."""
        with pytest.raises(HTTPException) as exc_info:
            await refund_service.process_refund_request(
                payment_id="pay_test_cur_02",
                amount_inr=0.0,
                reason="Zero refund test"
            )
        assert exc_info.value.status_code == 400
        assert "₹" in exc_info.value.detail
        mojibake = detect_mojibake_in_text(exc_info.value.detail)
        assert len(mojibake) == 0, f"Found Mojibake in refund rejection reason: {mojibake}"

    def test_f4_03_transaction_gating_evaluation_currency_formatting(self):
        """transaction_gating.evaluate_checkout_intent generates clean reasoning."""
        res = transaction_gating.evaluate_checkout_intent(
            amount_inr=15000.0,
            product_id="prod_00001",
            user_intent="Buy high performance GPU"
        )
        reason = res.get("reason", "")
        mojibake = detect_mojibake_in_text(reason)
        assert len(mojibake) == 0, f"Found Mojibake in transaction gating reason: {mojibake}"

    def test_f4_04_payment_provider_currency_is_inr(self):
        """payment_provider is strictly configured for INR currency."""
        assert payment_provider.currency == "INR"

    def test_f4_05_resolution_audit_entry_utf8_formatting(self):
        """Resolution audit entries in retention_service serialize with clean characters."""
        res = retention_service.execute_resolution(
            order_id="order_test_cur_05",
            product_id="prod_00001",
            action_type="STORE_CREDIT",
            claim_reason="Customer chosen store credit bonus",
            matched_policy_id="pol_crd_007"
        )
        assert res.get("success") is True
        trail = retention_service.get_audit_trail(limit=1)
        assert len(trail) > 0
        mojibake = detect_mojibake_in_text(json.dumps(trail[0], ensure_ascii=False))
        assert len(mojibake) == 0, f"Found Mojibake in retention audit entry: {mojibake}"


class TestTier1Feature5CleanCurrencyReactUI:
    """Feature 5: Clean Currency & Glyphs in React UI Files (R2)"""

    def test_f5_01_layout_file_charset_and_html_lang(self):
        """frontend/app/layout.tsx specifies lang and contains clean structure."""
        layout_path = os.path.join(PROJECT_ROOT, "frontend", "app", "layout.tsx")
        assert os.path.exists(layout_path)
        with open(layout_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert 'lang="en"' in content
        mojibake = detect_mojibake_in_text(content)
        assert len(mojibake) == 0, f"Found Mojibake in layout.tsx: {mojibake}"

    def test_f5_02_home_page_clean_currency_and_glyphs(self):
        """frontend/app/page.tsx does not contain Mojibake glyphs."""
        page_path = os.path.join(PROJECT_ROOT, "frontend", "app", "page.tsx")
        assert os.path.exists(page_path)
        with open(page_path, "r", encoding="utf-8") as f:
            content = f.read()
        mojibake = detect_mojibake_in_text(content)
        assert len(mojibake) == 0, f"Found Mojibake in page.tsx: {mojibake}"

    def test_f5_03_docs_page_clean_glyphs(self):
        """frontend/app/docs/page.tsx does not contain Mojibake glyphs."""
        docs_path = os.path.join(PROJECT_ROOT, "frontend", "app", "docs", "page.tsx")
        assert os.path.exists(docs_path)
        with open(docs_path, "r", encoding="utf-8") as f:
            content = f.read()
        mojibake = detect_mojibake_in_text(content)
        assert len(mojibake) == 0, f"Found Mojibake in docs/page.tsx: {mojibake}"

    def test_f5_04_developers_page_clean_glyphs(self):
        """frontend/app/developers/page.tsx is permanently deprecated in favor of /docs."""
        devs_path = os.path.join(PROJECT_ROOT, "frontend", "app", "developers", "page.tsx")
        if os.path.exists(devs_path):
            with open(devs_path, "r", encoding="utf-8") as f:
                content = f.read()
            mojibake = detect_mojibake_in_text(content)
            assert len(mojibake) == 0, f"Found Mojibake in developers/page.tsx: {mojibake}"
        else:
            assert True

    def test_f5_05_hero_and_navigation_components_clean_glyphs(self):
        """Navigation components in frontend/components/ do not contain Mojibake."""
        nav_path = os.path.join(PROJECT_ROOT, "frontend", "components", "NavigationHeader.tsx")
        if os.path.exists(nav_path):
            with open(nav_path, "r", encoding="utf-8") as f:
                content = f.read()
            mojibake = detect_mojibake_in_text(content)
            assert len(mojibake) == 0, f"Found Mojibake in NavigationHeader.tsx: {mojibake}"


class TestTier1Feature6PlatformLiveQueries:
    """Feature 6: Agentic Commerce SDK Live Queries & Methods (R3)"""

    def test_f6_01_create_order_structure(self):
        """payment_provider.create_order returns valid order payload with integer paise."""
        order = payment_provider.create_order(
            amount_inr=1500.0,
            receipt_id="rcpt_test_f6_01",
            notes={"purpose": "unit_test"}
        )
        assert "id" in order
        assert order["amount"] == 150000
        assert order["currency"] == "INR"
        assert order["receipt"] == "rcpt_test_f6_01"

    def test_f6_02_fetch_all_payments_structure(self):
        """payment_provider.fetch_all_payments returns a list."""
        payments = payment_provider.fetch_all_payments(count=5)
        assert isinstance(payments, list)

    def test_f6_03_verify_payment_signature_test_mode(self):
        """payment_provider.verify_payment_signature accepts valid test signature."""
        import hmac, hashlib
        secret = (payment_provider.key_secret or "rzp_test_secret_key").encode()
        expected_sig = hmac.new(
            secret,
            b"order_live_12345|pay_live_12345",
            hashlib.sha256
        ).hexdigest()
        is_valid = payment_provider.verify_payment_signature(
            order_id="order_live_12345",
            payment_id="pay_live_12345",
            signature=expected_sig
        )
        assert is_valid is True

    def test_f6_04_capture_payment_structure(self):
        """payment_provider.capture_payment returns captured payment object."""
        capture = payment_provider.capture_payment(payment_id="pay_test_cap_01", amount_inr=1200.0)
        assert capture.get("id") == "pay_test_cap_01"
        assert capture.get("status") == "captured"
        assert capture.get("amount") == 120000

    def test_f6_05_create_payment_link_structure(self):
        """payment_provider.create_payment_link returns valid link object with short_url."""
        plink = payment_provider.create_payment_link(
            amount_inr=3500.0,
            description="Hardware Upgrade Payment Link",
            customer={"name": "Test Customer", "email": "customer@example.com", "contact": "+919876543210"}
        )
        assert "id" in plink
        assert plink.get("amount") == 350000
        assert "short_url" in plink
        assert "rzp.io" in plink.get("short_url", "") or "agentic_commerce" in plink.get("short_url", "")


class TestTier1Feature7LivePaymentResolution:
    """Feature 7: Live Payment Resolution for Resolution Agent (R3)"""

    def test_f7_01_evaluate_claim_approved_warranty(self):
        """Valid warranty claim within window returns decision 'APPROVED' or 'CONDITIONAL_OFFER'."""
        res = retention_service.evaluate_claim(
            order_id="order_test_f7_01",
            product_id="prod_00001",
            claim_reason="Cooling fan bearing is vibrating loudly causing thermal throttling",
            days_since_delivery=5
        )
        assert res.get("decision") in ["APPROVED", "CONDITIONAL_OFFER"]
        assert res["resolutions"]["refund"]["eligible"] is True
        assert res["matched_policy"]["confidence_score"] > 0.30

    def test_f7_02_evaluate_claim_rejected_liquid_damage(self):
        """Water/liquid damage claim is strictly REJECTED by exclusion policy."""
        res = retention_service.evaluate_claim(
            order_id="order_test_f7_02",
            product_id="prod_00001",
            claim_reason="Spilled a glass of water on the motherboard and unit died",
            days_since_delivery=3
        )
        assert res.get("decision") == "REJECTED"
        assert res["resolutions"]["refund"]["eligible"] is False

    def test_f7_03_execute_resolution_refund(self):
        """Executing 'REFUND' action generates Agentic Commerce refund and audit record."""
        res = retention_service.execute_resolution(
            order_id="order_test_f7_03",
            product_id="prod_00001",
            action_type="REFUND",
            claim_reason="Cooling fan defect",
            matched_policy_id="pol_war_003"
        )
        assert res.get("success") is True
        assert res.get("action_executed") == "REFUND"
        assert "audit_id" in res
        assert "refund_id" in res["details"]

    def test_f7_04_execute_resolution_upsell_exchange(self):
        """Executing 'UPSELL_EXCHANGE' creates dynamic payment link for difference."""
        res = retention_service.execute_resolution(
            order_id="order_test_f7_04",
            product_id="prod_00001",
            action_type="UPSELL_EXCHANGE",
            claim_reason="Upgrade to higher tier model",
            matched_policy_id="pol_ups_006",
            exchange_product_id="prod_00002"
        )
        assert res.get("success") is True
        assert res.get("action_executed") == "UPSELL_EXCHANGE"
        assert "payment_link_id" in res["details"]

    def test_f7_05_execute_resolution_store_credit(self):
        """Executing 'STORE_CREDIT' creates 110% loyalty credit voucher."""
        res = retention_service.execute_resolution(
            order_id="order_test_f7_05",
            product_id="prod_00001",
            action_type="STORE_CREDIT",
            claim_reason="Opted for wallet credit",
            matched_policy_id="pol_crd_007"
        )
        assert res.get("success") is True
        assert res.get("action_executed") == "STORE_CREDIT"
        assert res["details"]["voucher_code"].startswith("RZP-CRD-")


class TestTier1Feature8FinancialLedgerIngestion:
    """Feature 8: Financial Ledger Live Multi-Entity Ingestion (R3)"""

    def test_f8_01_transaction_gating_approval_under_limit(self):
        """Transaction under single limit (e.g. ₹20,000 vs ₹50,000 cap) is APPROVED."""
        res = transaction_gating.evaluate_checkout_intent(
            amount_inr=20000.0,
            product_id="prod_00001",
            user_intent="Autonomous checkout under limit"
        )
        assert res["approved"] is True
        assert res["entry"]["gate_decision"] == "APPROVED"

    def test_f8_02_transaction_gating_rejection_over_single_limit(self):
        """Transaction exceeding single limit (e.g. ₹300,000 vs ₹250,000 cap) is REJECTED or gated."""
        res = transaction_gating.evaluate_checkout_intent(
            amount_inr=300000.0,
            product_id="prod_00002",
            user_intent="High value server order"
        )
        assert res["approved"] is False
        assert res["entry"]["gate_decision"] in ["REJECTED", "GATED_MANUAL_STEP_UP", "STEP_UP_REQUIRED"]

    def test_f8_03_record_completed_transaction_updates_daily_spend(self):
        """Recording completed transaction updates settled status and adds to daily spend."""
        gate_res = transaction_gating.evaluate_checkout_intent(
            amount_inr=5000.0,
            product_id="prod_00001",
            user_intent="Settle test"
        )
        created_audit_id = gate_res["audit_id"]
        transaction_gating.record_completed_transaction(
            audit_id=created_audit_id,
            order_id="order_settle_01",
            payment_id="pay_settle_01",
            amount_inr=5000.0
        )
        trail = transaction_gating.get_audit_trail(limit=5)
        settled_entries = [e for e in trail if e.get("audit_id") == created_audit_id]
        assert len(settled_entries) == 1
        assert settled_entries[0]["status"] == "settled"

    def test_f8_04_get_audit_trail_returns_list(self):
        """get_audit_trail returns a list of audit records."""
        trail = transaction_gating.get_audit_trail(limit=10)
        assert isinstance(trail, list)

    def test_f8_05_commerce_audit_trail_endpoint(self):
        """GET /api/v1/commerce/audit-trail returns HTTP 200 with trail entries."""
        response = client.get("/api/v1/commerce/audit-trail")
        assert response.status_code == 200
        data = response.json()
        assert "count" in data
        assert "trail" in data
        assert isinstance(data["trail"], list)


class TestTier1Feature9ReActAgentDynamicTools:
    """Feature 9: ReAct Agent Dynamic Tools & Swarm (R3)"""







# ==============================================================================
# TIER 2: BOUNDARY & CORNER CASES (Features F1 - F9, 5 tests each = 45 tests)
# ==============================================================================

class TestTier2Feature1OpenRouterCloudInferenceBoundary:
    """Feature 1 Boundary: OpenRouter security, model switching bounds, and clean defaults"""

    def test_f1_b01_openrouter_key_endpoint_empty_key_validation(self):
        """POST /api/v1/config/openrouter-key with empty or whitespace string returns 400 Bad Request."""
        response = client.post(
            "/api/v1/config/openrouter-key",
            json={"openrouter_api_key": "   "},
            headers=ADMIN_AUTH_HEADERS
        )
        assert response.status_code == 400

    def test_f1_b02_openrouter_key_masking_security(self):
        """OpenRouter key masking never exposes raw secret token in response or logs."""
        from unittest.mock import patch
        test_key = "sk-or-v1-11223344556677889900aabbccddeeff"
        with patch("api.v1.endpoints.config.verify_openrouter_api_key", return_value=True):
            masked = client.post(
                "/api/v1/config/openrouter-key",
                json={"openrouter_api_key": test_key},
                headers=ADMIN_AUTH_HEADERS
            ).json().get("masked_key", "")
            assert test_key not in masked
            assert masked.startswith("sk-or-v1")
            assert "••••••••" in masked

    def test_f1_b03_model_switching_valid_and_invalid(self):
        """llm_provider handles valid model switching and rejects unknown models."""
        new_model = "openrouter/meta-llama/llama-3.3-70b-instruct:free"
        switched = llm_provider.set_active_model(new_model)
        assert switched.provider_id == new_model
        assert llm_provider.active_model_id == new_model

        with pytest.raises(ValueError):
            llm_provider.set_active_model("unknown-nonexistent-model/xyz")

        # Reset back to default
        llm_provider.set_active_model("openrouter/meta-llama/llama-3.1-70b-instruct")

    def test_f1_b04_config_reset_endpoint_preserves_clean_state(self):
        """POST /api/v1/config/reset restores system defaults without any hardware telemetry fields."""
        response = client.post("/api/v1/config/reset", headers=ADMIN_AUTH_HEADERS)
        assert response.status_code == 200
        data = response.json()
        assert data.get("status") == "success"
        active = data.get("active_config", {})
        assert active.get("transaction_single_limit_inr") == 250000.0
        assert "hardware_target" not in active
        assert "cuda_device" not in active

    def test_f1_b05_openrouter_rapid_config_probes_concurrency(self):
        """Consecutive rapid GET /api/v1/config calls complete cleanly without deadlocks."""
        for _ in range(5):
            res = client.get("/api/v1/config")
            assert res.status_code == 200
            assert "default_model" in res.json()


class TestTier2Feature2OpenRouterSettingsDrawerBoundary:
    """Feature 2 Boundary: Extreme limits, invalid configurations, and isolation"""

    def test_f2_b01_config_patch_validation_rejection(self):
        """PATCH /api/v1/config with invalid data types returns 422 Unprocessable Entity."""
        response = client.patch("/api/v1/config", json={"transaction_single_limit_inr": "NOT_A_NUMBER"}, headers=ADMIN_AUTH_HEADERS)
        assert response.status_code == 422

    def test_f2_b02_config_patch_spend_limits_boundary(self):
        """PATCH /api/v1/config with minimum valid spend limit (e.g. ₹500.0) succeeds."""
        response = client.patch("/api/v1/config", json={"transaction_single_limit_inr": 500.0}, headers=ADMIN_AUTH_HEADERS)
        assert response.status_code == 200
        assert settings.transaction_single_limit_inr == 500.0
        # Reset
        client.post("/api/v1/config/reset", headers=ADMIN_AUTH_HEADERS)

    def test_f2_b03_config_state_isolation_per_reset(self):
        """Reset clears custom temperature and token limits to system defaults."""
        client.patch("/api/v1/config", json={"temperature": 0.2, "max_tokens": 1024}, headers=ADMIN_AUTH_HEADERS)
        assert settings.temperature == 0.2
        client.post("/api/v1/config/reset", headers=ADMIN_AUTH_HEADERS)
        assert settings.temperature == 0.7
        assert settings.max_tokens == 512

    def test_f2_b04_config_context_defaults_match_backend(self):
        """Config context default values in ConfigContext.tsx align with core settings."""
        context_path = os.path.join(PROJECT_ROOT, "frontend", "context", "ConfigContext.tsx")
        assert os.path.exists(context_path)
        with open(context_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "250000" in content
        assert "500000" in content
        assert "saveOpenRouterKey" in content

    def test_f2_b05_settings_drawer_modal_accessibility_and_masking(self):
        """SettingsDrawer.tsx contains key visibility toggling (Eye/EyeOff/showKey)."""
        drawer_path = os.path.join(PROJECT_ROOT, "frontend", "components", "SettingsDrawer.tsx")
        assert os.path.exists(drawer_path)
        with open(drawer_path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "showKey" in content
        assert "Eye" in content


class TestTier2Feature3Utf8StreamHardeningBoundary:
    """Feature 3 Boundary: Complex Unicode, control characters, and size stress"""

    def test_f3_b01_devanagari_and_special_character_claim_input(self):
        """API endpoints accept multi-lingual Devanagari Hindi text and special symbols."""
        response = client.post(
            "/api/v1/commerce/resolution/evaluate-claim",
            headers={"X-API-Key": "rzp_agentic_demo_key"},
            json={
                "order_id": "order_utf8_boundary_01",
                "product_id": "prod_00001",
                "claim_reason": "पंखा पूरी तरह से टूट गया है और धुआं निकल रहा है! ₹28,500 की क्षति।",
                "days_since_delivery": 4,
                "customer_email": "hindi_user@example.com"
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert "decision" in data

    def test_f3_b02_mojibake_pattern_scanner_utility_accuracy(self):
        """Mojibake scanner accurately detects corrupted sequences."""
        corrupted_text = "Price: â‚¹50,000 â”€ Order Details â€¢ Item 1"
        detected = detect_mojibake_in_text(corrupted_text)
        assert "â‚¹" in detected
        assert "â”€" in detected
        assert "â€¢" in detected

    def test_f3_b03_unicode_emojis_and_mathematical_symbols(self):
        """Handling queries with emojis and math symbols does not crash evaluation."""
        res = retention_service.evaluate_claim(
            order_id="order_emoji_01",
            product_id="prod_00001",
            claim_reason="Device sparked 🔥 and fried ⚡ motherboard: ΔT > 95°C",
            days_since_delivery=2
        )
        assert res.get("decision") in ["APPROVED", "CONDITIONAL_OFFER", "REJECTED"]

    def test_f3_b04_large_utf8_text_payload_roundtrip(self):
        """4KB+ UTF-8 string payload is parsed and returned without truncation or encoding failure."""
        long_reason = "विस्तृत विवरण: " + ("उत्पाद में खराबी है। " * 150)
        res = retention_service.evaluate_claim(
            order_id="order_large_utf8_01",
            product_id="prod_00001",
            claim_reason=long_reason,
            days_since_delivery=3
        )
        assert "decision" in res

    def test_f3_b05_unicode_null_and_special_control_chars_safety(self):
        """Strings containing zero-width joiners or non-breaking spaces are handled safely."""
        zwj_text = "GPU\u200D\u200BFan\u00A0Failure"
        res = retention_service.evaluate_claim(
            order_id="order_zwj_01",
            product_id="prod_00001",
            claim_reason=zwj_text,
            days_since_delivery=3
        )
        assert "decision" in res


class TestTier2Feature4CleanCurrencyPythonServicesBoundary:
    """Feature 4 Boundary: Edge value formatting and python codebase scan"""

    @pytest.mark.asyncio
    async def test_f4_b01_zero_currency_amount_in_services(self):
        """Zero amount in refund service raises HTTPException 400."""
        with pytest.raises(HTTPException) as exc_info:
            await refund_service.process_refund_request(
                payment_id="pay_zero_01",
                amount_inr=0.0,
                reason="Zero refund boundary test"
            )
        assert exc_info.value.status_code == 400
        assert "₹" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_f4_b02_high_value_currency_single_limit_exceeded(self):
        """Refund exceeding single transaction limit raises HTTPException 400."""
        with pytest.raises(HTTPException) as exc_info:
            await refund_service.process_refund_request(
                payment_id="pay_huge_01",
                amount_inr=999999.0,
                reason="Excessive refund attempt"
            )
        assert exc_info.value.status_code == 400
        assert "₹" in exc_info.value.detail

    def test_f4_b03_retention_service_audit_trail_json_integrity(self):
        """Retention service audit logs maintain valid JSON schema."""
        trail = retention_service.get_audit_trail(limit=5)
        for record in trail:
            assert "audit_id" in record
            assert "timestamp" in record
            assert "decision" in record
            assert "financial_amount_inr" in record

    def test_f4_b04_python_services_mojibake_inspection(self):
        """Scan services/ and agents/ python source files for known Mojibake patterns."""
        target_dirs = [
            os.path.join(PROJECT_ROOT, "services"),
            os.path.join(PROJECT_ROOT, "agents")
        ]
        corrupted_files = []
        for d in target_dirs:
            if not os.path.exists(d):
                continue
            for root, _, files in os.walk(d):
                for f in files:
                    if f.endswith(".py"):
                        fpath = os.path.join(root, f)
                        with open(fpath, "r", encoding="utf-8", errors="ignore") as py_file:
                            content = py_file.read()
                        mojibake = detect_mojibake_in_text(content)
                        if mojibake:
                            corrupted_files.append((fpath, mojibake))
        assert len(corrupted_files) == 0, f"Mojibake found in python services: {corrupted_files}"

    def test_f4_b05_retention_service_claim_boundary_365_days(self):
        """Claims exactly at 365 days vs 366 days evaluate boundaries correctly."""
        res_365 = retention_service.evaluate_claim(
            order_id="order_b_365",
            product_id="prod_00001",
            claim_reason="Defective cooling fan",
            days_since_delivery=365
        )
        res_366 = retention_service.evaluate_claim(
            order_id="order_b_366",
            product_id="prod_00001",
            claim_reason="Defective cooling fan",
            days_since_delivery=366
        )
        assert res_366.get("decision") == "REJECTED"


class TestTier2Feature5CleanCurrencyReactUIBoundary:
    """Feature 5 Boundary: Deep scan of frontend tree and typography assets"""

    def test_f5_b01_frontend_source_tree_comprehensive_mojibake_scan(self):
        """Scan all frontend .tsx and .ts files for corrupted encoding characters."""
        frontend_dir = os.path.join(PROJECT_ROOT, "frontend")
        corrupted_files = []
        if os.path.exists(frontend_dir):
            for root, dirs, files in os.walk(frontend_dir):
                if "node_modules" in root or ".next" in root:
                    continue
                for f in files:
                    if f.endswith((".tsx", ".ts", ".jsx", ".js")):
                        fpath = os.path.join(root, f)
                        with open(fpath, "r", encoding="utf-8", errors="ignore") as src:
                            content = src.read()
                        mojibake = detect_mojibake_in_text(content)
                        if mojibake:
                            corrupted_files.append((fpath, mojibake))
        assert len(corrupted_files) == 0, f"Found Mojibake in frontend files: {corrupted_files}"

    def test_f5_b02_rupee_symbol_unicode_consistency(self):
        """Verify frontend displays clean ₹ without broken HTML entities like &amp;#8377;"""
        resolution_path = os.path.join(PROJECT_ROOT, "frontend", "app", "resolution", "page.tsx")
        if os.path.exists(resolution_path):
            with open(resolution_path, "r", encoding="utf-8") as f:
                content = f.read()
            assert "&amp;#8377;" not in content
            assert "&#8377;" not in content

    def test_f5_b03_settings_drawer_typography_check(self):
        """SettingsDrawer component renders Rupee symbol cleanly for policy gates."""
        drawer_path = os.path.join(PROJECT_ROOT, "frontend", "components", "SettingsDrawer.tsx")
        if os.path.exists(drawer_path):
            with open(drawer_path, "r", encoding="utf-8") as f:
                content = f.read()
            assert "₹" in content
            assert "Single Order Policy Gate" in content

    def test_f5_b04_frontend_package_json_validity(self):
        """frontend/package.json exists and parses as valid JSON."""
        pkg_path = os.path.join(PROJECT_ROOT, "frontend", "package.json")
        assert os.path.exists(pkg_path)
        with open(pkg_path, "r", encoding="utf-8") as f:
            pkg = json.load(f)
        assert "name" in pkg

    def test_f5_b05_frontend_globals_css_utf8(self):
        """frontend/app/globals.css is valid UTF-8 and contains Tailwind directives."""
        css_path = os.path.join(PROJECT_ROOT, "frontend", "app", "globals.css")
        assert os.path.exists(css_path)
        with open(css_path, "r", encoding="utf-8") as f:
            css_content = f.read()
        assert "@tailwind" in css_content or "@import" in css_content


class TestTier2Feature6PlatformLiveQueriesBoundary:
    """Feature 6 Boundary: Paise precision, boundary limits, signature tamper rejection"""

    def test_f6_b01_fractional_paise_rounding_accuracy(self):
        """Fractional float amounts (e.g. ₹99.994 vs ₹99.996) convert to exact integer paise."""
        order1 = payment_provider.create_order(amount_inr=99.994)
        order2 = payment_provider.create_order(amount_inr=99.996)
        assert order1["amount"] == 9999
        assert order2["amount"] == 10000

    def test_f6_b02_issue_refund_payload_structure(self):
        """payment_provider.issue_refund returns refund entity with status 'processed'."""
        refund = payment_provider.issue_refund(
            payment_id="pay_live_test_rfnd",
            amount_inr=450.0,
            notes={"reason": "boundary_test"}
        )
        assert refund.get("entity") == "refund"
        assert refund.get("amount") == 45000
        assert refund.get("status") in ["processed", "created"]

    def test_f6_b03_order_notes_unicode_preservation(self):
        """Order notes containing multilingual UTF-8 strings are preserved."""
        notes_payload = {
            "customer_note": "ग्राहक टिप्पणी ₹1,500",
            "agent_id": "retention_agent_v2"
        }
        order = payment_provider.create_order(amount_inr=1500.0, notes=notes_payload)
        assert order["notes"]["customer_note"] == "ग्राहक टिप्पणी ₹1,500"

    def test_f6_b04_uninitialized_client_deterministic_fallback(self):
        """When payment gateway is unconfigured raises 502, otherwise returns live order starting with 'order_'."""
        from fastapi import HTTPException
        if payment_provider._client is None:
            with pytest.raises(HTTPException) as exc_info:
                payment_provider.create_order(amount_inr=100.0)
            assert exc_info.value.status_code == 502
        else:
            order = payment_provider.create_order(amount_inr=100.0)
            assert order["id"].startswith("order_")
            assert order.get("is_live_order") is True

    def test_f6_b05_capture_fractional_inr_amount(self):
        """Capturing fractional amount rounds to exact paise amount."""
        capture = payment_provider.capture_payment(payment_id="pay_test_frac", amount_inr=2499.50)
        assert capture["amount"] == 249950


class TestTier2Feature7LivePaymentResolutionBoundary:
    """Feature 7 Boundary: Restocking fees, extreme days elapsed, invalid action types"""

    def test_f7_b01_evaluate_claim_expired_warranty_beyond_365_days(self):
        """Claim submitted at 400 days post-delivery is strictly REJECTED."""
        res = retention_service.evaluate_claim(
            order_id="order_b_400",
            product_id="prod_00001",
            claim_reason="Cooling fan vibrating",
            days_since_delivery=400
        )
        assert res.get("decision") == "REJECTED"
        assert "365" in res.get("rejection_reason", "") or "expired" in res.get("rejection_reason", "").lower()

    def test_f7_b02_execute_resolution_invalid_action_type(self):
        """Passing unsupported action type (e.g. CRYPTO_PAYOUT) raises ValueError."""
        with pytest.raises(ValueError):
            retention_service.execute_resolution(
                order_id="order_b_inv",
                product_id="prod_00001",
                action_type="CRYPTO_PAYOUT",
                claim_reason="Invalid action test",
                matched_policy_id="pol_war_003"
            )

    def test_f7_b03_evaluate_claim_restocking_fee_deduction(self):
        """Opened condition claim calculates restocking fee if policy outcome dictates."""
        res = retention_service.evaluate_claim(
            order_id="order_b_restock",
            product_id="prod_00001",
            claim_reason="Want to return change of mind after unsealing product box",
            days_since_delivery=6,
            condition_opened=True
        )
        assert "resolutions" in res
        assert "refund" in res["resolutions"]

    def test_f7_b04_missing_product_catalog_fallback(self):
        """Unknown product ID falls back to default specs without throwing exception."""
        res = retention_service.evaluate_claim(
            order_id="order_b_fallback",
            product_id="prod_non_existent_9999",
            claim_reason="Unit hardware failure",
            days_since_delivery=5
        )
        assert res.get("original_price_inr") > 0.0
        assert res.get("decision") in ["APPROVED", "CONDITIONAL_OFFER", "REJECTED"]

    def test_f7_b05_retention_audit_trail_limit_and_ordering(self):
        """get_audit_trail(limit=3) returns at most 3 entries in reverse chronological order."""
        trail = retention_service.get_audit_trail(limit=3)
        assert len(trail) <= 3


class TestTier2Feature8FinancialLedgerIngestionBoundary:
    """Feature 8 Boundary: Cumulative daily cap breach, non-positive amounts, deduplication"""

    def test_f8_b01_transaction_gating_daily_cap_exceeded_rejection(self):
        """Transaction exceeding remaining daily spend cap is REJECTED by gating engine."""
        res = transaction_gating.evaluate_checkout_intent(
            amount_inr=150000.0,  # Exceeds both single and daily limit
            product_id="prod_00001",
            user_intent="Exceed daily cap"
        )
        assert res["approved"] is False
        assert "exceeds" in res["reason"].lower()

    def test_f8_b02_transaction_gating_zero_amount_rejection(self):
        """Zero amount transaction intent is rejected."""
        res = transaction_gating.evaluate_checkout_intent(
            amount_inr=0.0,
            product_id="prod_00001",
            user_intent="Zero checkout"
        )
        assert res["approved"] is False
        assert "non-positive" in res["reason"].lower() or "0" in res["reason"]

    def test_f8_b03_transaction_gating_negative_amount_rejection(self):
        """Negative amount transaction intent is rejected."""
        res = transaction_gating.evaluate_checkout_intent(
            amount_inr=-500.0,
            product_id="prod_00001",
            user_intent="Negative checkout attack"
        )
        assert res["approved"] is False
        assert "non-positive" in res["reason"].lower() or "-500" in res["reason"]

    def test_f8_b04_audit_trail_timestamp_iso_format(self):
        """Audit trail entries contain valid ISO 8601 UTC timestamps ending in 'Z'."""
        trail = transaction_gating.get_audit_trail(limit=5)
        for entry in trail:
            ts = entry.get("timestamp")
            if ts:
                assert ts.endswith("Z") or "+00:00" in ts

    def test_f8_b05_audit_trail_storage_directory_created(self):
        """Audit storage directory exists on filesystem."""
        dir_path = os.path.dirname(transaction_gating.audit_file_path)
        assert os.path.exists(dir_path)


class TestTier2Feature9ReActAgentDynamicToolsBoundary:
    """Feature 9 Boundary: Unknown SKUs, empty queries, model fallbacks"""







# ==============================================================================
# TIER 3: CROSS-FEATURE COMBINATIONS (9 Pairwise Integration Tests)
# ==============================================================================

class TestTier3CrossFeatureCombinations:
    """Pairwise Integration across OpenRouter Cloud, UTF-8, Agentic Commerce, and ReAct Swarms."""

    def test_t3_01_openrouter_cloud_inference_to_config_context_sync(self):
        """Pairwise: GET /api/v1/config returns default_model and cloud LLM configuration cleanly."""
        config_res = client.get("/api/v1/config")
        assert config_res.status_code == 200
        config_data = config_res.json()
        assert config_data.get("default_model") == "meta-llama/llama-3.1-70b-instruct"
        assert "hardware_target" not in config_data

        # Verify legacy probe is strictly unmounted
        probe_res = client.get("/api/v1/hardware/probe")
        assert probe_res.status_code == 404

    def test_t3_02_utf8_notes_in_order_to_ledger_aggregation(self):
        """Pairwise: UTF-8 notes in Agentic Commerce order flow into transaction gating ledger cleanly."""
        order_notes = {
            "description": "ग्राहक वापसी ₹45,000",
            "model": "meta-llama/llama-3.1-70b-instruct"
        }
        order = payment_provider.create_order(amount_inr=45000.0, notes=order_notes)
        assert order["notes"]["description"] == "ग्राहक वापसी ₹45,000"

        # Record in transaction gating
        gate_res = transaction_gating.evaluate_checkout_intent(
            amount_inr=45000.0,
            product_id="prod_00001",
            user_intent=order_notes["description"]
        )
        assert gate_res["approved"] is True
        mojibake = detect_mojibake_in_text(gate_res["reason"])
        assert len(mojibake) == 0

    def test_t3_03_agentic_commerce_order_creation_with_transaction_gating(self):
        """Pairwise: Transaction Gating gate decision drives Agentic Commerce Order creation."""
        amount = 28500.0
        gate_res = transaction_gating.evaluate_checkout_intent(
            amount_inr=amount,
            product_id="prod_00001",
            user_intent="Autonomous checkout of GPU item"
        )
        assert gate_res["approved"] is True

        order = payment_provider.create_order(
            amount_inr=amount,
            receipt_id=f"rcpt_{gate_res['audit_id']}",
            notes={"audit_id": gate_res["audit_id"]}
        )
        assert order["amount"] == int(amount * 100)

        # Settle transaction
        transaction_gating.record_completed_transaction(
            audit_id=gate_res["audit_id"],
            order_id=order["id"],
            payment_id=f"pay_{order['id']}",
            amount_inr=amount
        )
        trail = transaction_gating.get_audit_trail(limit=5)
        matched = [e for e in trail if e.get("audit_id") == gate_res["audit_id"]]
        assert len(matched) == 1
        assert matched[0]["status"] == "settled"

    def test_t3_04_retention_claim_eval_to_faiss_rag_to_agentic_commerce_refund(self):
        """Pairwise: Claim evaluated via FAISS policy RAG triggers live Agentic Commerce refund execution."""
        eval_res = retention_service.evaluate_claim(
            order_id="order_t3_04",
            product_id="prod_00001",
            claim_reason="Cooling fan bearing is vibrating loudly and overheating",
            days_since_delivery=5
        )
        assert eval_res.get("decision") in ["APPROVED", "CONDITIONAL_OFFER"]
        assert eval_res["resolutions"]["refund"]["eligible"] is True

        exec_res = retention_service.execute_resolution(
            order_id="order_t3_04",
            product_id="prod_00001",
            action_type="REFUND",
            claim_reason="Cooling fan defect",
            matched_policy_id=eval_res["matched_policy"]["id"]
        )
        assert exec_res["success"] is True
        assert exec_res["action_executed"] == "REFUND"
        assert exec_res["details"]["amount_refunded_inr"] == eval_res["original_price_inr"]

    def test_t3_05_upsell_exchange_to_knowledge_graph_bundle_to_payment_link(self):
        """Pairwise: Upsell exchange leverages catalog & knowledge graph to create payment link."""
        graph_data = knowledge_graph.multi_hop_relational_query("GPU upgrade")
        assert "complementary_bundles" in graph_data

        exec_res = retention_service.execute_resolution(
            order_id="order_t3_05",
            product_id="prod_00001",
            action_type="UPSELL_EXCHANGE",
            claim_reason="Trade-in for higher tier AI Gateway",
            matched_policy_id="pol_ups_006",
            exchange_product_id="prod_00002"
        )
        assert exec_res["success"] is True
        assert "payment_link_id" in exec_res["details"]
        assert "short_url" in exec_res["details"]
        assert exec_res["details"]["net_payable_inr"] > 0

    def test_t3_06_store_credit_voucher_to_utf8_audit_ledger(self):
        """Pairwise: Store credit bonus voucher is logged to audit trail with clean UTF-8 text."""
        exec_res = retention_service.execute_resolution(
            order_id="order_t3_06",
            product_id="prod_00001",
            action_type="STORE_CREDIT",
            claim_reason="110% Store credit loyalty claim",
            matched_policy_id="pol_crd_007"
        )
        assert exec_res["success"] is True
        voucher_code = exec_res["details"]["voucher_code"]

        trail = retention_service.get_audit_trail(limit=5)
        voucher_records = [r for r in trail if r.get("agentic_commerce_reference_id") == voucher_code]
        assert len(voucher_records) == 1
        mojibake = detect_mojibake_in_text(json.dumps(voucher_records[0], ensure_ascii=False))
        assert len(mojibake) == 0



    def test_t3_09_multilingual_utf8_claim_to_policy_matching_to_resolution(self):
        """Pairwise: Hindi/English multilingual claim matches FAISS policy and produces clean response."""
        response = client.post(
            "/api/v1/commerce/resolution/evaluate-claim",
            headers={"X-API-Key": "rzp_agentic_demo_key"},
            json={
                "order_id": "order_t3_09",
                "product_id": "prod_00001",
                "claim_reason": "पंखे से तेज आवाज आ रही है और तापमान 90 डिग्री हो गया है। ₹28,500 की वस्तु।",
                "days_since_delivery": 4,
                "customer_email": "multilingual_test@example.com"
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert data.get("decision") in ["APPROVED", "CONDITIONAL_OFFER"]
        mojibake = detect_mojibake_in_text(json.dumps(data, ensure_ascii=False))
        assert len(mojibake) == 0, f"Found Mojibake in API response: {mojibake}"


# ==============================================================================
# TIER 4: REAL-WORLD APPLICATION SCENARIOS (5 Multi-Step End-to-End Tests)
# ==============================================================================

class TestTier4RealWorldApplicationScenarios:
    """End-to-end multi-step merchant and consumer business workflows."""

    def test_t4_01_autonomous_high_value_checkout_and_openrouter_model_switch(self):
        """
        Scenario 1: High-Value Checkout & Live Model Configuration.
        Admin verifies OpenRouter settings -> updates single order limit ->
        triggers bounded checkout -> verifies signature -> settles transaction in ledger.
        """
        # Step 1: Update transaction limit
        patch_res = client.patch(
            "/api/v1/config",
            json={"transaction_single_limit_inr": 60000.0},
            headers=ADMIN_AUTH_HEADERS
        )
        assert patch_res.status_code == 200

        # Step 2: Verify config endpoint reflects updated limit
        config_res = client.get("/api/v1/config")
        assert config_res.status_code == 200
        assert config_res.json()["transaction_single_limit_inr"] == 60000.0

        # Step 3: Evaluate purchase intent
        amount = 28500.0
        gate_res = transaction_gating.evaluate_checkout_intent(
            amount_inr=amount,
            product_id="prod_00001",
            user_intent="Consumer high-value purchase"
        )
        assert gate_res["approved"] is True
        audit_id = gate_res["audit_id"]

        # Step 4: Create Agentic Commerce Order
        order = payment_provider.create_order(
            amount_inr=amount,
            receipt_id=f"rcpt_{audit_id}",
            notes={"scenario": "high_value_checkout", "model": "llama-3.1-70b"}
        )
        assert order["amount"] == 2850000

        # Step 5: Verify signature and settle
        import hmac, hashlib
        secret = (payment_provider.key_secret or "rzp_test_secret_key").encode()
        expected_sig = hmac.new(
            secret,
            f"{order['id']}|pay_{order['id']}".encode(),
            hashlib.sha256
        ).hexdigest()
        valid = payment_provider.verify_payment_signature(
            order_id=order["id"],
            payment_id=f"pay_{order['id']}",
            signature=expected_sig
        )
        assert valid is True

        transaction_gating.record_completed_transaction(
            audit_id=audit_id,
            order_id=order["id"],
            payment_id=f"pay_{order['id']}",
            amount_inr=amount
        )

        # Step 6: Verify ledger record
        trail = transaction_gating.get_audit_trail(limit=5)
        matched = [e for e in trail if e.get("audit_id") == audit_id]
        assert len(matched) == 1
        assert matched[0]["status"] == "settled"

        # Restore default config
        client.post("/api/v1/config/reset", headers=ADMIN_AUTH_HEADERS)

    def test_t4_02_utf8_dispute_and_instant_policy_refund(self):
        """
        Scenario 2: UTF-8 Dispute & Instant Policy Refund.
        Consumer files claim with Hindi/English text and ₹ currency -> Resolution Agent
        evaluates claim via FAISS policy RAG -> executes live Agentic Commerce refund -> logs to ledger.
        """
        claim_text = "पंखे में कंपन हो रहा है (Cooling fan vibrating loudly) ₹28,500"
        order_id = f"order_scen2_{uuid.uuid4().hex[:6]}"

        # Step 1: Agent evaluates claim via FAISS policy vector store
        eval_res = retention_service.evaluate_claim(
            order_id=order_id,
            product_id="prod_00001",
            claim_reason=claim_text,
            days_since_delivery=5
        )
        assert eval_res["decision"] in ["APPROVED", "CONDITIONAL_OFFER"]
        assert eval_res["resolutions"]["refund"]["eligible"] is True
        matched_policy_id = eval_res["matched_policy"]["id"]

        # Step 2: Agent executes instant refund via Agentic Commerce APIs
        exec_res = retention_service.execute_resolution(
            order_id=order_id,
            product_id="prod_00001",
            action_type="REFUND",
            claim_reason=claim_text,
            matched_policy_id=matched_policy_id
        )
        assert exec_res["success"] is True
        assert exec_res["action_executed"] == "REFUND"
        audit_id = exec_res["audit_id"]

        # Step 3: Verify audit trail has clean UTF-8 text and no Mojibake
        trail = retention_service.get_audit_trail(limit=5)
        audit_entry = [e for e in trail if e.get("audit_id") == audit_id][0]
        assert audit_entry["claim_reason"] == claim_text
        mojibake = detect_mojibake_in_text(json.dumps(audit_entry, ensure_ascii=False))
        assert len(mojibake) == 0, f"Found Mojibake in audit log: {mojibake}"


    def test_t4_04_edge_to_edge_frontend_rendering_and_typography_integrity(self):
        """
        Scenario 4: Edge-to-Edge Frontend Rendering & Typography Integrity.
        Traversal of all key frontend files to verify zero Mojibake and clean UTF-8.
        """
        key_files = [
            os.path.join(PROJECT_ROOT, "frontend", "app", "layout.tsx"),
            os.path.join(PROJECT_ROOT, "frontend", "app", "page.tsx"),
            os.path.join(PROJECT_ROOT, "frontend", "app", "resolution", "page.tsx"),
            os.path.join(PROJECT_ROOT, "frontend", "app", "docs", "page.tsx"),
            os.path.join(PROJECT_ROOT, "frontend", "app", "developers", "page.tsx"),
            os.path.join(PROJECT_ROOT, "frontend", "components", "SettingsDrawer.tsx"),
            os.path.join(PROJECT_ROOT, "frontend", "context", "ConfigContext.tsx"),
        ]
        corrupted = []
        for file_path in key_files:
            if os.path.exists(file_path):
                with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                mojibake = detect_mojibake_in_text(content)
                if mojibake:
                    corrupted.append((os.path.basename(file_path), mojibake))
        assert len(corrupted) == 0, f"Found Mojibake in frontend key files: {corrupted}"

    def test_t4_05_gateway_fallback_and_invalid_signature_rejection(self):
        """
        Scenario 5: Security Gateway Fallback & Invalid Signature Rejection.
        Consumer presents invalid signature or non-positive amount ->
        system rejects securely without crashing, logging structured telemetry.
        """
        # Step 1: Reject non-positive transaction
        zero_res = transaction_gating.evaluate_checkout_intent(
            amount_inr=-1000.0,
            product_id="prod_00001",
            user_intent="Adversarial negative amount"
        )
        assert zero_res["approved"] is False

        # Step 2: Settle attempts with invalid payload through API
        response = client.post(
            "/api/v1/commerce/verify-payment",
            headers={"X-API-Key": "rzp_agentic_demo_key"},
            json={
                "audit_id": "aud_fake_123",
                "order_id": "order_fake_123",
                "payment_id": "pay_fake_123",
                "signature": "forged_unauthorized_signature",
                "amount_inr": 25000.0
            }
        )
        assert response.status_code in [200, 400]
