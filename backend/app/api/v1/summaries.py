"""Cached document summarization endpoints backed by Ollama."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import asc, select

from app.api.deps import CurrentUserDep, DbSessionDep, SettingsDep, enforce_ai_rate_limit
from app.api.v1.chat import LLMDep
from app.models.document import Document, DocumentChunk, DocumentSummary
from app.schemas.chat import SummarizeRequest, SummaryResponse
from app.services.llm import LLMServiceError
from app.services.rag import build_summary_messages

router = APIRouter(prefix="/documents", tags=["Summarization"])


@router.get("/{document_id}/summaries", response_model=list[SummaryResponse])
def list_document_summaries(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> list[SummaryResponse]:
    """List cached summaries for a user-owned document."""
    doc = db.execute(
        select(Document).where(Document.id == document_id, Document.user_id == current_user.id)
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    rows = (
        db.execute(
            select(DocumentSummary)
            .where(
                DocumentSummary.document_id == doc.id,
                DocumentSummary.user_id == current_user.id,
            )
            .order_by(asc(DocumentSummary.created_at))
        )
        .scalars()
        .all()
    )
    return [
        SummaryResponse(
            id=r.id,
            document_id=r.document_id,
            summary_type=r.summary_type,  # type: ignore[arg-type]
            summary_text=r.summary_text,
            model_name=r.model_name,
            cached=True,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/{document_id}/summarize",
    response_model=SummaryResponse,
    dependencies=[Depends(enforce_ai_rate_limit)],
)
def summarize_document(
    document_id: uuid.UUID,
    payload: SummarizeRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    llm: LLMDep,
) -> SummaryResponse:
    """Generate (or return cached) short, detailed, or key-points summary via Ollama."""
    doc = db.execute(
        select(Document).where(Document.id == document_id, Document.user_id == current_user.id)
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    if doc.status != "ready":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document must finish processing before it can be summarized.",
        )

    existing = db.execute(
        select(DocumentSummary).where(
            DocumentSummary.document_id == doc.id,
            DocumentSummary.user_id == current_user.id,
            DocumentSummary.summary_type == payload.summary_type,
        )
    ).scalar_one_or_none()

    if existing is not None and not payload.force_refresh:
        return SummaryResponse(
            id=existing.id,
            document_id=existing.document_id,
            summary_type=existing.summary_type,  # type: ignore[arg-type]
            summary_text=existing.summary_text,
            model_name=existing.model_name,
            cached=True,
            created_at=existing.created_at,
        )

    chunks = (
        db.execute(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == doc.id, DocumentChunk.user_id == current_user.id)
            .order_by(asc(DocumentChunk.chunk_index))
        )
        .scalars()
        .all()
    )
    if not chunks:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document has no extracted text chunks to summarize.",
        )

    joined_text = "\n\n".join(f"[Page {c.page_number}]\n{c.content}" for c in chunks)
    messages = build_summary_messages(
        filename=doc.original_filename,
        document_text=joined_text,
        summary_type=payload.summary_type,
        max_input_chars=settings.summary_max_input_chars,
    )

    try:
        result = llm.chat(messages, temperature=0.1, max_tokens=650)
    except LLMServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=exc.message,
        ) from exc

    if existing is not None:
        existing.summary_text = result.content
        existing.model_name = result.model_name
        db.commit()
        db.refresh(existing)
        row = existing
    else:
        row = DocumentSummary(
            document_id=doc.id,
            user_id=current_user.id,
            summary_type=payload.summary_type,
            summary_text=result.content,
            model_name=result.model_name,
        )
        db.add(row)
        db.commit()
        db.refresh(row)

    return SummaryResponse(
        id=row.id,
        document_id=row.document_id,
        summary_type=row.summary_type,  # type: ignore[arg-type]
        summary_text=row.summary_text,
        model_name=row.model_name,
        cached=False,
        created_at=row.created_at,
    )
