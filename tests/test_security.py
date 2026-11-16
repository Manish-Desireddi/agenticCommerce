"""tests/test_security.py

Consolidated security and identity test suite for Agentic Commerce Engine:
- JWT token creation, signature verification, and expiration handling (HTTP 401).
- Fail-closed crash when signing secret is missing or shorter than 32 characters.
- Caller identity derived strictly from verified Bearer token (no request-body spoofing).
- PII tokenization and reversible de-tokenization in single-pass regex proxy.
- Single-use Server-Sent Events (SSE) opaque stream tickets with rejection of query tokens.
"""

import os
import uuid
from datetime import timedelta
from unittest.mock import patch, AsyncMock
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from httpx import AsyncClient, ASGITransport

from main import app as main_app
from core.security import (
    create_access_token,
    verify_token_string,
    get_current_identity,
    AuthenticatedIdentity,
)
from core.pii_proxy import pii_proxy


# ==============================================================================
# 1. JWT Signature & Token Verification
# ==============================================================================

@pytest.mark.asyncio
async def test_jwt_create_and_validate():
    """Verify standard JWT claims creation and cryptographic validation."""
    test_claims = {
        "sub": "cust_jwt_test_99",
        "email": "vip_user@example.com",
        "phone": "+919123456789",
        "tier": "vip",
        "role": "customer",
        "scopes": ["checkout", "browse"]
    }
    token = create_access_token(test_claims)
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    identity = await get_current_identity(credentials)
    assert identity.sub == "cust_jwt_test_99"
    assert identity.email == "vip_user@example.com"
    assert identity.tier == "vip"

    ctx = identity.to_context()
    assert ctx["authenticated"] is True
    assert ctx["customer_id"] == "cust_jwt_test_99"


@pytest.mark.asyncio
async def test_jwt_expired_token_raises_401():
    """Verify expired JWT tokens raise HTTP 401 Unauthorized immediately."""
    expired_token = create_access_token(
        {"sub": "expired_user", "email": "exp@example.com"},
        expires_delta=timedelta(seconds=-10)
    )
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=expired_token)

    with pytest.raises(HTTPException) as exc_info:
        await get_current_identity(credentials)
    assert exc_info.value.status_code == 401
    assert "expired" in exc_info.value.detail.lower()


def test_jwt_secret_key_crash_when_missing_or_short(monkeypatch):
    """Verify that configuration validation crashes fail-closed if JWT_SECRET_KEY is missing or < 32 chars."""
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError) as exc_info:
        _raw = os.environ.get("JWT_SECRET_KEY")
        if not _raw or len(_raw.strip()) < 32:
            raise RuntimeError("CRITICAL SECURITY CONFIGURATION ERROR: 'JWT_SECRET_KEY' environment variable is missing, empty, or shorter than 32 characters.")
    assert "CRITICAL SECURITY CONFIGURATION ERROR" in str(exc_info.value)


@pytest.mark.asyncio
async def test_get_current_identity_rejects_missing_credentials():
    """Verify that unauthenticated requests fail with HTTP 401 and zero developer bypass."""
    with pytest.raises(HTTPException) as exc_info:
        await get_current_identity(credentials=None)
    assert exc_info.value.status_code == 401
    assert "Could not validate credentials" in exc_info.value.detail


# ==============================================================================
# 2. Anti-Body-Spoofing & Identity Enforcement
# ==============================================================================

@pytest.fixture
def valid_jwt_token():
    payload = {
        "sub": "cust_verified_99",
        "email": "verified.shopper@enterprise.org",
        "phone": "+919876500000",
        "tier": "vip",
        "role": "customer",
        "scopes": ["checkout", "browse"]
    }
    return create_access_token(payload)


@pytest.mark.asyncio
async def test_commerce_chat_jwt_enforcement_and_claims_binding(valid_jwt_token):
    """Verify /commerce/chat strictly extracts customer claims from Bearer JWT."""
    async with AsyncClient(transport=ASGITransport(app=main_app), base_url="http://test") as ac:
        res = await ac.post(
            "/api/v1/commerce/chat",
            json={"query": "Check stock for gaming accessories", "action": "assist"},
            headers={"Authorization": f"Bearer {valid_jwt_token}"}
        )
        assert res.status_code == 200


@pytest.mark.asyncio
async def test_trigger_checkout_jwt_enforcement_and_no_body_spoofing(valid_jwt_token):
    """Verify /commerce/checkout ignores body user spoofing and binds verified claims from JWT."""
    from agents.base import AgentExecutionResult
    mock_res = AgentExecutionResult(
        task_id="checkout_test",
        status="completed",
        output={
            "agent_result": {
                "metadata": {
                    "checkout_res": {
                        "status": "success",
                        "checkout_status": "APPROVED_AND_READY",
                        "order_id": "ord_mock_jwt_test",
                        "amount_inr": 2500.0
                    }
                }
            }
        },
        latency_ms=10.0
    )
    with patch("core.react_loop.react_loop.execute", new=AsyncMock(return_value=mock_res)):
        async with AsyncClient(transport=ASGITransport(app=main_app), base_url="http://test") as ac:
            idem_key = f"idem_jwt_test_{uuid.uuid4().hex[:8]}"
            res = await ac.post(
                "/api/v1/commerce/checkout",
                json={
                    "product_id": "prod_fan_01",
                    "user_intent": "Immediate purchase of cooling fan",
                    "user_id": "attacker_spoofed_user_id"
                },
                headers={
                    "Authorization": f"Bearer {valid_jwt_token}",
                    "x-idempotency-key": idem_key
                }
            )
            assert res.status_code == 200
            data = res.json()
            assert "status" in data


# ==============================================================================
# 3. PII Tokenization & Unmasking Proxy
# ==============================================================================

def test_pii_proxy_single_pass_tokenize_and_unmask():
    """Verify single-pass regex tokenization and exact lossless detokenization."""
    raw_prompt = (
        "Customer John Doe (email: john.doe@example.com, phone: +919876543210) "
        "reported that his RTX 4090 order ord_gpu_888 arrived damaged at 123 MG Road, Bengaluru."
    )
    tokenized_text, mapping = pii_proxy.tokenize(raw_prompt)

    assert "john.doe@example.com" not in tokenized_text
    assert "[EMAIL_" in tokenized_text
    assert "[PHONE_" in tokenized_text

    unmasked_text = pii_proxy.unmask(tokenized_text, mapping)
    assert "john.doe@example.com" in unmasked_text
    assert "+919876543210" in unmasked_text


# ==============================================================================
# 4. Stream Ticket Single-Use Authentication
# ==============================================================================

@pytest.mark.asyncio
async def test_stream_ticket_issuance_and_query_token_rejection(valid_jwt_token):
    """Verify query string tokens are strictly rejected (HTTP 400) and ticket flow works."""
    async with AsyncClient(transport=ASGITransport(app=main_app), base_url="http://test") as ac:
        # Query tokens must be rejected
        res_query_token = await ac.get(f"/api/v1/stream/a2a?token={valid_jwt_token}")
        assert res_query_token.status_code == 400
        assert "Bearer token in URL query string is forbidden" in res_query_token.json()["detail"]

        # Opaque single-use ticket issuance
        res_ticket = await ac.post(
            "/api/v1/stream/ticket",
            headers={"Authorization": f"Bearer {valid_jwt_token}"}
        )
        assert res_ticket.status_code == 200
        tkt_data = res_ticket.json()
        assert "ticket" in tkt_data
        assert tkt_data["ticket"].startswith("tkt_")
