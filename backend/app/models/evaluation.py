from datetime import datetime
from typing import Optional, List, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Relationship
from app.utils.datetime import utc_now

if TYPE_CHECKING:
    pass


class EvaluationSession(SQLModel, table=True):
    """
    One row per Evaluate click. Holds everything about a single A vs B evaluation:
    the two versions, the mode, the judge model, the overall scores, winner, and
    a raw verdict JSON blob. Per-parameter scores live in EvaluationParameterScore.
    """
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: str = Field(index=True, nullable=False)

    mode: str = Field(index=True)  # "static" | "performance"

    blueprint_a_id: Optional[int] = Field(default=None, index=True)
    blueprint_b_id: Optional[int] = Field(default=None, index=True)
    version_a_id: int = Field(index=True)
    version_b_id: int = Field(index=True)

    provider: Optional[str] = Field(default=None)
    judge_model: Optional[str] = Field(default=None)
    completion_model: Optional[str] = Field(default=None)

    status: str = Field(default="pending", index=True)  # pending|running|completed|failed

    winner: Optional[str] = Field(default=None)         # "A" | "B" | "tie"
    score_a: Optional[float] = Field(default=None)       # 0..100
    score_b: Optional[float] = Field(default=None)       # 0..100
    confidence: Optional[str] = Field(default=None)      # "low" | "medium" | "high"

    verdict: Optional[str] = Field(default=None)         # markdown / short summary
    report_json: Optional[str] = Field(default=None)     # full structured report (strengths, weaknesses, suggestions, etc)
    parameters_json: Optional[str] = Field(default=None) # list of parameter names evaluated
    weights_json: Optional[str] = Field(default=None)    # dict of parameter -> weight
    test_inputs_json: Optional[str] = Field(default=None)   # performance mode inputs
    outputs_json: Optional[str] = Field(default=None)       # performance mode A/B outputs

    error_message: Optional[str] = Field(default=None)

    created_at: datetime = Field(default_factory=utc_now)
    completed_at: Optional[datetime] = Field(default=None)

    scores: List["EvaluationParameterScore"] = Relationship(
        back_populates="session",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class EvaluationParameterScore(SQLModel, table=True):
    """
    One row per (session, prompt_label, parameter). Lets us render a parameter-by-parameter
    comparison without parsing JSON on the frontend.
    """
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="evaluationsession.id", index=True, nullable=False)

    prompt_label: str = Field(index=True)  # "A" | "B"
    parameter: str = Field(index=True)     # e.g. "Clarity"
    score: float = Field()                  # 0..10
    explanation: Optional[str] = Field(default=None)
    strengths_json: Optional[str] = Field(default=None)   # JSON array of strings
    weaknesses_json: Optional[str] = Field(default=None)  # JSON array of strings

    session: "EvaluationSession" = Relationship(back_populates="scores")
