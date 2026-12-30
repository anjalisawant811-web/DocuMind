"""Pydantic v2 schemas for RAG conversations, messages, citations, and summaries."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CreateConversationRequest(BaseModel):
    """Create a single-document or multi-document chat thread."""

    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    title: str | None = Field(default=None, max_length=200)

    @field_validator("document_ids")
    @classmethod
    def deduplicate_ids(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        unique = list(dict.fromkeys(value))
        if not unique:
            raise ValueError("Select at least one document.")
        return unique


class ConversationDocumentRef(BaseModel):
    """Lightweight document info attached to a conversation."""

    id: uuid.UUID
    original_filename: str
    status: str
    page_count: int


class ConversationResponse(BaseModel):
    """Conversation list item."""

    id: uuid.UUID
    title: str
    mode: str
    documents: list[ConversationDocumentRef]
    message_count: int
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """List of conversations owned by the authenticated user."""

    items: list[ConversationResponse]
    total: int


class CitationResponse(BaseModel):
    """Verified page-level citation persisted in PostgreSQL."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    original_filename: str | None = None
    page_number: int
    snippet: str
    relevance_score: float


class MessageResponse(BaseModel):
    """Single persisted user or assistant message with verified citations."""

    id: uuid.UUID
    role: str
    content: str
    model_name: str | None = None
    latency_ms: int | None = None
    created_at: datetime
    citations: list[CitationResponse] = Field(default_factory=list)


class ConversationDetailResponse(BaseModel):
    """Full conversation metadata and ordered message history."""

    id: uuid.UUID
    title: str
    mode: str
    documents: list[ConversationDocumentRef]
    messages: list[MessageResponse]
    created_at: datetime
    updated_at: datetime


class SendMessageRequest(BaseModel):
    """Ask a grounded question against a conversation's linked documents."""

    question: str = Field(min_length=2, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Question must contain at least 2 non-space characters.")
        return cleaned


class AskMessageResponse(BaseModel):
    """Response returned after asking a question in a conversation."""

    conversation_id: uuid.UUID
    user_message: MessageResponse
    assistant_message: MessageResponse
    grounded: bool
    refused: bool
    retrieved_chunks_count: int
    invalid_citations_stripped: int


class SummarizeRequest(BaseModel):
    """Request a cached or freshly generated document summary."""

    summary_type: Literal["short", "detailed", "key_points"] = "short"
    force_refresh: bool = False


class SummaryResponse(BaseModel):
    """Document summary payload with caching indicator."""

    id: uuid.UUID
    document_id: uuid.UUID
    summary_type: Literal["short", "detailed", "key_points"]
    summary_text: str
    model_name: str
    cached: bool
    created_at: datetime
