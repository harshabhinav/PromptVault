"""
Settings routes — single-provider API key management (Gemini).

Endpoints:
  GET    /settings/api-key         -> {configured, provider, masked, model}
  POST   /settings/api-key         -> save/update the user's Gemini key
  DELETE /settings/api-key         -> remove the user's stored key
  POST   /settings/api-key/test    -> validate the stored key against Gemini

Keys never leave the server; responses include only booleans + a short mask.

Legacy multi-provider endpoints (/settings/api-keys, .../test) are kept as
thin aliases so older clients do not break during rollout.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlmodel import Session

from app.auth.security import AuthenticatedUser, get_current_user
from app.database.connection import get_session
from app.services.credential_service import CredentialService
from app.services.providers.gemini_provider import GeminiProvider
from app.services.account_reset import (
    REQUIRED_CONFIRMATION_PHRASE,
    verify_supabase_password,
    wipe_user_workspace,
)

logger = logging.getLogger("PromptVaultSettings")

router = APIRouter(prefix="/settings", tags=["Settings"])

PROVIDER_LABEL = "Google Gemini"
PROVIDER_SLUG = "gemini"


class ApiKeyStatus(BaseModel):
    configured: bool
    provider: str
    provider_label: str
    masked: Optional[str] = None
    model: str


class ApiKeyUpdate(BaseModel):
    api_key: str


def _current_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-3.6-flash")


def _status_payload(session: Session, user_id: str) -> ApiKeyStatus:
    CredentialService.rekey_if_plaintext(session, user_id)
    key = CredentialService.get_gemini_key(session, user_id)
    return ApiKeyStatus(
        configured=bool(key),
        provider=PROVIDER_SLUG,
        provider_label=PROVIDER_LABEL,
        masked=CredentialService.mask(key),
        model=_current_model(),
    )


# ----------------- current single-provider API ------------------------------


@router.get("/api-key", response_model=ApiKeyStatus)
def get_api_key_status(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ApiKeyStatus:
    return _status_payload(session, current_user.id)


@router.post("/api-key", response_model=ApiKeyStatus)
def save_api_key(
    body: ApiKeyUpdate,
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ApiKeyStatus:
    value = (body.api_key or "").strip()
    if not value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "api_key_required",
                "message": "Please paste your Google Gemini API key.",
            },
        )
    CredentialService.save_gemini_key(session, current_user.id, value)
    logger.info("[PromptVault] Gemini API key stored for user=%s", current_user.id)
    return _status_payload(session, current_user.id)


@router.delete("/api-key", response_model=ApiKeyStatus)
def delete_api_key(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ApiKeyStatus:
    CredentialService.clear_gemini_key(session, current_user.id)
    logger.info("[PromptVault] Gemini API key cleared for user=%s", current_user.id)
    return _status_payload(session, current_user.id)


# ----------------- account reset (Danger Zone) ------------------------------


class AccountResetRequest(BaseModel):
    password: str
    confirmation_phrase: str


class AccountResetResponse(BaseModel):
    message: str
    removed: dict


@router.post("/account/reset", response_model=AccountResetResponse)
def reset_account(
    body: AccountResetRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> AccountResetResponse:
    """
    Permanently delete every workspace row owned by the authenticated user.

    Requires:
      1. The exact confirmation phrase.
      2. The user's current Supabase Auth password (verified live).

    The user's auth account survives — only workspace data in PromptVault's
    own PostgreSQL tables is removed, and only for ``current_user.id``.
    Cross-user data is never touched (every DELETE is scoped by user_id).
    """
    # Cheap checks first so we don't call Supabase for obviously-bad input.
    if (body.confirmation_phrase or "").strip() != REQUIRED_CONFIRMATION_PHRASE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "confirmation_phrase_mismatch",
                "message": f'Type exactly "{REQUIRED_CONFIRMATION_PHRASE}" to confirm.',
            },
        )
    if not (body.password or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "password_required",
                "message": "Enter your PromptVault account password.",
            },
        )

    if not verify_supabase_password(current_user.email, body.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": "invalid_password",
                "message": "Wrong password. Enter your current PromptVault password.",
            },
        )

    try:
        removed = wipe_user_workspace(session, current_user.id)
    except Exception as exc:
        # Transaction is rolled back automatically on the session — a fresh
        # commit() would only run if every delete succeeded.
        session.rollback()
        logger.exception("account reset failed for user=%s: %s", current_user.id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "reset_failed",
                "message": "Could not complete the reset. Try again in a moment.",
            },
        )

    logger.warning(
        "[PromptVault] account reset: user=%s removed=%s",
        current_user.id,
        removed,
    )
    return AccountResetResponse(
        message="Your PromptVault workspace has been reset.",
        removed=removed,
    )


@router.post("/api-key/test")
def test_api_key(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    key = CredentialService.get_gemini_key(session, current_user.id)
    if not key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "gemini_api_key_missing",
                "message": "No Google Gemini API key configured. Save one first.",
            },
        )
    provider = GeminiProvider()
    return provider.test_connection(api_key=key)


# ----------------- legacy aliases (soft-deprecated) -------------------------


class LegacyApiKeysResponse(BaseModel):
    gemini_configured: bool = False
    has_openai_key: bool = False
    has_anthropic_key: bool = False
    has_gemini_key: bool = False
    openai_masked: Optional[str] = None
    anthropic_masked: Optional[str] = None
    gemini_masked: Optional[str] = None


class LegacyApiKeysUpdateRequest(BaseModel):
    openai_key: Optional[str] = None
    anthropic_key: Optional[str] = None
    gemini_key: Optional[str] = None


class LegacyTestConnectionRequest(BaseModel):
    provider: str


@router.get("/api-keys", response_model=LegacyApiKeysResponse)
def legacy_get_user_api_keys(
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> LegacyApiKeysResponse:
    key = CredentialService.get_gemini_key(session, current_user.id)
    return LegacyApiKeysResponse(
        gemini_configured=bool(key),
        has_openai_key=False,
        has_anthropic_key=False,
        has_gemini_key=bool(key),
        openai_masked=None,
        anthropic_masked=None,
        gemini_masked=CredentialService.mask(key),
    )


@router.post("/api-keys")
def legacy_update_user_api_keys(
    req: LegacyApiKeysUpdateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if req.gemini_key is not None and req.gemini_key.strip():
        CredentialService.save_gemini_key(session, current_user.id, req.gemini_key)
    return {"message": "API key updated successfully."}


@router.post("/api-keys/test")
def legacy_test_api_key_connection(
    req: LegacyTestConnectionRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    if req.provider != "gemini":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "unsupported_provider",
                "message": "Only Google Gemini is supported. Configure it in Settings.",
            },
        )
    return test_api_key(current_user, session)
