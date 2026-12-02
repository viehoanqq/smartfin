from typing import List

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ai.chat.service import generate_answer
from app.core.deps import get_current_user
from app.db.session import get_db
from app.schemas.chat import (
    ChatMessageOut,
    ChatRequest,
    ChatSendResponse,
    ChatSessionOut,
    ChatSuggestionsOut,
)
from app.services.chat_service import ChatService

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.get("/suggestions", response_model=ChatSuggestionsOut)
def list_suggestions(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return ChatService.get_suggestions(db, user.id)


@router.get("/sessions", response_model=List[ChatSessionOut])
def list_sessions(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return ChatService.list_sessions(db, user.id)


@router.get("/sessions/{session_id}/messages", response_model=List[ChatMessageOut])
def list_messages(session_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return ChatService.list_messages(db, user.id, session_id)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    ChatService.delete_session(db, user.id, session_id)


@router.post("/messages", response_model=ChatSendResponse)
def send_message(data: ChatRequest, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return ChatService.send_message(db, user.id, data, answer_fn=generate_answer)
