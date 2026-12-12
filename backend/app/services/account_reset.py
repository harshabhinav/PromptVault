"""
Account-reset service: wipes every user-scoped row owned by a given user
without touching the user's auth record. Used by POST /settings/account/reset.

The wipe runs inside a single database transaction. Order matters because
EvaluationParameterScore.session_id → EvaluationSession is a non-ORM
constraint — delete children first, then parents.
"""
from __future__ import annotations

import logging
from typing import Dict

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
