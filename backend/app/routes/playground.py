from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session
from app.database.connection import get_session
from app.models.blueprint import Blueprint
from app.models.version import Version
from app.services.playground import PlaygroundService
from app.auth.security import get_current_user, AuthenticatedUser

router = APIRouter(prefix="/playground", tags=["Playground"])


_MAX_MESSAGES = 50
_MAX_CONTENT_CHARS = 20_000
_MAX_TOKENS = 4096
_MAX_DRAFT_CHARS = 20_000


def _assert_version_owned(session: Session, version_id: Optional[int], user_id: str) -> None:
    if not version_id:
        return
    v = session.get(Version, version_id)
    if not v:
        raise HTTPException(status_code=404, detail="Version not found.")
    if v.user_id and v.user_id != user_id:
        raise HTTPException(status_code=403, detail="This version does not belong to the current user.")


def _assert_blueprint_owned(session: Session, blueprint_id: Optional[int], user_id: str) -> None:
    if not blueprint_id:
        return
    bp = session.get(Blueprint, blueprint_id)
    if not bp:
        raise HTTPException(status_code=404, detail="Blueprint not found.")
    if bp.user_id and bp.user_id != user_id:
        raise HTTPException(status_code=403, detail="This blueprint does not belong to the current user.")

class MessageItem(BaseModel):
    role: str  # "user" or "assistant"
    content: str

class PlaygroundChatRequest(BaseModel):
    blueprint_id: Optional[int] = None
    version_id: Optional[int] = None
    is_draft: Optional[bool] = False
    draft_system_prompt: Optional[str] = ""
    draft_user_prompt: Optional[str] = ""
    messages: List[MessageItem] = []
    model: Optional[str] = "claude-3-5-sonnet"
    temperature: Optional[float] = 0.3
    max_tokens: Optional[int] = 250

class PlaygroundSaveRequest(BaseModel):
    blueprint_id: int
    version_id: Optional[int] = None
    version_label: Optional[str] = "V1"
    messages: List[Dict[str, Any]] = []
    model: Optional[str] = "claude-3-5-sonnet"
    temperature: Optional[float] = 0.3
    max_tokens: Optional[int] = 250
    conversation_id: Optional[str] = None

@router.post("/chat")
async def playground_chat(
    req: PlaygroundChatRequest,
    session: Session = Depends(get_session),
    current_user: AuthenticatedUser = Depends(get_current_user)
):
    _assert_blueprint_owned(session, req.blueprint_id, current_user.id)
    _assert_version_owned(session, req.version_id, current_user.id)

    if len(req.messages) > _MAX_MESSAGES:
        raise HTTPException(status_code=400, detail="Too many messages in one request.")
    for m in req.messages:
        if m.role not in ("user", "assistant", "system"):
            raise HTTPException(status_code=400, detail="Invalid message role.")
        if len(m.content or "") > _MAX_CONTENT_CHARS:
            raise HTTPException(status_code=400, detail="Message content is too long.")
    if (req.draft_system_prompt or "") and len(req.draft_system_prompt) > _MAX_DRAFT_CHARS:
        raise HTTPException(status_code=400, detail="System prompt is too long.")
    if (req.draft_user_prompt or "") and len(req.draft_user_prompt) > _MAX_DRAFT_CHARS:
        raise HTTPException(status_code=400, detail="User prompt is too long.")

    max_tokens = max(1, min(int(req.max_tokens or 250), _MAX_TOKENS))
    temperature = req.temperature if req.temperature is not None else 0.3
    temperature = max(0.0, min(float(temperature), 2.0))

    msg_dicts = [{"role": m.role, "content": m.content} for m in req.messages]
    return await PlaygroundService.process_chat(
        session=session,
        blueprint_id=req.blueprint_id,
        version_id=req.version_id,
        is_draft=bool(req.is_draft),
        draft_system_prompt=req.draft_system_prompt,
        draft_user_prompt=req.draft_user_prompt,
        messages=msg_dicts,
        model=req.model or "claude-3-5-sonnet",
        temperature=temperature,
        max_tokens=max_tokens,
    )

@router.post("/save")
def save_playground_session(
    req: PlaygroundSaveRequest,
    session: Session = Depends(get_session),
    current_user: AuthenticatedUser = Depends(get_current_user)
):
    _assert_blueprint_owned(session, req.blueprint_id, current_user.id)
    _assert_version_owned(session, req.version_id, current_user.id)

    if len(req.messages) > _MAX_MESSAGES:
        raise HTTPException(status_code=400, detail="Too many messages to save.")

    pg_session = PlaygroundService.save_session(
        session=session,
        blueprint_id=req.blueprint_id,
        version_id=req.version_id,
        version_label=req.version_label or "V1",
        messages=req.messages,
        user_id=current_user.id,
        model=req.model or "claude-3-5-sonnet",
        temperature=req.temperature if req.temperature is not None else 0.3,
        max_tokens=req.max_tokens or 250,
        conversation_id=req.conversation_id
    )
    return {
        "message": "Playground conversation saved successfully.",
        "session_id": pg_session.id,
        "conversation_id": pg_session.conversation_id
    }

@router.get("/sessions/{blueprint_id}")
def get_playground_sessions(
    blueprint_id: int,
    session: Session = Depends(get_session),
    current_user: AuthenticatedUser = Depends(get_current_user)
):
    _assert_blueprint_owned(session, blueprint_id, current_user.id)
    return PlaygroundService.get_sessions_for_blueprint(session, blueprint_id, current_user.id)
