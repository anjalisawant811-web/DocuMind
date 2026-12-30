"""Background document ingestion pipeline: extract pages -> chunk -> persist."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from kombu.exceptions import KombuError
from redis.exceptions import RedisError
from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import get_session_factory
from app.models.document import Document, DocumentChunk, ProcessingJob
from app.services.chunker import chunk_pages
from app.services.embeddings import EmbeddingError, EmbeddingProvider, get_embedding_service
from app.services.pdf_extractor import PdfExtractionError, extract_pdf_pages
from app.services.storage import LocalStorageBackend, StorageBackend, StorageError
from app.workers.celery_app import celery_app

logger = logging.getLogger("documind.worker")


def _mark_failed(
    db: Session,
    doc: Document,
    job: ProcessingJob | None,
    *,
    error_code: str,
    error_message: str,
) -> None:
    now = datetime.now(UTC)
    doc.status = "failed"
    doc.error_code = error_code
    doc.error_message = error_message
    if job is not None:
        job.status = "failed"
        job.current_step = "failed"
        job.error_message = error_message
        job.completed_at = now
    db.commit()


def run_document_pipeline(
    *,
    db: Session,
    storage: StorageBackend,
    settings: Settings,
    document_id: uuid.UUID,
    job_id: uuid.UUID,
    user_id: uuid.UUID,
    retry_count: int = 0,
    embedder: EmbeddingProvider | None = None,
) -> dict[str, Any]:
    """Execute extraction, chunking, and batch embedding for one user-owned document.

    Separated from the Celery task wrapper so it can be thoroughly unit-tested
    without requiring a live broker process.
    """
    doc = db.get(Document, document_id)
    if doc is None or doc.user_id != user_id:
        logger.info(
            "document_deleted_before_processing",
            extra={"document_id": str(document_id), "user_id": str(user_id)},
        )
        return {"status": "skipped", "reason": "document_not_found"}

    job = db.get(ProcessingJob, job_id)
    now = datetime.now(UTC)

    # Stage 1: Extracting text page-by-page
    doc.status = "extracting"
    doc.error_code = None
    doc.error_message = None
    if job is not None:
        job.status = "extracting"
        job.progress_percent = 15
        job.current_step = "extracting_text"
        job.retry_count = retry_count
        job.started_at = job.started_at or now
        job.error_message = None
    db.commit()

    try:
        pdf_bytes = storage.read_bytes(doc.storage_key)
    except StorageError as exc:
        _mark_failed(
            db,
            doc,
            job,
            error_code="STORAGE_FILE_MISSING",
            error_message="Uploaded PDF file could not be loaded from storage.",
        )
        return {"status": "failed", "error_code": "STORAGE_FILE_MISSING", "detail": str(exc)}

    try:
        extracted = extract_pdf_pages(
            pdf_bytes,
            min_chars_per_doc=settings.min_extracted_chars_per_doc,
        )
    except PdfExtractionError as exc:
        _mark_failed(db, doc, job, error_code=exc.code, error_message=exc.message)
        logger.warning(
            "document_extraction_failed",
            extra={"document_id": str(document_id), "error_code": exc.code},
        )
        return {"status": "failed", "error_code": exc.code}

    # Stage 2: Chunking with page provenance
    doc.page_count = extracted.page_count
    doc.status = "chunking"
    if job is not None:
        job.status = "chunking"
        job.progress_percent = 45
        job.current_step = "chunking_pages"
    db.commit()

    chunks = chunk_pages(
        extracted.pages,
        target_chars=settings.chunk_target_chars,
        overlap_chars=settings.chunk_overlap_chars,
    )
    if not chunks:
        _mark_failed(
            db,
            doc,
            job,
            error_code="EMPTY_DOCUMENT_TEXT",
            error_message="No text chunks could be produced from this document.",
        )
        return {"status": "failed", "error_code": "EMPTY_DOCUMENT_TEXT"}

    # Stage 3: Generating real 384-dim dense embeddings on CPU
    doc.status = "embedding"
    if job is not None:
        job.status = "embedding"
        job.progress_percent = 70
        job.current_step = "generating_embeddings"
    db.commit()

    active_embedder = embedder or get_embedding_service(settings)
    try:
        vectors = active_embedder.embed_documents([c.content for c in chunks])
    except EmbeddingError as exc:
        _mark_failed(
            db,
            doc,
            job,
            error_code="EMBEDDING_ERROR",
            error_message=f"Could not generate vector embeddings: {exc}",
        )
        return {"status": "failed", "error_code": "EMBEDDING_ERROR"}

    if len(vectors) != len(chunks):
        _mark_failed(
            db,
            doc,
            job,
            error_code="EMBEDDING_COUNT_MISMATCH",
            error_message="Embedding count did not match extracted chunk count.",
        )
        return {"status": "failed", "error_code": "EMBEDDING_COUNT_MISMATCH"}

    # Replace any previous chunks atomically so retries/reprocessing never duplicate chunks.
    db.execute(
        delete(DocumentChunk).where(
            DocumentChunk.document_id == doc.id,
            DocumentChunk.user_id == doc.user_id,
        )
    )
    chunk_rows = [
        DocumentChunk(
            document_id=doc.id,
            user_id=doc.user_id,
            chunk_index=c.chunk_index,
            page_number=c.page_number,
            content=c.content,
            token_count=c.token_count,
            embedding=vec,
        )
        for c, vec in zip(chunks, vectors, strict=True)
    ]
    db.add_all(chunk_rows)

    completed_at = datetime.now(UTC)
    doc.status = "ready"
    doc.error_code = None
    doc.error_message = None
    if job is not None:
        job.status = "ready"
        job.progress_percent = 100
        job.current_step = "completed"
        job.completed_at = completed_at
    db.commit()

    logger.info(
        "document_indexed_ready",
        extra={
            "document_id": str(doc.id),
            "user_id": str(doc.user_id),
            "page_count": extracted.page_count,
            "chunk_count": len(chunks),
            "embedding_model": active_embedder.model_name,
        },
    )
    return {
        "status": "ready",
        "document_id": str(doc.id),
        "page_count": extracted.page_count,
        "chunk_count": len(chunks),
    }


@celery_app.task(bind=True, name="documind.process_document")
def process_document_task(
    self: Any,
    document_id: str,
    job_id: str,
    user_id: str,
) -> dict[str, Any]:
    """Celery task wrapper with exponential backoff retries on transient DB/IO failures."""
    settings = get_settings()
    configure_logging(settings.log_level)
    session_local = get_session_factory(settings.database_url)
    storage = LocalStorageBackend(settings.local_storage_path)

    doc_uuid = uuid.UUID(document_id)
    job_uuid = uuid.UUID(job_id)
    user_uuid = uuid.UUID(user_id)
    attempt = int(getattr(self.request, "retries", 0))

    with session_local() as db:
        try:
            job = db.get(ProcessingJob, job_uuid)
            if job is not None and not job.celery_task_id and getattr(self.request, "id", None):
                job.celery_task_id = str(self.request.id)
                db.commit()

            return run_document_pipeline(
                db=db,
                storage=storage,
                settings=settings,
                document_id=doc_uuid,
                job_id=job_uuid,
                user_id=user_uuid,
                retry_count=attempt,
            )
        except (SQLAlchemyError, OSError) as exc:
            db.rollback()
            if attempt < settings.celery_max_retries:
                countdown = (2**attempt) * 5
                logger.warning(
                    "document_task_retrying",
                    extra={
                        "document_id": document_id,
                        "attempt": attempt + 1,
                        "countdown_seconds": countdown,
                        "error": type(exc).__name__,
                    },
                )
                raise self.retry(
                    exc=exc,
                    countdown=countdown,
                    max_retries=settings.celery_max_retries,
                ) from exc

            doc = db.get(Document, doc_uuid)
            job = db.get(ProcessingJob, job_uuid)
            if doc is not None and doc.user_id == user_uuid:
                _mark_failed(
                    db,
                    doc,
                    job,
                    error_code="PROCESSING_ERROR",
                    error_message="Unexpected error while processing this document. Please retry.",
                )
            logger.exception("document_task_exhausted_retries", extra={"document_id": document_id})
            return {"status": "failed", "error_code": "PROCESSING_ERROR"}


def enqueue_document_processing(
    *,
    document_id: uuid.UUID,
    job_id: uuid.UUID,
    user_id: uuid.UUID,
) -> str | None:
    """Enqueue processing task on Redis/Celery; returns task ID or None if broker unreachable."""
    try:
        async_result = process_document_task.delay(str(document_id), str(job_id), str(user_id))
        return str(async_result.id)
    except (KombuError, RedisError, OSError) as exc:
        logger.error(
            "celery_enqueue_failed",
            extra={"document_id": str(document_id), "error": type(exc).__name__},
        )
        return None
