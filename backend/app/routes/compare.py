from typing import List, Dict, Any
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlmodel import Session, select, delete
from app.database.connection import get_session
from app.schemas.compare import CompareRequest, CompareResponse
from app.services.compare_service import CompareService
from app.models.comparison import Comparison
from app.models.blueprint import Blueprint
from app.models.version import Version
from app.auth.security import get_current_user, AuthenticatedUser
from pydantic import BaseModel, Field as PydanticField

router = APIRouter(prefix="/compare", tags=["Compare Engine"])


class ComparisonHistoryItem(BaseModel):
    id: int
    blueprint_id: int
    blueprint_name: str
    version_a_id: int
    version_b_id: int
    version_a_label: str
    version_b_label: str
    comparison_type: str = "version"
    status: str = "success"
    created_at: str


@router.post("", response_model=CompareResponse, status_code=status.HTTP_200_OK)
async def run_comparison(
    data: CompareRequest,
    session: Session = Depends(get_session),
    current_user: AuthenticatedUser = Depends(get_current_user)
):
    """
    Accepts two Version IDs.
    Loads all test inputs for both versions, runs prompt completions concurrently,
    saves the results to the database, generates a comparative AI summary, and returns the aggregated results.
    """
    return await CompareService.run_comparison(session, data.versionA, data.versionB, current_user.id)


class GitDiffRequest(BaseModel):
    versionA: int
    versionB: int
    blueprintId: int

@router.post("/git-diff", status_code=status.HTTP_201_CREATED)
def log_git_diff_comparison(
    data: GitDiffRequest,
    session: Session = Depends(get_session),
    current_user: AuthenticatedUser = Depends(get_current_user)
):
    """
    Logs a successful Git Difference visual comparison into the database.

    Supports BOTH same-blueprint and cross-blueprint diffs. The log row still
    carries a single `blueprint_id` for history display — we pin it to the
    blueprint of version A. Ownership is verified per-row: the user must own
    the pinned blueprint AND both versions, but the two versions are allowed
    to live in different blueprints.
    """
    from fastapi import HTTPException

    bp = session.get(Blueprint, data.blueprintId)
    if not bp or (bp.user_id and bp.user_id != current_user.id):
        raise HTTPException(status_code=404, detail="Blueprint not found.")

    v_a = session.get(Version, data.versionA)
    v_b = session.get(Version, data.versionB)
    for v in (v_a, v_b):
        if not v or (v.user_id and v.user_id != current_user.id):
            raise HTTPException(status_code=404, detail="Version not found.")

    # Pin the logged blueprint to version A's actual blueprint so cross-
    # blueprint diffs are still recorded correctly, even when the client
    # sends the previously-selected blueprintId in the request.
    logged_blueprint_id = v_a.blueprint_id if v_a.blueprint_id is not None else data.blueprintId

    # If the client nominated a blueprint, make sure the user owns the one
    # we're actually logging under (in case v_a lives somewhere else).
    if logged_blueprint_id != data.blueprintId:
        bp_actual = session.get(Blueprint, logged_blueprint_id)
        if not bp_actual or (bp_actual.user_id and bp_actual.user_id != current_user.id):
            raise HTTPException(status_code=404, detail="Blueprint for version A not accessible.")

    comp = Comparison(
        user_id=current_user.id,
        blueprint_id=logged_blueprint_id,
        version_a_id=data.versionA,
        version_b_id=data.versionB,
        comparison_type="git_diff"
    )
    session.add(comp)
    session.commit()
    session.refresh(comp)
    return {"message": "Git difference logged successfully", "id": comp.id}


@router.get("/history", response_model=List[ComparisonHistoryItem])
def get_comparison_history(
    session: Session = Depends(get_session),
    current_user: AuthenticatedUser = Depends(get_current_user)
):
    """
    Returns all successful comparison run records for the authenticated user,
    ordered by created_at descending.
    """
    records = session.exec(
        select(Comparison)
        .where(Comparison.user_id == current_user.id)
        .order_by(Comparison.created_at.desc())
    ).all()

    result = []
    for comp in records:
        bp = session.get(Blueprint, comp.blueprint_id)
        bp_name = bp.name if bp else f"Blueprint #{comp.blueprint_id}"

        ver_a = session.get(Version, comp.version_a_id)
        ver_b = session.get(Version, comp.version_b_id)

        ver_a_label = f"V{ver_a.version_number}" if ver_a and ver_a.version_number else f"Node #{comp.version_a_id}"
        ver_b_label = f"V{ver_b.version_number}" if ver_b and ver_b.version_number else f"Node #{comp.version_b_id}"

        result.append({
            "id": comp.id,
            "blueprint_id": comp.blueprint_id,
            "blueprint_name": bp_name,
            "version_a_id": comp.version_a_id,
            "version_b_id": comp.version_b_id,
            "version_a_label": ver_a_label,
            "version_b_label": ver_b_label,
            "comparison_type": comp.comparison_type,
            "status": "success",
            "created_at": comp.created_at.isoformat()
        })

    return result


@router.delete("/history", status_code=status.HTTP_200_OK)
def clear_comparison_history(
    session: Session = Depends(get_session),
    current_user: AuthenticatedUser = Depends(get_current_user)
):
    """
    Permanently deletes ONLY comparison records for the authenticated user.
    Resets the Comparison Runs count to 0 without deleting blueprints or versions.
    """
    session.exec(
        delete(Comparison).where(Comparison.user_id == current_user.id)
    )
    session.commit()
    return {"message": "Comparison history cleared successfully."}

