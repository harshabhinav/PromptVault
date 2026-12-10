"""
Per-user API credential retrieval and storage.

Keys are stored encrypted at rest in the `userapikey` table using Fernet.
Plain-text values written by older code are tolerated transparently: a
successful decrypt returns the plaintext; a value stored before encryption
was introduced is returned as-is and re-encrypted on next save.

Credentials never cross the API boundary verbatim; routes only return
booleans or masked previews.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from sqlmodel import Session, select

from app.models.api_key import UserApiKey
from app.utils.datetime import utc_now
from app.utils.encryption import decrypt_secret, encrypt_secret, is_encrypted

logger = logging.getLogger("CredentialService")


class CredentialService:
    PROVIDER = "gemini"

    @staticmethod
    def _load_entry(session: Session, user_id: str) -> Optional[UserApiKey]:
        return session.exec(
            select(UserApiKey).where(UserApiKey.user_id == user_id)
        ).first()

    @staticmethod
    def get_gemini_key(session: Session, user_id: str) -> Optional[str]:
        """Decrypt and return the user's Gemini key, or None.

        Priority:
          1. User's stored key (decrypted).
          2. Backend-wide GEMINI_API_KEY env fallback (useful in local dev).
        """
        entry = CredentialService._load_entry(session, user_id)
        if entry and entry.gemini_key:
            try:
                decrypted = decrypt_secret(entry.gemini_key)
            except Exception:
                decrypted = None
            if decrypted:
                return decrypted.strip() or None

        env_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if env_key:
            return env_key
        return None

    @staticmethod
    def save_gemini_key(session: Session, user_id: str, raw_key: str) -> None:
        """Encrypt-and-upsert the key. Empty/whitespace clears the slot."""
        value = (raw_key or "").strip()
        entry = CredentialService._load_entry(session, user_id)
        if not entry:
            entry = UserApiKey(user_id=user_id)
            session.add(entry)
        entry.gemini_key = encrypt_secret(value) if value else None
        entry.updated_at = utc_now()
        session.commit()

    @staticmethod
    def clear_gemini_key(session: Session, user_id: str) -> bool:
        entry = CredentialService._load_entry(session, user_id)
        if not entry or not entry.gemini_key:
            return False
        entry.gemini_key = None
        entry.updated_at = utc_now()
        session.commit()
        return True

    @staticmethod
    def mask(key: Optional[str]) -> Optional[str]:
        if not key:
            return None
        if len(key) <= 8:
            return "****"
        return f"{key[:4]}...{key[-4:]}"

    @staticmethod
    def is_gemini_configured(session: Session, user_id: str) -> bool:
        return bool(CredentialService.get_gemini_key(session, user_id))

    @staticmethod
    def rekey_if_plaintext(session: Session, user_id: str) -> None:
        """One-shot migration helper: if an existing row stores plaintext,
        re-encrypt it in place. Called opportunistically on reads."""
        entry = CredentialService._load_entry(session, user_id)
        if entry and entry.gemini_key and not is_encrypted(entry.gemini_key):
            entry.gemini_key = encrypt_secret(entry.gemini_key)
            entry.updated_at = utc_now()
            session.commit()
