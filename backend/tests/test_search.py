"""Tests for Reciprocal Rank Fusion (RRF), snippets, search API, IDOR, and error paths."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.api.v1.search import get_embedder_dep
from app.services.embeddings import EmbeddingError
from app.services.retrieval import (
    FusedSearchHit,
    RankedChunkCandidate,
    make_snippet,
    reciprocal_rank_fusion,
)

SAMPLE_PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


def _auth_headers(client: TestClient, email: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Search Tester", "password": "StrongPassword1"},
    )
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _cand(cid: uuid.UUID, score: float, content: str, page: int = 1) -> RankedChunkCandidate:
    return RankedChunkCandidate(
        chunk_id=cid,
        document_id=uuid.uuid4(),
        original_filename="spec.pdf",
        page_number=page,
        chunk_index=0,
        content=content,
        raw_score=score,
    )


def test_reciprocal_rank_fusion_promotes_overlap_hits() -> None:
    c_both = uuid.uuid4()
    c_dense_only = uuid.uuid4()
    c_sparse_only = uuid.uuid4()

    # c_both is rank 2 in both lists: 1/62 + 1/62 = 0.032258 > 1/61 = 0.016393
    dense = [_cand(c_dense_only, 0.91, "dense only"), _cand(c_both, 0.85, "both match")]
    sparse = [_cand(c_sparse_only, 0.95, "sparse only"), _cand(c_both, 0.70, "both match")]

    hits = reciprocal_rank_fusion(
        dense_hits=dense,
        sparse_hits=sparse,
        query="both match",
        k=60,
        top_k=5,
    )
    assert hits[0].chunk_id == c_both
    assert hits[0].match_sources == ["dense", "sparse"]
    assert hits[0].dense_rank == 2
    assert hits[0].sparse_rank == 2
    assert hits[0].score == pytest.approx(2 / 62, abs=1e-6)
    assert {hits[1].chunk_id, hits[2].chunk_id} == {c_dense_only, c_sparse_only}


def test_make_snippet_centers_on_matching_term() -> None:
    text = ("Intro text. " * 25) + "Critical clause CVE-2024-3094 applies here. " + ("End. " * 25)
    snippet = make_snippet(text, "CVE-2024-3094", max_chars=120)
    assert "CVE-2024-3094" in snippet
    assert snippet.startswith("…")
    assert snippet.endswith("…")


def test_search_requires_auth_and_blocks_foreign_document_ids(client: TestClient) -> None:
    assert client.post("/api/v1/search", json={"query": "hello world"}).status_code == 401

    alice = _auth_headers(client, "alice@example.com")
    bob = _auth_headers(client, "bob@example.com")
    up = client.post(
        "/api/v1/documents",
        headers=alice,
        files=[("files", ("alice.pdf", SAMPLE_PDF, "application/pdf"))],
    )
    alice_doc_id = up.json()["results"][0]["document"]["id"]

    # Bob cannot scope search to Alice's document UUID (returns 404, no leak).
    resp = client.post(
        "/api/v1/search",
        headers=bob,
        json={"query": "architecture", "document_ids": [alice_doc_id]},
    )
    assert resp.status_code == 404


def test_search_returns_fused_results_and_503_when_embedder_fails(client: TestClient) -> None:
    alice = _auth_headers(client, "alice@example.com")
    fake_hit = FusedSearchHit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        original_filename="handbook.pdf",
        page_number=3,
        chunk_index=4,
        content="Section 4.2(b) defines early exit penalties clearly.",
        snippet="Section 4.2(b) defines early exit penalties clearly.",
        score=0.032258,
        dense_rank=2,
        dense_similarity=0.84,
        sparse_rank=2,
        sparse_score=0.45,
        match_sources=["dense", "sparse"],
    )

    class _DummyEmbedder:
        model_name = "dummy"
        dimensions = 384

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return []

        def embed_query(self, query: str) -> list[float]:
            return [0.0] * 384

    client.app.dependency_overrides[get_embedder_dep] = lambda: _DummyEmbedder()  # type: ignore[attr-defined]
    try:
        with patch("app.api.v1.search.hybrid_search", return_value=[fake_hit]):
            ok = client.post(
                "/api/v1/search",
                headers=alice,
                json={"query": "early exit penalty", "mode": "hybrid", "top_k": 5},
            )
        assert ok.status_code == 200
        body = ok.json()
        assert body["total_results"] == 1
        assert body["mode"] == "hybrid"
        assert body["results"][0]["page_number"] == 3
        assert body["results"][0]["match_sources"] == ["dense", "sparse"]

        with patch("app.api.v1.search.hybrid_search", side_effect=EmbeddingError("model offline")):
            err = client.post(
                "/api/v1/search",
                headers=alice,
                json={"query": "early exit penalty"},
            )
        assert err.status_code == 503
        assert "Embedding service unavailable" in err.json()["error"]["message"]
    finally:
        client.app.dependency_overrides.pop(get_embedder_dep, None)  # type: ignore[attr-defined]
