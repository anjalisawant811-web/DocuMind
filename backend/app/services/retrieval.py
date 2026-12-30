"""Hybrid retrieval combining pgvector cosine similarity and PostgreSQL FTS via RRF."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document, DocumentChunk
from app.services.embeddings import EmbeddingProvider

SearchMode = Literal["hybrid", "semantic", "keyword"]


@dataclass(frozen=True)
class RankedChunkCandidate:
    """Intermediate hit returned by either dense or sparse retrieval."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    original_filename: str
    page_number: int
    chunk_index: int
    content: str
    raw_score: float


@dataclass
class FusedSearchHit:
    """Final ranked search result with transparent per-retriever diagnostics."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    original_filename: str
    page_number: int
    chunk_index: int
    content: str
    snippet: str
    score: float
    dense_rank: int | None = None
    dense_similarity: float | None = None
    sparse_rank: int | None = None
    sparse_score: float | None = None
    match_sources: list[Literal["dense", "sparse"]] = field(default_factory=list)


def make_snippet(content: str, query: str, max_chars: int = 240) -> str:
    """Extract a readable snippet centered around the first matching query term."""
    clean = " ".join(content.split())
    if len(clean) <= max_chars:
        return clean

    lower_clean = clean.lower()
    terms = [t.lower() for t in query.split() if len(t) >= 3]
    best_pos = -1
    for term in terms:
        pos = lower_clean.find(term)
        if pos != -1 and (best_pos == -1 or pos < best_pos):
            best_pos = pos

    if best_pos == -1:
        return clean[: max_chars - 1].rstrip() + "…"

    start = max(0, best_pos - max_chars // 3)
    end = min(len(clean), start + max_chars)
    snippet = clean[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(clean):
        snippet = snippet.rstrip() + "…"
    return snippet


def reciprocal_rank_fusion(
    *,
    dense_hits: list[RankedChunkCandidate],
    sparse_hits: list[RankedChunkCandidate],
    query: str,
    k: int = 60,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0,
    top_k: int = 8,
) -> list[FusedSearchHit]:
    """Fuse dense and sparse rankings using Reciprocal Rank Fusion (RRF).

    Formula:
        RRF(d) = sum_r ( w_r / (k + rank_r(d)) )  where rank_r(d) is 1-indexed.
    """
    fused: dict[uuid.UUID, FusedSearchHit] = {}

    for rank_idx, cand in enumerate(dense_hits, start=1):
        contrib = dense_weight / (k + rank_idx)
        existing = fused.get(cand.chunk_id)
        if existing is None:
            fused[cand.chunk_id] = FusedSearchHit(
                chunk_id=cand.chunk_id,
                document_id=cand.document_id,
                original_filename=cand.original_filename,
                page_number=cand.page_number,
                chunk_index=cand.chunk_index,
                content=cand.content,
                snippet=make_snippet(cand.content, query),
                score=contrib,
                dense_rank=rank_idx,
                dense_similarity=round(cand.raw_score, 4),
                match_sources=["dense"],
            )
        else:
            existing.score += contrib
            existing.dense_rank = rank_idx
            existing.dense_similarity = round(cand.raw_score, 4)
            if "dense" not in existing.match_sources:
                existing.match_sources.append("dense")

    for rank_idx, cand in enumerate(sparse_hits, start=1):
        contrib = sparse_weight / (k + rank_idx)
        existing = fused.get(cand.chunk_id)
        if existing is None:
            fused[cand.chunk_id] = FusedSearchHit(
                chunk_id=cand.chunk_id,
                document_id=cand.document_id,
                original_filename=cand.original_filename,
                page_number=cand.page_number,
                chunk_index=cand.chunk_index,
                content=cand.content,
                snippet=make_snippet(cand.content, query),
                score=contrib,
                sparse_rank=rank_idx,
                sparse_score=round(cand.raw_score, 4),
                match_sources=["sparse"],
            )
        else:
            existing.score += contrib
            existing.sparse_rank = rank_idx
            existing.sparse_score = round(cand.raw_score, 4)
            if "sparse" not in existing.match_sources:
                existing.match_sources.append("sparse")

    ranked = sorted(
        fused.values(),
        key=lambda hit: (
            -hit.score,
            -(hit.dense_similarity or 0.0),
            -(hit.sparse_score or 0.0),
        ),
    )
    for hit in ranked:
        hit.score = round(hit.score, 6)
    return ranked[:top_k]


def dense_search_chunks(
    *,
    db: Session,
    user_id: uuid.UUID,
    query_embedding: list[float],
    limit: int,
    document_ids: list[uuid.UUID] | None = None,
) -> list[RankedChunkCandidate]:
    """Query pgvector cosine similarity strictly scoped to `user_id`."""
    distance_expr = DocumentChunk.embedding.cosine_distance(query_embedding)
    stmt = (
        select(
            DocumentChunk.id,
            DocumentChunk.document_id,
            Document.original_filename,
            DocumentChunk.page_number,
            DocumentChunk.chunk_index,
            DocumentChunk.content,
            (1.0 - distance_expr).label("similarity"),
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.user_id == user_id,
            Document.user_id == user_id,
            Document.status == "ready",
            DocumentChunk.embedding.is_not(None),
        )
    )
    if document_ids:
        stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))

    stmt = stmt.order_by(distance_expr.asc()).limit(limit)
    rows = db.execute(stmt).all()
    return [
        RankedChunkCandidate(
            chunk_id=row.id,
            document_id=row.document_id,
            original_filename=row.original_filename,
            page_number=row.page_number,
            chunk_index=row.chunk_index,
            content=row.content,
            raw_score=float(row.similarity),
        )
        for row in rows
    ]


def sparse_search_chunks(
    *,
    db: Session,
    user_id: uuid.UUID,
    query: str,
    limit: int,
    document_ids: list[uuid.UUID] | None = None,
) -> list[RankedChunkCandidate]:
    """Query PostgreSQL GIN full-text index (`ts_rank_cd`) strictly scoped to `user_id`."""
    ts_query = func.websearch_to_tsquery("english", query)
    rank_expr = func.ts_rank_cd(DocumentChunk.search_tsv, ts_query)
    stmt = (
        select(
            DocumentChunk.id,
            DocumentChunk.document_id,
            Document.original_filename,
            DocumentChunk.page_number,
            DocumentChunk.chunk_index,
            DocumentChunk.content,
            rank_expr.label("rank_score"),
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.user_id == user_id,
            Document.user_id == user_id,
            Document.status == "ready",
            DocumentChunk.search_tsv.op("@@")(ts_query),
        )
    )
    if document_ids:
        stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))

    stmt = stmt.order_by(rank_expr.desc()).limit(limit)
    rows = db.execute(stmt).all()
    return [
        RankedChunkCandidate(
            chunk_id=row.id,
            document_id=row.document_id,
            original_filename=row.original_filename,
            page_number=row.page_number,
            chunk_index=row.chunk_index,
            content=row.content,
            raw_score=float(row.rank_score),
        )
        for row in rows
    ]


def hybrid_search(
    *,
    db: Session,
    user_id: uuid.UUID,
    query: str,
    mode: SearchMode,
    top_k: int,
    settings: Settings,
    embedder: EmbeddingProvider,
    document_ids: list[uuid.UUID] | None = None,
) -> list[FusedSearchHit]:
    """Execute dense, sparse, or RRF-fused hybrid retrieval strictly scoped to `user_id`."""
    pool_limit = max(top_k, settings.search_candidate_pool)
    dense_hits: list[RankedChunkCandidate] = []
    sparse_hits: list[RankedChunkCandidate] = []

    if mode in ("hybrid", "semantic"):
        query_vec = embedder.embed_query(query)
        dense_hits = dense_search_chunks(
            db=db,
            user_id=user_id,
            query_embedding=query_vec,
            limit=pool_limit,
            document_ids=document_ids,
        )

    if mode in ("hybrid", "keyword"):
        sparse_hits = sparse_search_chunks(
            db=db,
            user_id=user_id,
            query=query,
            limit=pool_limit,
            document_ids=document_ids,
        )

    if mode == "semantic":
        return [
            FusedSearchHit(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                original_filename=c.original_filename,
                page_number=c.page_number,
                chunk_index=c.chunk_index,
                content=c.content,
                snippet=make_snippet(c.content, query),
                score=round(c.raw_score, 4),
                dense_rank=i,
                dense_similarity=round(c.raw_score, 4),
                match_sources=["dense"],
            )
            for i, c in enumerate(dense_hits[:top_k], start=1)
        ]

    if mode == "keyword":
        return [
            FusedSearchHit(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                original_filename=c.original_filename,
                page_number=c.page_number,
                chunk_index=c.chunk_index,
                content=c.content,
                snippet=make_snippet(c.content, query),
                score=round(c.raw_score, 4),
                sparse_rank=i,
                sparse_score=round(c.raw_score, 4),
                match_sources=["sparse"],
            )
            for i, c in enumerate(sparse_hits[:top_k], start=1)
        ]

    return reciprocal_rank_fusion(
        dense_hits=dense_hits,
        sparse_hits=sparse_hits,
        query=query,
        k=settings.rrf_k,
        dense_weight=settings.rrf_dense_weight,
        sparse_weight=settings.rrf_sparse_weight,
        top_k=top_k,
    )
