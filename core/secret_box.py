"""AES-256-GCM envelope for secrets stored at rest (user-supplied API keys).

The data key is derived from KEY_ENCRYPTION_SECRET, falling back to the JWT signing secret so a deployment that
already has one needs no new configuration. Values carry a version prefix so legacy plaintext rows are still
readable and get re-encrypted the next time they are written."""
import base64
import hashlib
import os
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core.config import settings

_PREFIX = "enc:v1:"


def _data_key() -> bytes:
    secret = os.environ.get("KEY_ENCRYPTION_SECRET") or settings.jwt_secret_key
    if not secret:
        raise RuntimeError("KEY_ENCRYPTION_SECRET or JWT_SECRET_KEY must be set to store secrets.")
    return hashlib.sha256(f"secret-box:{secret}".encode("utf-8")).digest()


def encrypt_secret(plaintext: str) -> str:
    nonce = os.urandom(12)
    sealed = AESGCM(_data_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    return _PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode("ascii")


def decrypt_secret(stored: Optional[str]) -> Optional[str]:
    if not stored:
        return None
    if not stored.startswith(_PREFIX):
        return stored  # legacy plaintext row; encrypted on next write
    raw = base64.urlsafe_b64decode(stored[len(_PREFIX):])
    try:
        return AESGCM(_data_key()).decrypt(raw[:12], raw[12:], None).decode("utf-8")
    except Exception:
        return None  # wrong key or tampered value: treat as absent rather than leak or crash
