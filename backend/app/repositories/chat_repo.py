"""Database repository for chat sessions and chat messages."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.domain import ChatMessage, ChatSession


def get_session_by_id(db: Session, user_id: int, session_id: int) -> ChatSession | None:
    return (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.user_id == user_id)
        .first()
    )


def list_sessions_for_user(db: Session, user_id: int, limit: int = 30) -> list[ChatSession]:
    latest = (
        db.query(ChatMessage.session_id, func.max(ChatMessage.id).label("last_message_id"))
        .group_by(ChatMessage.session_id)
        .subquery()
    )
    return (
        db.query(ChatSession)
        .outerjoin(latest, latest.c.session_id == ChatSession.id)
        .filter(ChatSession.user_id == user_id)
        .order_by(func.coalesce(latest.c.last_message_id, 0).desc(), ChatSession.created_at.desc())
        .limit(limit)
        .all()
    )


def list_messages_for_session(db: Session, session_id: int, limit: int = 100) -> list[ChatMessage]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.desc())
        .limit(limit)
        .all()
    )
    rows.reverse()
    return rows


def get_recent_history(db: Session, session_id: int, limit: int = 8) -> list[dict]:
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.desc())
        .limit(limit)
        .all()
    )
    return [
        {"role": m.role, "content": m.content}
        for m in reversed(rows)
        if m.role in {"user", "model"}
    ]


def create_session(db: Session, user_id: int, title: str) -> ChatSession:
    session = ChatSession(user_id=user_id, title=title[:80])
    db.add(session)
    db.flush()
    return session


def add_turn_messages(
    db: Session,
    session_id: int,
    question: str,
    answer: str,
    slots: dict,
) -> ChatMessage:
    db.add(ChatMessage(session_id=session_id, role="user", content=question))
    reply = ChatMessage(session_id=session_id, role="model", content=answer, slots_json=slots)
    db.add(reply)
    db.commit()
    db.refresh(reply)
    return reply


def delete_session(db: Session, session: ChatSession) -> None:
    db.delete(session)
    db.commit()
