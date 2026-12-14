"""Skip markers for tests that exercise live third-party services.

These tests run against real Pinecone, OpenRouter and Razorpay (no mocks), so they only
make sense when the corresponding credentials are present in the environment.
"""
import pytest

from core.config import settings


def _razorpay_configured() -> bool:
    key_id, secret = settings.razorpay_key_id or "", settings.razorpay_key_secret or ""
    return bool(key_id and secret) and "YourKey" not in key_id and "YourKey" not in secret


requires_pinecone = pytest.mark.skipif(
    not settings.pinecone_api_key, reason="PINECONE_API_KEY not set"
)
requires_openrouter = pytest.mark.skipif(
    not settings.openrouter_api_key, reason="OPENROUTER_API_KEY not set"
)
requires_razorpay = pytest.mark.skipif(
    not _razorpay_configured(), reason="RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET not set"
)
requires_live_services = pytest.mark.skipif(
    not (settings.pinecone_api_key and settings.openrouter_api_key),
    reason="PINECONE_API_KEY and OPENROUTER_API_KEY required for a healthy dependency report",
)
