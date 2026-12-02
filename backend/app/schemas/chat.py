"""Pydantic schemas for chatbot API endpoints."""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    session_id: Optional[int] = None


class ChatLink(BaseModel):
    kind: str
    label: str
    href: str
    meta: str = ""


class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    links: List[ChatLink] = []
    suggestions: List[str] = []
    created_at: Optional[datetime] = None


class ChatSendResponse(BaseModel):
    session_id: int
    message: ChatMessageOut


class ChatSessionOut(BaseModel):
    id: int
    title: Optional[str] = None
    created_at: Optional[datetime] = None


class ChatSuggestionsOut(BaseModel):
    suggestions: List[str]
