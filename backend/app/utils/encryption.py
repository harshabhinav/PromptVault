"""
Symmetric encryption for API keys stored at rest.

The encryption key is read from env var APP_ENCRYPTION_KEY (urlsafe base64,
Fernet-compatible). If missing, a key is derived deterministically from
JWT_SECRET so that existing deployments keep working without manual setup.
In production, set APP_ENCRYPTION_KEY to a dedicated Fernet key.

Ciphertext is a Fernet token (str). Plaintext values stored before this
module existed are returned as-is on decrypt (silent fallback) so that
upgrades do not lose keys; next save re-encrypts them.
"""
from __future__ import annotations

import base64
import hashlib
import os
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken


def _derive_fernet_key() -> bytes:
    raw = os.getenv("APP_ENCRYPTION_KEY", "").strip()
    if raw:
        try:
            Fernet(raw.encode())
            return raw.encode()
        except Exception:
            pass
    seed = os.getenv("JWT_SECRET", "") or os.getenv("SECRET_KEY", "") or "pv-fallback-seed"
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


_FERNET = Fernet(_derive_fernet_key())
_CIPHERTEXT_PREFIX = "pv1:"


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    token = _FERNET.encrypt(plaintext.encode("utf-8")).decode("utf-8")
    return f"{_CIPHERTEXT_PREFIX}{token}"


def decrypt_secret(ciphertext: Optional[str]) -> Optional[str]:
    if not ciphertext:
        return None
    if not ciphertext.startswith(_CIPHERTEXT_PREFIX):
        return ciphertext
    token = ciphertext[len(_CIPHERTEXT_PREFIX):]
    try:
        return _FERNET.decrypt(token.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        return None


def is_encrypted(value: Optional[str]) -> bool:
    return bool(value) and value.startswith(_CIPHERTEXT_PREFIX)
