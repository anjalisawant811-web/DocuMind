"""Pydantic v2 schemas for semantic, keyword, and hybrid (RRF) search."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class SearchRequest(BaseModel):
    """Tenant-scoped hybrid search request."""

    query: str = Field(min_length=2, max_length=1000)
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    document_ids: list[uuid.UUID] | None = Field(default=None, max_length=50)
    top_k: int = Field(default=8, ge=1, le=30)

    @field_validator("query")
    @classmethod
    def strip_query(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("Search query must contain at least 2 non-space characters.")
        return cleaned


class SearchResultItem(BaseModel):
    """Single ranked chunk hit with page provenance and transparent fusion scores."""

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
    match_sources: list[Literal["dense", "sparse"]] = Field(default_factory=list)


class SearchResponse(BaseModel):
    """Search response including mode, latency, and fused results."""

    query: str
    mode: Literal["hybrid", "semantic", "keyword"]
    total_results: int
    rrf_k: int
    latency_ms: float
    results: list[SearchResultItem]
