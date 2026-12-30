"""Authenticated semantic, keyword, and hybrid (RRF) search endpoint."""

from __future__ import annotations

import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUserDep, DbSessionDep, SettingsDep, enforce_ai_rate_limit
from app.models.document import Document
from app.schemas.search import SearchRequest, SearchResponse, SearchResultItem
from app.services.embeddings import EmbeddingError, EmbeddingProvider, get_embedding_service
from app.services.retrieval import hybrid_search

router = APIRouter(prefix="/search", tags=["Search"])


def get_embedder_dep(settings: SettingsDep) -> EmbeddingProvider:
    return get_embedding_service(settings)


EmbedderDep = Annotated[EmbeddingProvider, Depends(get_embedder_dep)]


def verify_owned_document_ids(
    *,
    db: Session,
    user_id: uuid.UUID,
    document_ids: list[uuid.UUID] | None,
) -> list[uuid.UUID] | None:
    """Verify every requested `document_id` belongs to `user_id` (prevents IDOR filtering)."""
    if not document_ids:
        return None
    unique_ids = list(dict.fromkeys(document_ids))
    owned = (
        db.execute(
            select(Document.id).where(
                Document.user_id == user_id,
                Document.id.in_(unique_ids),
            )
        )
        .scalars()
        .all()
    )
    if len(owned) != len(unique_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more requested documents were not found.",
        )
    return unique_ids


@router.post(
    "",
    response_model=SearchResponse,
    dependencies=[Depends(enforce_ai_rate_limit)],
)
def search_documents(
    payload: SearchRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    embedder: EmbedderDep,
) -> SearchResponse:
    """Run tenant-scoped dense, sparse, or RRF-fused hybrid search over ready documents."""
    scoped_ids = verify_owned_document_ids(
        db=db,
        user_id=current_user.id,
        document_ids=payload.document_ids,
    )

    start = time.perf_counter()
    try:
        hits = hybrid_search(
            db=db,
            user_id=current_user.id,
            query=payload.query,
            mode=payload.mode,
            top_k=payload.top_k,
            settings=settings,
            embedder=embedder,
            document_ids=scoped_ids,
        )
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Embedding service unavailable: {exc}",
        ) from exc

    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    return SearchResponse(
        query=payload.query,
        mode=payload.mode,
        total_results=len(hits),
        rrf_k=settings.rrf_k,
        latency_ms=latency_ms,
        results=[
            SearchResultItem(
                chunk_id=h.chunk_id,
                document_id=h.document_id,
                original_filename=h.original_filename,
                page_number=h.page_number,
                chunk_index=h.chunk_index,
                content=h.content,
                snippet=h.snippet,
                score=h.score,
                dense_rank=h.dense_rank,
                dense_similarity=h.dense_similarity,
                sparse_rank=h.sparse_rank,
                sparse_score=h.sparse_score,
                match_sources=h.match_sources,
            )
            for h in hits
        ],
    )
