"""
Account-reset service: wipes every user-scoped row owned by a given user
without touching the user's auth record. Used by POST /settings/account/reset.

Password verification is delegated to Supabase's /auth/v1/token endpoint
(grant_type=password). A successful token response proves the submitted
password matches what Supabase has on file; the token itself is discarded
immediately.

The wipe runs inside a single database transaction. Order matters because
EvaluationParameterScore.session_id → EvaluationSession is a non-ORM
constraint — delete children first, then parents.
"""
from __future__ import annotations

import logging
import os
from typing import Dict

import httpx
from fastapi import HTTPException, status
from sqlmodel import Session, delete, select

from app.models.activity import Activity
from app.models.api_key import UserApiKey
from app.models.blueprint import Blueprint
from app.models.comparison import Comparison
from app.models.evaluation import EvaluationParameterScore, EvaluationSession
from app.models.playground_session import PlaygroundSession
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.version import Version

logger = logging.getLogger("PromptVaultAccountReset")

REQUIRED_CONFIRMATION_PHRASE = "DELETE MY DATA"


def verify_supabase_password(email: str, password: str) -> bool:
    """
    Verify the user's Supabase Auth password without minting a usable token.

    Returns True when Supabase accepts the password, False otherwise. Any
    non-boolean failure (network, config) raises HTTPException(503) so the
    caller can surface a specific error to the user instead of silently
    treating it as a bad password.
    """
    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    # Accept either the backend-specific name or the Vite-prefixed name the
    # frontend already uses — on Vercel the project's env vars are visible
    # to functions regardless of prefix, so operators only need one of
    # these set. The anon key is public by design (ships to every browser).
    anon_key = (
        os.getenv("SUPABASE_ANON_KEY", "").strip()
        or os.getenv("VITE_SUPABASE_ANON_KEY", "").strip()
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY", "").strip()
    )

    if not supabase_url or not anon_key:
        logger.error(
            "verify_supabase_password: SUPABASE_URL or anon key missing "
            "(tried SUPABASE_ANON_KEY, VITE_SUPABASE_ANON_KEY, NEXT_PUBLIC_SUPABASE_ANON_KEY)"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "password_verification_unavailable",
                "message": (
                    "Password verification is not configured. Set "
                    "SUPABASE_ANON_KEY in the backend environment."
                ),
            },
        )

    url = f"{supabase_url}/auth/v1/token?grant_type=password"
    headers = {
        "apikey": anon_key,
        "Content-Type": "application/json",
    }
    payload = {"email": email, "password": password}

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.exception("verify_supabase_password: network error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not reach the authentication server.",
        )

    if resp.status_code == 200:
        return True
    if resp.status_code in (400, 401):
        # Supabase returns 400 "Invalid login credentials" for wrong password.
        return False

    # Anything else (429, 5xx) is a service issue — don't treat it as a bad
    # password, which would let the caller believe the password was wrong.
    logger.error(
        "verify_supabase_password: unexpected status %s: %s",
        resp.status_code,
        resp.text[:200],
    )
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication server is temporarily unavailable.",
    )


def wipe_user_workspace(session: Session, user_id: str) -> Dict[str, int]:
    """
    Delete every workspace row owned by ``user_id`` in a single transaction.

    Returns a count of rows removed per table so the caller can log/report
    the summary. Does NOT touch the user's auth record, email verification
    tokens, or anything outside of PromptVault's own workspace tables.
    """
    if not user_id:
        raise ValueError("user_id is required")

    removed: Dict[str, int] = {}

    # 1. EvaluationParameterScore has a FK to EvaluationSession.id. Delete
    # the children first so the parent delete doesn't fail. The subquery
    # scopes to just this user's sessions — no cross-user data touched.
    session_ids_subquery = select(EvaluationSession.id).where(
        EvaluationSession.user_id == user_id
    )
    child_q = delete(EvaluationParameterScore).where(
        EvaluationParameterScore.session_id.in_(session_ids_subquery)
    )
    removed["evaluation_parameter_score"] = _exec_delete(session, child_q)

    # 2. All other user-scoped tables. Order here doesn't matter because
    # no further ORM-level cascades depend on these within this user's scope.
    for label, model in [
        ("evaluation_session", EvaluationSession),
        ("comparison", Comparison),
        ("activity", Activity),
        ("test_run", TestRun),
        ("test_case", TestCase),
        ("version", Version),
        ("blueprint", Blueprint),
        ("user_api_key", UserApiKey),
        ("playground_session", PlaygroundSession),
    ]:
        q = delete(model).where(model.user_id == user_id)
        removed[label] = _exec_delete(session, q)

    session.commit()
    return removed


def _exec_delete(session: Session, stmt) -> int:
    """Execute a bulk delete and return affected row count (0 if unknown)."""
    result = session.exec(stmt)
    try:
        return int(result.rowcount or 0)
    except Exception:
        return 0
