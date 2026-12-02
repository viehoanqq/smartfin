"""Business service layer for chat sessions, messages, suggestions, and AI orchestration."""
from typing import Callable

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.ai.chat.service import build_starter_suggestions, financial_context, generate_answer
from app.repositories import chat_repo
from app.schemas.chat import ChatRequest


def _serialize_message(msg, *, slots_override: dict | None = None) -> dict:
    slots = slots_override if slots_override is not None else (msg.slots_json or {})
    return {
        "id": msg.id,
        "role": msg.role,
        "content": msg.content,
        "links": slots.get("links") or [],
        "suggestions": slots.get("suggestions") or [],
        "created_at": msg.created_at,
    }


class ChatService:
    @staticmethod
    def _require_session(db: Session, user_id: int, session_id: int):
        session = chat_repo.get_session_by_id(db, user_id, session_id)
        if session is None:
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện")
        return session

    @staticmethod
    def get_suggestions(db: Session, user_id: int) -> dict:
        return {"suggestions": build_starter_suggestions(db, user_id)}

    @staticmethod
    def list_sessions(db: Session, user_id: int) -> list[dict]:
        rows = chat_repo.list_sessions_for_user(db, user_id)
        return [{"id": s.id, "title": s.title, "created_at": s.created_at} for s in rows]

    @staticmethod
    def list_messages(db: Session, user_id: int, session_id: int) -> list[dict]:
        ChatService._require_session(db, user_id, session_id)
        rows = chat_repo.list_messages_for_session(db, session_id)
        return [_serialize_message(m) for m in rows]

    @staticmethod
    def delete_session(db: Session, user_id: int, session_id: int) -> None:
        session = ChatService._require_session(db, user_id, session_id)
        chat_repo.delete_session(db, session)

    @staticmethod
    def send_message(
        db: Session,
        user_id: int,
        data: ChatRequest,
        *,
        answer_fn: Callable = generate_answer,
    ) -> dict:
        question = data.message.strip()
        if not question:
            raise HTTPException(422, "Nội dung không được để trống")

        session = (
            ChatService._require_session(db, user_id, data.session_id)
            if data.session_id is not None
            else None
        )
        previous = chat_repo.get_recent_history(db, session.id) if session else []
        facts = financial_context(db, user_id, question)
        reply_meta: dict = {}
        answer = answer_fn(question, facts, previous, db=db, user_id=user_id, meta_out=reply_meta)
        slots = {
            "links": reply_meta.get("links") or [],
            "suggestions": reply_meta.get("suggestions") or [],
        }
        if session is None:
            session = chat_repo.create_session(db, user_id, title=question)

        reply = chat_repo.add_turn_messages(db, session.id, question, answer, slots)
        return {
            "session_id": session.id,
            "message": _serialize_message(reply, slots_override=slots),
        }
