"""
Evaluation routes.

GET    /evaluations/provider-status  -> whether inference is configured
POST   /evaluations/static           -> evaluate two prompts without executing them
POST   /evaluations/performance      -> execute and judge two prompts on test inputs
GET    /evaluations                  -> history for the current user
DELETE /evaluations                  -> delete every evaluation owned by the current user
GET    /evaluations/{id}             -> full report
DELETE /evaluations/{id}             -> delete own evaluation
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete as sa_delete
from sqlmodel import Session, select

from app.auth.security import AuthenticatedUser, get_current_user
from app.database.connection import get_session
from app.models.evaluation import EvaluationParameterScore, EvaluationSession
from app.models.version import Version
from app.services.evaluation_service import (
    DEFAULT_PARAMETERS,
    DEFAULT_WEIGHTS,
    EvaluationOutcome,
    PromptPayload,
    evaluation_service,
)
from app.services.providers.evaluation_inference import ProviderUnavailableError
from app.utils.datetime import utc_now

logger = logging.getLogger("EvaluationRoutes")

router = APIRouter(prefix="/evaluations", tags=["Evaluations"])


# ----------------- request / response models --------------------------------


class EvaluateRequest(BaseModel):
    version_a_id: int = Field(..., gt=0)
    version_b_id: int = Field(..., gt=0)
    parameters: Optional[List[str]] = None
    weights: Optional[Dict[str, float]] = None


class StaticEvaluateRequest(EvaluateRequest):
    pass


class PerformanceEvaluateRequest(EvaluateRequest):
    test_inputs: List[str] = Field(..., min_length=1, max_length=5)


class ParameterScoreOut(BaseModel):
    parameter: str
    score: float
    explanation: str
    strengths: List[str]
    weaknesses: List[str]


class PromptReportOut(BaseModel):
    label: str
    overall_score: float
    parameter_scores: List[ParameterScoreOut]
    strengths: List[str]
    weaknesses: List[str]
    improvement_suggestions: List[str]


class EvaluationResponse(BaseModel):
    id: int
    mode: str
    status: str
    provider: Optional[str]
    judge_model: Optional[str]
    completion_model: Optional[str]
    parameters: List[str]
    weights: Dict[str, float]
    winner: Optional[str]
    score_a: Optional[float]
    score_b: Optional[float]
    score_difference: Optional[float]
    confidence: Optional[str]
    verdict: Optional[str]
    prompt_a: Optional[PromptReportOut]
    prompt_b: Optional[PromptReportOut]
    test_inputs: Optional[List[str]] = None
    outputs: Optional[Dict[str, List[str]]] = None
    version_a_id: int
    version_b_id: int
    blueprint_a_id: Optional[int]
    blueprint_b_id: Optional[int]
    created_at: datetime
    completed_at: Optional[datetime]
    error_message: Optional[str] = None


class EvaluationSummary(BaseModel):
    id: int
    mode: str
    status: str
    winner: Optional[str]
    score_a: Optional[float]
    score_b: Optional[float]
    confidence: Optional[str]
    version_a_id: int
    version_b_id: int
    blueprint_a_id: Optional[int]
    blueprint_b_id: Optional[int]
    provider: Optional[str]
    judge_model: Optional[str]
    created_at: datetime
    completed_at: Optional[datetime]


class ProviderStatus(BaseModel):
    configured: bool
    providers: List[str]
    judge_model: str
    completion_model: str


class EvaluationDefaults(BaseModel):
    parameters: List[str]
    weights: Dict[str, float]


# ----------------- helpers --------------------------------------------------


def _load_version_for_user(session: Session, version_id: int, user: AuthenticatedUser) -> Version:
    v = session.get(Version, version_id)
    if not v:
        raise HTTPException(status_code=404, detail=f"Version {version_id} not found")
    if v.user_id and v.user_id != user.id:
        raise HTTPException(status_code=403, detail="This version does not belong to the current user")
    return v


def _record_session(
    db: Session,
    user: AuthenticatedUser,
    *,
    mode: str,
    version_a: Version,
    version_b: Version,
    parameters: List[str],
    weights: Dict[str, float],
) -> EvaluationSession:
    s = EvaluationSession(
        user_id=user.id,
        mode=mode,
        blueprint_a_id=version_a.blueprint_id,
        blueprint_b_id=version_b.blueprint_id,
        version_a_id=version_a.id,
        version_b_id=version_b.id,
        status="running",
        parameters_json=json.dumps(parameters),
        weights_json=json.dumps(weights),
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def _persist_outcome(db: Session, s: EvaluationSession, outcome: EvaluationOutcome) -> None:
    s.status = "completed"
    s.provider = outcome.provider
    s.judge_model = outcome.judge_model
    s.completion_model = outcome.completion_model
    s.winner = outcome.winner
    s.score_a = outcome.prompt_a_report.overall_score
    s.score_b = outcome.prompt_b_report.overall_score
    s.confidence = outcome.confidence
    s.verdict = outcome.verdict
    s.report_json = json.dumps(outcome.detailed_report)
    if outcome.test_inputs is not None:
        s.test_inputs_json = json.dumps(outcome.test_inputs)
    if outcome.outputs is not None:
        s.outputs_json = json.dumps(outcome.outputs)
    s.completed_at = utc_now()
    db.add(s)
    db.commit()
    db.refresh(s)

    for report in (outcome.prompt_a_report, outcome.prompt_b_report):
        for p in report.parameter_scores:
            db.add(
                EvaluationParameterScore(
                    session_id=s.id,
                    prompt_label=report.label,
                    parameter=p.parameter,
                    score=p.score,
                    explanation=p.explanation,
                    strengths_json=json.dumps(p.strengths),
                    weaknesses_json=json.dumps(p.weaknesses),
                )
            )
    db.commit()


def _mark_failed(db: Session, s: EvaluationSession, message: str) -> None:
    s.status = "failed"
    s.error_message = message[:2000]
    s.completed_at = utc_now()
    db.add(s)
    db.commit()


def _session_to_response(s: EvaluationSession) -> EvaluationResponse:
    parameters = _loads_or_default(s.parameters_json, DEFAULT_PARAMETERS)
    weights = _loads_or_default(s.weights_json, DEFAULT_WEIGHTS)
    report = _loads_or_default(s.report_json, None)
    test_inputs = _loads_or_default(s.test_inputs_json, None)
    outputs = _loads_or_default(s.outputs_json, None)

    prompt_a = _parse_report(report.get("prompt_a")) if isinstance(report, dict) else None
    prompt_b = _parse_report(report.get("prompt_b")) if isinstance(report, dict) else None
    score_diff = None
    if s.score_a is not None and s.score_b is not None:
        score_diff = round(abs(s.score_a - s.score_b), 2)

    return EvaluationResponse(
        id=s.id,
        mode=s.mode,
        status=s.status,
        provider=s.provider,
        judge_model=s.judge_model,
        completion_model=s.completion_model,
        parameters=parameters if isinstance(parameters, list) else DEFAULT_PARAMETERS,
        weights=weights if isinstance(weights, dict) else DEFAULT_WEIGHTS,
        winner=s.winner,
        score_a=s.score_a,
        score_b=s.score_b,
        score_difference=score_diff,
        confidence=s.confidence,
        verdict=s.verdict,
        prompt_a=prompt_a,
        prompt_b=prompt_b,
        test_inputs=test_inputs if isinstance(test_inputs, list) else None,
        outputs=outputs if isinstance(outputs, dict) else None,
        version_a_id=s.version_a_id,
        version_b_id=s.version_b_id,
        blueprint_a_id=s.blueprint_a_id,
        blueprint_b_id=s.blueprint_b_id,
        created_at=s.created_at,
        completed_at=s.completed_at,
        error_message=s.error_message,
    )


def _parse_report(data: Any) -> Optional[PromptReportOut]:
    if not isinstance(data, dict):
        return None
    try:
        return PromptReportOut(
            label=str(data.get("label") or ""),
            overall_score=float(data.get("overall_score") or 0.0),
            parameter_scores=[
                ParameterScoreOut(
                    parameter=str(p.get("parameter") or ""),
                    score=float(p.get("score") or 0.0),
                    explanation=str(p.get("explanation") or ""),
                    strengths=[str(x) for x in (p.get("strengths") or [])],
                    weaknesses=[str(x) for x in (p.get("weaknesses") or [])],
                )
                for p in (data.get("parameter_scores") or [])
                if isinstance(p, dict)
            ],
            strengths=[str(x) for x in (data.get("strengths") or [])],
            weaknesses=[str(x) for x in (data.get("weaknesses") or [])],
            improvement_suggestions=[str(x) for x in (data.get("improvement_suggestions") or [])],
        )
    except Exception:
        return None


def _loads_or_default(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


# ----------------- routes ---------------------------------------------------


@router.get("/defaults", response_model=EvaluationDefaults)
def get_defaults() -> EvaluationDefaults:
    return EvaluationDefaults(parameters=DEFAULT_PARAMETERS, weights=DEFAULT_WEIGHTS)


@router.get("/provider-status", response_model=ProviderStatus)
def get_provider_status(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> ProviderStatus:
    s = evaluation_service.provider_status(db, user.id)
    return ProviderStatus(**s)


@router.post("/static", response_model=EvaluationResponse)
async def run_static_evaluation(
    body: StaticEvaluateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> EvaluationResponse:
    if not evaluation_service.is_configured_for(db, user.id):
        raise HTTPException(
            status_code=503,
            detail=(
                "Configure your Google Gemini API key in Settings to start evaluating prompts."
            ),
        )
    if body.version_a_id == body.version_b_id:
        raise HTTPException(status_code=400, detail="Pick two different versions to evaluate.")

    v_a = _load_version_for_user(db, body.version_a_id, user)
    v_b = _load_version_for_user(db, body.version_b_id, user)
    params = body.parameters or DEFAULT_PARAMETERS

    session = _record_session(
        db, user,
        mode="static",
        version_a=v_a,
        version_b=v_b,
        parameters=params,
        weights=body.weights or DEFAULT_WEIGHTS,
    )

    try:
        outcome = await evaluation_service.run_static(
            PromptPayload(system=v_a.system_prompt or "", user=v_a.user_prompt or ""),
            PromptPayload(system=v_b.system_prompt or "", user=v_b.user_prompt or ""),
            session=db,
            user_id=user.id,
            parameters=params,
            weights=body.weights,
        )
    except ProviderUnavailableError as e:
        _mark_failed(db, session, f"Provider unavailable: {e}")
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.exception("[EvaluationRoutes] static run failed")
        _mark_failed(db, session, f"Evaluation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {e}")

    _persist_outcome(db, session, outcome)
    return _session_to_response(session)


@router.post("/performance", response_model=EvaluationResponse)
async def run_performance_evaluation(
    body: PerformanceEvaluateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> EvaluationResponse:
    if not evaluation_service.is_configured_for(db, user.id):
        raise HTTPException(
            status_code=503,
            detail=(
                "Configure your Google Gemini API key in Settings to start evaluating prompts."
            ),
        )
    if body.version_a_id == body.version_b_id:
        raise HTTPException(status_code=400, detail="Pick two different versions to evaluate.")

    v_a = _load_version_for_user(db, body.version_a_id, user)
    v_b = _load_version_for_user(db, body.version_b_id, user)
    params = body.parameters or DEFAULT_PARAMETERS

    session = _record_session(
        db, user,
        mode="performance",
        version_a=v_a,
        version_b=v_b,
        parameters=params,
        weights=body.weights or DEFAULT_WEIGHTS,
    )

    try:
        outcome = await evaluation_service.run_performance(
            PromptPayload(system=v_a.system_prompt or "", user=v_a.user_prompt or ""),
            PromptPayload(system=v_b.system_prompt or "", user=v_b.user_prompt or ""),
            body.test_inputs,
            session=db,
            user_id=user.id,
            parameters=params,
            weights=body.weights,
        )
    except ProviderUnavailableError as e:
        _mark_failed(db, session, f"Provider unavailable: {e}")
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        _mark_failed(db, session, str(e))
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("[EvaluationRoutes] performance run failed")
        _mark_failed(db, session, f"Evaluation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {e}")

    _persist_outcome(db, session, outcome)
    return _session_to_response(session)


@router.get("", response_model=List[EvaluationSummary])
def list_evaluations(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> List[EvaluationSummary]:
    rows = db.exec(
        select(EvaluationSession)
        .where(EvaluationSession.user_id == user.id)
        .order_by(EvaluationSession.created_at.desc())
    ).all()
    return [
        EvaluationSummary(
            id=r.id,
            mode=r.mode,
            status=r.status,
            winner=r.winner,
            score_a=r.score_a,
            score_b=r.score_b,
            confidence=r.confidence,
            version_a_id=r.version_a_id,
            version_b_id=r.version_b_id,
            blueprint_a_id=r.blueprint_a_id,
            blueprint_b_id=r.blueprint_b_id,
            provider=r.provider,
            judge_model=r.judge_model,
            created_at=r.created_at,
            completed_at=r.completed_at,
        )
        for r in rows
    ]


@router.get("/{evaluation_id}", response_model=EvaluationResponse)
def get_evaluation(
    evaluation_id: int,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> EvaluationResponse:
    s = db.get(EvaluationSession, evaluation_id)
    if not s or s.user_id != user.id:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    return _session_to_response(s)


@router.delete("", status_code=200)
def delete_all_evaluations(
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> Dict[str, int]:
    """Wipe the current user's entire evaluation history and its parameter scores.

    Scoped strictly by `user_id` — never touches another user's rows. Runs as
    two bulk DELETE statements (scores first for the FK, then sessions) so it
    finishes fast and doesn't trip the Vercel serverless timeout even when the
    user has hundreds of past evaluations.
    """
    user_session_ids = select(EvaluationSession.id).where(
        EvaluationSession.user_id == user.id
    )

    db.execute(
        sa_delete(EvaluationParameterScore).where(
            EvaluationParameterScore.session_id.in_(user_session_ids)
        )
    )
    result = db.execute(
        sa_delete(EvaluationSession).where(EvaluationSession.user_id == user.id)
    )
    db.commit()
    return {"deleted": int(result.rowcount or 0)}


@router.delete("/{evaluation_id}", status_code=204)
def delete_evaluation(
    evaluation_id: int,
    user: AuthenticatedUser = Depends(get_current_user),
    db: Session = Depends(get_session),
) -> None:
    s = db.get(EvaluationSession, evaluation_id)
    if not s or s.user_id != user.id:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    scores = db.exec(
        select(EvaluationParameterScore).where(EvaluationParameterScore.session_id == s.id)
    ).all()
    for sc in scores:
        db.delete(sc)
    db.delete(s)
    db.commit()
