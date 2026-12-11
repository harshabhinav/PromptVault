"""
Symmetric encryption for API keys stored at rest.

The encryption key is read from env var APP_ENCRYPTION_KEY (urlsafe base64,
Fernet-compatible). In production this MUST be set explicitly; the previous
"derive from JWT_SECRET" behaviour tied the encryption key to the auth
signing key, so rotating one invalidated or weakened the other. For local
development the derived-from-secret path is still available but it is
printed as a warning so it isn't accidentally used in prod.

Ciphertext is a Fernet token (str). Plaintext values stored before this
module existed are returned as-is on decrypt (silent fallback) so that
upgrades do not lose keys; next save re-encrypts them.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import sys
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

_log = logging.getLogger("Encryption")


def _derive_fernet_key() -> bytes:
    raw = os.getenv("APP_ENCRYPTION_KEY", "").strip()
    if raw:
        try:
            Fernet(raw.encode())
            return raw.encode()
        except Exception:
            _log.error("[Encryption] APP_ENCRYPTION_KEY is not a valid Fernet key.")
            sys.exit(1)

    env = os.getenv("ENVIRONMENT", "development").lower()
    if env in ("production", "prod"):
        _log.error(
            "[Encryption] APP_ENCRYPTION_KEY is not configured. Refusing to start "
            "in production without a dedicated encryption key."
        )
        sys.exit(1)

    seed = os.getenv("JWT_SECRET", "") or os.getenv("SECRET_KEY", "")
    if not seed:
        _log.error("[Encryption] No APP_ENCRYPTION_KEY or seed available; cannot derive key.")
        sys.exit(1)
    _log.warning(
        "[Encryption] APP_ENCRYPTION_KEY not set; deriving a dev key from JWT_SECRET. "
        "Set APP_ENCRYPTION_KEY to a dedicated Fernet key before deploying."
    )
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
