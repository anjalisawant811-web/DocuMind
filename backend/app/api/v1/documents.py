"""Authenticated document management endpoints: upload, list, detail, preview, delete."""

from __future__ import annotations

import logging
import uuid
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUserDep, DbSessionDep, SettingsDep, StorageDep
from app.models.document import Document, DocumentChunk, ProcessingJob
from app.schemas.document import (
    DocumentChunkListResponse,
    DocumentChunkResponse,
    DocumentListResponse,
    DocumentResponse,
    DocumentStatusResponse,
    DocumentUploadBatchResponse,
    DocumentUploadItemResult,
    ProcessingJobSummary,
)
from app.services.pdf_validation import PdfValidationError, validate_pdf_upload
from app.services.storage import StorageError, build_storage_key
from app.workers.tasks import enqueue_document_processing

logger = logging.getLogger("documind.documents")

router = APIRouter(prefix="/documents", tags=["Documents"])


def _escape_like(term: str) -> str:
    """Escape SQL LIKE wildcard characters so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_document_response(doc: Document, latest_job: ProcessingJob | None) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        original_filename=doc.original_filename,
        content_hash=doc.content_hash,
        file_size_bytes=doc.file_size_bytes,
        page_count=doc.page_count,
        status=doc.status,
        error_code=doc.error_code,
        error_message=doc.error_message,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        latest_job=ProcessingJobSummary.model_validate(latest_job) if latest_job else None,
    )


def _get_owned_document(
    *, db: DbSessionDep, document_id: uuid.UUID, user_id: uuid.UUID
) -> Document:
    """Fetch a document strictly scoped to `user_id`; returns 404 to prevent IDOR enumeration."""
    doc = db.execute(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return doc


@router.post("", response_model=DocumentUploadBatchResponse, status_code=status.HTTP_201_CREATED)
async def upload_documents(
    response: Response,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageDep,
    files: list[UploadFile] = File(...),  # noqa: B008
) -> DocumentUploadBatchResponse:
    """Validate, deduplicate (per-user SHA-256), and persist one or more uploaded PDFs."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide at least one PDF file.",
        )
    if len(files) > settings.max_files_per_upload:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can upload at most {settings.max_files_per_upload} files per request.",
        )

    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    results: list[DocumentUploadItemResult] = []
    accepted = 0
    duplicates = 0
    rejected = 0

    for upload in files:
        raw_name = upload.filename or "unnamed"
        try:
            # Bounded read prevents attackers from exhausting RAM with huge streams.
            data = await upload.read(max_bytes + 1)
            validated = validate_pdf_upload(
                filename=upload.filename,
                content_type=upload.content_type,
                data=data,
                max_size_bytes=max_bytes,
            )
        except PdfValidationError as exc:
            rejected += 1
            results.append(
                DocumentUploadItemResult(
                    filename=raw_name,
                    outcome="rejected",
                    error_code=exc.code,
                    error_message=exc.message,
                )
            )
            continue
        finally:
            await upload.close()

        existing = db.execute(
            select(Document).where(
                Document.user_id == current_user.id,
                Document.content_hash == validated.content_hash,
            )
        ).scalar_one_or_none()
        if existing is not None:
            duplicates += 1
            results.append(
                DocumentUploadItemResult(
                    filename=validated.original_filename,
                    outcome="duplicate",
                    document=_to_document_response(existing, None),
                    error_code="DUPLICATE_DOCUMENT",
                    error_message="This exact PDF has already been uploaded to your library.",
                )
            )
            continue

        doc_id = uuid.uuid4()
        storage_key = build_storage_key(current_user.id, doc_id)

        try:
            storage.save(storage_key, validated.data)
        except StorageError as exc:
            logger.error(
                "document_storage_write_failed",
                extra={"user_id": str(current_user.id), "error": str(exc)},
            )
            rejected += 1
            results.append(
                DocumentUploadItemResult(
                    filename=validated.original_filename,
                    outcome="rejected",
                    error_code="STORAGE_ERROR",
                    error_message="Unable to save uploaded file. Please try again.",
                )
            )
            continue

        doc = Document(
            id=doc_id,
            user_id=current_user.id,
            original_filename=validated.original_filename,
            storage_key=storage_key,
            content_hash=validated.content_hash,
            file_size_bytes=validated.file_size_bytes,
            page_count=0,
            status="pending",
        )
        job = ProcessingJob(
            document_id=doc_id,
            user_id=current_user.id,
            status="pending",
            progress_percent=0,
            current_step="queued",
        )
        db.add(doc)
        db.add(job)
        try:
            db.commit()
            db.refresh(doc)
            db.refresh(job)
        except IntegrityError:
            db.rollback()
            storage.delete(storage_key)
            duplicates += 1
            results.append(
                DocumentUploadItemResult(
                    filename=validated.original_filename,
                    outcome="duplicate",
                    error_code="DUPLICATE_DOCUMENT",
                    error_message="This exact PDF has already been uploaded to your library.",
                )
            )
            continue
        except Exception:
            db.rollback()
            storage.delete(storage_key)
            raise

        task_id = enqueue_document_processing(
            document_id=doc.id,
            job_id=job.id,
            user_id=current_user.id,
        )
        if task_id:
            job.celery_task_id = task_id
            db.commit()
            db.refresh(job)
        else:
            doc.error_code = "BROKER_UNAVAILABLE"
            doc.error_message = (
                "File saved, but background processing queue is currently unavailable. "
                "Use reprocess once Redis is running."
            )
            job.error_message = doc.error_message
            db.commit()
            db.refresh(doc)
            db.refresh(job)

        accepted += 1
        logger.info(
            "document_uploaded",
            extra={
                "user_id": str(current_user.id),
                "document_id": str(doc.id),
                "file_size_bytes": doc.file_size_bytes,
                "celery_task_id": task_id,
            },
        )
        results.append(
            DocumentUploadItemResult(
                filename=validated.original_filename,
                outcome="accepted",
                document=_to_document_response(doc, job),
            )
        )

    if accepted == 0:
        if duplicates > 0 and rejected == 0:
            response.status_code = status.HTTP_409_CONFLICT
        elif any(item.error_code == "FILE_TOO_LARGE" for item in results) and rejected == 1:
            response.status_code = status.HTTP_413_CONTENT_TOO_LARGE
        else:
            response.status_code = status.HTTP_400_BAD_REQUEST

    return DocumentUploadBatchResponse(
        accepted_count=accepted,
        duplicate_count=duplicates,
        rejected_count=rejected,
        results=results,
    )


@router.get("", response_model=DocumentListResponse)
def list_documents(
    current_user: CurrentUserDep,
    db: DbSessionDep,
    search: str | None = Query(default=None, max_length=200),
    doc_status: str | None = Query(default=None, alias="status", max_length=32),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> DocumentListResponse:
    """List only the authenticated user's documents with optional filename search and filter."""
    filters = [Document.user_id == current_user.id]
    if search and search.strip():
        escaped = _escape_like(search.strip())
        filters.append(Document.original_filename.ilike(f"%{escaped}%", escape="\\"))
    if doc_status and doc_status.strip():
        filters.append(Document.status == doc_status.strip().lower())

    total = db.execute(select(func.count()).select_from(Document).where(*filters)).scalar_one()
    docs = (
        db.execute(
            select(Document)
            .where(*filters)
            .order_by(desc(Document.created_at))
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )

    # Fetch latest job per document cleanly in one query (avoid N+1).
    job_map: dict[uuid.UUID, ProcessingJob] = {}
    if docs:
        doc_ids = [d.id for d in docs]
        jobs = (
            db.execute(
                select(ProcessingJob)
                .where(
                    ProcessingJob.user_id == current_user.id,
                    ProcessingJob.document_id.in_(doc_ids),
                )
                .order_by(desc(ProcessingJob.created_at))
            )
            .scalars()
            .all()
        )
        for job in jobs:
            job_map.setdefault(job.document_id, job)

    return DocumentListResponse(
        items=[_to_document_response(d, job_map.get(d.id)) for d in docs],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> DocumentResponse:
    """Return metadata and latest job progress for a single user-owned document."""
    doc = _get_owned_document(db=db, document_id=document_id, user_id=current_user.id)
    latest_job = db.execute(
        select(ProcessingJob)
        .where(ProcessingJob.document_id == doc.id, ProcessingJob.user_id == current_user.id)
        .order_by(desc(ProcessingJob.created_at))
        .limit(1)
    ).scalar_one_or_none()
    return _to_document_response(doc, latest_job)


@router.get("/{document_id}/content")
def get_document_content(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    storage: StorageDep,
) -> Response:
    """Stream raw PDF bytes with hardened preview headers (sandboxed CSP, private cache)."""
    doc = _get_owned_document(db=db, document_id=document_id, user_id=current_user.id)
    try:
        pdf_bytes = storage.read_bytes(doc.storage_key)
    except StorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored document file is unavailable.",
        ) from exc

    safe_ascii = doc.original_filename.encode("ascii", "replace").decode("ascii").replace('"', "_")
    encoded = quote(doc.original_filename, safe="")
    headers = {
        "Content-Disposition": f"inline; filename=\"{safe_ascii}\"; filename*=UTF-8''{encoded}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "SAMEORIGIN",
        "Content-Security-Policy": "sandbox",
    }
    return Response(content=pdf_bytes, media_type="application/pdf", headers=headers)


@router.get("/{document_id}/status", response_model=DocumentStatusResponse)
def get_document_status(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> DocumentStatusResponse:
    """Return live processing progress, page count, and extracted chunk count."""
    doc = _get_owned_document(db=db, document_id=document_id, user_id=current_user.id)
    latest_job = db.execute(
        select(ProcessingJob)
        .where(ProcessingJob.document_id == doc.id, ProcessingJob.user_id == current_user.id)
        .order_by(desc(ProcessingJob.created_at))
        .limit(1)
    ).scalar_one_or_none()
    chunk_count = db.execute(
        select(func.count())
        .select_from(DocumentChunk)
        .where(DocumentChunk.document_id == doc.id, DocumentChunk.user_id == current_user.id)
    ).scalar_one()
    return DocumentStatusResponse(
        document_id=doc.id,
        status=doc.status,
        page_count=doc.page_count,
        chunk_count=int(chunk_count),
        error_code=doc.error_code,
        error_message=doc.error_message,
        latest_job=ProcessingJobSummary.model_validate(latest_job) if latest_job else None,
    )


@router.post("/{document_id}/reprocess", response_model=DocumentStatusResponse)
def reprocess_document(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> DocumentStatusResponse:
    """Create a fresh processing job and re-enqueue a user-owned document."""
    doc = _get_owned_document(db=db, document_id=document_id, user_id=current_user.id)
    doc.status = "pending"
    doc.error_code = None
    doc.error_message = None

    job = ProcessingJob(
        document_id=doc.id,
        user_id=current_user.id,
        status="pending",
        progress_percent=0,
        current_step="queued",
    )
    db.add(job)
    db.commit()
    db.refresh(doc)
    db.refresh(job)

    task_id = enqueue_document_processing(
        document_id=doc.id,
        job_id=job.id,
        user_id=current_user.id,
    )
    if task_id:
        job.celery_task_id = task_id
    else:
        doc.error_code = "BROKER_UNAVAILABLE"
        doc.error_message = "Background queue is unavailable. Please ensure Redis is running."
        job.error_message = doc.error_message
    db.commit()
    db.refresh(doc)
    db.refresh(job)

    chunk_count = db.execute(
        select(func.count())
        .select_from(DocumentChunk)
        .where(DocumentChunk.document_id == doc.id, DocumentChunk.user_id == current_user.id)
    ).scalar_one()
    return DocumentStatusResponse(
        document_id=doc.id,
        status=doc.status,
        page_count=doc.page_count,
        chunk_count=int(chunk_count),
        error_code=doc.error_code,
        error_message=doc.error_message,
        latest_job=ProcessingJobSummary.model_validate(job),
    )


@router.get("/{document_id}/chunks", response_model=DocumentChunkListResponse)
def list_document_chunks(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    page_number: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> DocumentChunkListResponse:
    """List extracted text chunks with exact page attribution for a user-owned document."""
    doc = _get_owned_document(db=db, document_id=document_id, user_id=current_user.id)
    filters = [
        DocumentChunk.document_id == doc.id,
        DocumentChunk.user_id == current_user.id,
    ]
    if page_number is not None:
        filters.append(DocumentChunk.page_number == page_number)

    total = db.execute(select(func.count()).select_from(DocumentChunk).where(*filters)).scalar_one()
    rows = (
        db.execute(
            select(DocumentChunk)
            .where(*filters)
            .order_by(DocumentChunk.chunk_index.asc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    items = [
        DocumentChunkResponse(
            id=row.id,
            chunk_index=row.chunk_index,
            page_number=row.page_number,
            token_count=row.token_count,
            content=row.content,
            has_embedding=row.embedding is not None,
        )
        for row in rows
    ]
    return DocumentChunkListResponse(
        document_id=doc.id,
        items=items,
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    storage: StorageDep,
) -> Response:
    """Delete a user-owned document, cascading DB records and removing the stored PDF."""
    doc = _get_owned_document(db=db, document_id=document_id, user_id=current_user.id)
    storage_key = doc.storage_key

    db.delete(doc)
    db.commit()

    # Delete physical file after DB commit succeeds so failed commits never orphan DB rows.
    storage.delete(storage_key)
    logger.info(
        "document_deleted",
        extra={"user_id": str(current_user.id), "document_id": str(document_id)},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
