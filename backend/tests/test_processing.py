"""Tests for PyMuPDF extraction, scanned detection, chunking, pipeline, and status API."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document, DocumentChunk
from app.services.chunker import chunk_pages
from app.services.pdf_extractor import PdfExtractionError, extract_pdf_pages
from app.services.storage import LocalStorageBackend
from app.workers.tasks import run_document_pipeline


def _make_text_pdf(pages_text: list[str], *, password: str | None = None) -> bytes:
    doc = pymupdf.open()
    for text in pages_text:
        page = doc.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(50, 50, 550, 750), text, fontsize=11)
    if password:
        data = doc.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=password,
            user_pw=password,
        )
    else:
        data = doc.tobytes()
    doc.close()
    return data


def _make_scanned_image_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    # Create a tiny solid RGB image with zero embedded text layer.
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
    pix.clear_with(200)
    page.insert_image(pymupdf.Rect(50, 50, 300, 300), pixmap=pix)
    data = doc.tobytes()
    doc.close()
    return data


def _auth_headers(client: TestClient, email: str) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Pipeline Tester", "password": "StrongPassword1"},
    )
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_extract_multipage_pdf_and_preserve_page_provenance() -> None:
    p1 = "Page one discusses authentication with Argon2id password hashing. " * 20
    p2 = "Page two explains hybrid search using pgvector HNSW and PostgreSQL GIN indexes. " * 20
    pdf_bytes = _make_text_pdf([p1, p2])

    extracted = extract_pdf_pages(pdf_bytes)
    assert extracted.page_count == 2
    assert "Argon2id" in extracted.pages[0].text
    assert "HNSW" in extracted.pages[1].text

    chunks = chunk_pages(extracted.pages, target_chars=400, overlap_chars=80)
    assert len(chunks) >= 4
    p1_chunks = [c for c in chunks if c.page_number == 1]
    p2_chunks = [c for c in chunks if c.page_number == 2]
    assert p1_chunks and p2_chunks
    assert all("Argon2id" in c.content for c in p1_chunks)
    assert all("HNSW" in c.content for c in p2_chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_extract_detects_corrupted_encrypted_blank_and_scanned_pdfs() -> None:
    with pytest.raises(PdfExtractionError) as corrupt:
        extract_pdf_pages(b"%PDF-1.4\nGARBAGE_NOT_REAL_OBJECTS")
    assert corrupt.value.code == "CORRUPTED_PDF"

    encrypted = _make_text_pdf(["Secret confidential content here."], password="lockme")
    with pytest.raises(PdfExtractionError) as enc:
        extract_pdf_pages(encrypted)
    assert enc.value.code == "ENCRYPTED_PDF"

    blank = _make_text_pdf([""])
    with pytest.raises(PdfExtractionError) as empty:
        extract_pdf_pages(blank)
    assert empty.value.code == "EMPTY_DOCUMENT_TEXT"

    scanned = _make_scanned_image_pdf()
    with pytest.raises(PdfExtractionError) as scan:
        extract_pdf_pages(scanned)
    assert scan.value.code == "SCANNED_PDF_NO_TEXT"


class _FakeEmbedder:
    model_name = "fake-384"
    dimensions = 384

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0 if i == 0 else 0.0 for i in range(self.dimensions)] for _ in texts]

    def embed_query(self, query: str) -> list[float]:
        return [1.0 if i == 0 else 0.0 for i in range(self.dimensions)]


def test_pipeline_end_to_end_and_reprocess_idempotency(
    client: TestClient,
    db_session: Session,
    storage_backend: LocalStorageBackend,
    test_settings: Settings,
) -> None:
    alice = _auth_headers(client, "alice@example.com")
    bob = _auth_headers(client, "bob@example.com")

    pdf_bytes = _make_text_pdf(
        [
            "Architecture overview: FastAPI handles API requests cleanly.",
            "Vector retrieval combines dense embeddings with keyword ranking.",
        ]
    )
    up = client.post(
        "/api/v1/documents",
        headers=alice,
        files=[("files", ("guide.pdf", pdf_bytes, "application/pdf"))],
    )
    assert up.status_code == 201
    doc_dict = up.json()["results"][0]["document"]
    doc_id = uuid.UUID(doc_dict["id"])
    job_id = uuid.UUID(doc_dict["latest_job"]["id"])
    doc_row = db_session.get(Document, doc_id)
    assert doc_row is not None

    fake_embedder = _FakeEmbedder()

    # Execute pipeline directly (no live worker or HF download required for unit test).
    res1 = run_document_pipeline(
        db=db_session,
        storage=storage_backend,
        settings=test_settings,
        document_id=doc_id,
        job_id=job_id,
        user_id=doc_row.user_id,
        embedder=fake_embedder,
    )
    assert res1["status"] == "ready"
    assert res1["page_count"] == 2
    assert res1["chunk_count"] == 2

    # Running again replaces chunks atomically (no duplicates).
    res2 = run_document_pipeline(
        db=db_session,
        storage=storage_backend,
        settings=test_settings,
        document_id=doc_id,
        job_id=job_id,
        user_id=doc_row.user_id,
        embedder=fake_embedder,
    )
    assert res2["chunk_count"] == 2
    stored_chunks = db_session.execute(
        select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
    ).scalars().all()
    assert len(stored_chunks) == 2

    # /status and /chunks return honest state for Alice and 404 for Bob.
    st = client.get(f"/api/v1/documents/{doc_id}/status", headers=alice)
    assert st.status_code == 200
    assert st.json()["status"] == "ready"
    assert st.json()["chunk_count"] == 2
    assert st.json()["latest_job"]["progress_percent"] == 100
    assert st.json()["latest_job"]["current_step"] == "completed"

    chunks_api = client.get(f"/api/v1/documents/{doc_id}/chunks?page_number=2", headers=alice)
    assert chunks_api.status_code == 200
    assert chunks_api.json()["total"] == 1
    assert chunks_api.json()["items"][0]["has_embedding"] is True
    assert "keyword ranking" in chunks_api.json()["items"][0]["content"]

    assert client.get(f"/api/v1/documents/{doc_id}/status", headers=bob).status_code == 404
    assert client.get(f"/api/v1/documents/{doc_id}/chunks", headers=bob).status_code == 404
    assert client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=bob).status_code == 404

    # Reprocess resets state and creates a fresh job.
    reproc = client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=alice)
    assert reproc.status_code == 200
    assert reproc.json()["status"] == "pending"
    assert uuid.UUID(reproc.json()["latest_job"]["id"]) != job_id
    assert reproc.json()["latest_job"]["current_step"] == "queued"
    assert reproc.json()["latest_job"]["progress_percent"] == 0


def test_pipeline_skips_deleted_document_and_handles_broker_offline(
    client: TestClient,
    db_session: Session,
    storage_backend: LocalStorageBackend,
    test_settings: Settings,
) -> None:
    missing = run_document_pipeline(
        db=db_session,
        storage=storage_backend,
        settings=test_settings,
        document_id=uuid.uuid4(),
        job_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
    )
    assert missing["status"] == "skipped"

    alice = _auth_headers(client, "broker@example.com")
    pdf_bytes = _make_text_pdf(["Valid PDF uploaded while Redis broker is unavailable."])
    with patch("app.api.v1.documents.enqueue_document_processing", return_value=None):
        up = client.post(
            "/api/v1/documents",
            headers=alice,
            files=[("files", ("offline.pdf", pdf_bytes, "application/pdf"))],
        )
    assert up.status_code == 201
    doc = up.json()["results"][0]["document"]
    assert doc["status"] == "pending"
    assert doc["error_code"] == "BROKER_UNAVAILABLE"
