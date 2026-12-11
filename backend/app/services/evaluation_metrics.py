"""
Dashboard metrics derived from the EvaluationSession table.

Two numbers live here:

* ``successful_test_count(user_id)`` — the "Comparison Runs" tile. A static
  evaluation contributes 1; a performance evaluation contributes one per
  test input whose generated outputs on BOTH sides did not fail. Only
  evaluations with ``status == "completed"`` are counted, so deleting an
  evaluation (which cascades its parameter scores and removes the row)
  immediately removes its contribution.

* ``per_blueprint_latest_score(user_id)`` / ``average_ai_score(user_id)`` —
  the "Avg AI Score" tile. For every blueprint that appears as either side
  of a completed evaluation, take the score from the single latest
  completed evaluation for that blueprint. Average those. Returns ``None``
  when the user has no completed evaluations the UI should call it
  "No evaluations yet." instead of rendering 0.

Both functions scope strictly by ``user_id`` and never touch data for
other users.
"""
from __future__ import annotations

import json
import logging
from typing import Dict, List, Optional, Tuple

from sqlmodel import Session, select

from app.models.evaluation import EvaluationSession

logger = logging.getLogger("EvaluationMetrics")


_GENERATION_FAILED_MARKER = "[generation failed"


def _count_tests_in_session(session_row: EvaluationSession) -> int:
    """How many successful test executions this single evaluation contributes."""
    if session_row.status != "completed":
        return 0

    mode = (session_row.mode or "").lower()
    if mode == "static":
        return 1
    if mode != "performance":
        return 0

    # Performance mode: parse the stored inputs and outputs. If either
    # column is missing or malformed, fall back to zero rather than lie.
    try:
        inputs = json.loads(session_row.test_inputs_json or "[]")
    except Exception:
        return 0
    if not isinstance(inputs, list) or not inputs:
        return 0

    try:
        outputs = json.loads(session_row.outputs_json or "{}")
    except Exception:
        outputs = {}
    outs_a = outputs.get("A") if isinstance(outputs, dict) else None
    outs_b = outputs.get("B") if isinstance(outputs, dict) else None
    if not isinstance(outs_a, list):
        outs_a = []
    if not isinstance(outs_b, list):
        outs_b = []

    successful = 0
    for i in range(len(inputs)):
        a = outs_a[i] if i < len(outs_a) else ""
        b = outs_b[i] if i < len(outs_b) else ""
        if (
            isinstance(a, str)
            and isinstance(b, str)
            and not a.startswith(_GENERATION_FAILED_MARKER)
            and not b.startswith(_GENERATION_FAILED_MARKER)
            and a.strip()
            and b.strip()
        ):
            successful += 1
    return successful


def successful_test_count(db: Session, user_id: str) -> int:
    """Total successful test executions across the user's completed evaluations."""
    rows = db.exec(
        select(EvaluationSession).where(
            EvaluationSession.user_id == user_id,
            EvaluationSession.status == "completed",
        )
    ).all()
    return sum(_count_tests_in_session(r) for r in rows)


def per_blueprint_latest_score(db: Session, user_id: str) -> Dict[int, float]:
    """For each blueprint, the score from its latest completed evaluation.

    Each evaluation touches up to two blueprints (``blueprint_a_id`` and
    ``blueprint_b_id``). For each blueprint we pick the most recent
    completed evaluation it appears in — on each side separately — and use
    the score from that side.
    """
    rows = db.exec(
        select(EvaluationSession)
        .where(
            EvaluationSession.user_id == user_id,
            EvaluationSession.status == "completed",
        )
        .order_by(EvaluationSession.completed_at.desc(), EvaluationSession.id.desc())
    ).all()

    latest: Dict[int, Tuple[int, float]] = {}  # bp_id -> (eval_id, score)

    for r in rows:
        if r.blueprint_a_id is not None and r.score_a is not None:
            cur = latest.get(r.blueprint_a_id)
            if cur is None or r.id > cur[0]:
                latest[r.blueprint_a_id] = (r.id, float(r.score_a))
        if r.blueprint_b_id is not None and r.score_b is not None:
            cur = latest.get(r.blueprint_b_id)
            if cur is None or r.id > cur[0]:
                latest[r.blueprint_b_id] = (r.id, float(r.score_b))

    return {bp: score for bp, (_, score) in latest.items()}


def average_ai_score(db: Session, user_id: str) -> Optional[float]:
    """Mean of the per-blueprint latest scores, rounded to 2 decimals.

    Returns ``None`` if the user has no completed evaluations — the
    dashboard must render "No evaluations yet." rather than 0.
    """
    per_bp = per_blueprint_latest_score(db, user_id)
    if not per_bp:
        return None
    values: List[float] = [v for v in per_bp.values() if v is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def score_for_blueprint(db: Session, user_id: str, blueprint_id: int) -> Optional[float]:
    """Score for a single blueprint, used by the per-row dashboard list."""
    per_bp = per_blueprint_latest_score(db, user_id)
    value = per_bp.get(blueprint_id)
    if value is None:
        return None
    return round(float(value), 2)
