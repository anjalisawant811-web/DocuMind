"""Pydantic v2 schemas for document upload, listing, metadata, and deletion."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ProcessingJobSummary(BaseModel):
    """Lightweight processing status snapshot returned with document metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    progress_percent: int
    current_step: str
    retry_count: int
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class DocumentResponse(BaseModel):
    """Public metadata for a user-owned document (never exposes internal storage path)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_filename: str
    content_hash: str
    file_size_bytes: int
    page_count: int
    status: str
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    latest_job: ProcessingJobSummary | None = None


class DocumentListResponse(BaseModel):
    """Paginated list of documents owned by the authenticated user."""

    items: list[DocumentResponse]
    total: int
    limit: int
    offset: int


class DocumentUploadItemResult(BaseModel):
    """Per-file outcome for single or multi-PDF upload batches."""

    filename: str
    outcome: Literal["accepted", "duplicate", "rejected"]
    document: DocumentResponse | None = None
    error_code: str | None = None
    error_message: str | None = None


class DocumentUploadBatchResponse(BaseModel):
    """Batch upload summary detailing every submitted file."""

    accepted_count: int
    duplicate_count: int
    rejected_count: int
    results: list[DocumentUploadItemResult] = Field(default_factory=list)


class DocumentStatusResponse(BaseModel):
    """Real-time ingestion progress snapshot for polling clients."""

    document_id: uuid.UUID
    status: str
    page_count: int
    chunk_count: int
    error_code: str | None = None
    error_message: str | None = None
    latest_job: ProcessingJobSummary | None = None


class DocumentChunkResponse(BaseModel):
    """Single extracted chunk with exact 1-indexed page attribution."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_index: int
    page_number: int
    token_count: int
    content: str
    has_embedding: bool


class DocumentChunkListResponse(BaseModel):
    """Paginated chunks belonging to a single user-owned document."""

    document_id: uuid.UUID
    items: list[DocumentChunkResponse]
    total: int
    limit: int
    offset: int
