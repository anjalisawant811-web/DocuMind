"""Strict PDF upload validation, filename sanitization, and SHA-256 hashing."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import PureWindowsPath

ALLOWED_CONTENT_TYPES = frozenset(
    {
        "application/pdf",
        "application/x-pdf",
        "application/octet-stream",
        "",
    }
)
_PDF_MAGIC = b"%PDF-"
_SAFE_FILENAME_CHARS = re.compile(r"[^\w.\- ()]+")


class PdfValidationError(Exception):
    """Raised when an uploaded file fails security or format validation."""

    def __init__(self, *, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ValidatedPdf:
    """Validated upload metadata and bytes ready for storage and DB persistence."""

    original_filename: str
    content_hash: str
    file_size_bytes: int
    data: bytes


def sanitize_filename(raw_filename: str | None) -> str:
    """Strip directory paths, control characters, and unsafe characters from user filenames."""
    if not raw_filename:
        raise PdfValidationError(
            code="INVALID_FILENAME",
            message="Uploaded file must have a valid filename.",
        )
    # Handle both POSIX and Windows separators regardless of server OS.
    base = PureWindowsPath(raw_filename.replace("/", "\\")).name
    base = base.replace("\x00", "").strip()
    base = _SAFE_FILENAME_CHARS.sub("_", base).strip(". ")
    if not base:
        raise PdfValidationError(
            code="INVALID_FILENAME",
            message="Uploaded filename contains no valid characters.",
        )
    if len(base) > 255:
        stem = base[:251].rstrip(". ")
        base = f"{stem}.pdf" if not stem.lower().endswith(".pdf") else stem
    return base


def validate_pdf_upload(
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes,
    max_size_bytes: int,
) -> ValidatedPdf:
    """Validate uploaded PDF bytes, filename, MIME type, size limit, and magic header."""
    clean_name = sanitize_filename(filename)

    if not clean_name.lower().endswith(".pdf"):
        raise PdfValidationError(
            code="INVALID_EXTENSION",
            message=f"'{clean_name}' is not a PDF file. Only .pdf uploads are allowed.",
        )

    normalized_mime = (content_type or "").split(";", 1)[0].strip().lower()
    if normalized_mime not in ALLOWED_CONTENT_TYPES:
        raise PdfValidationError(
            code="INVALID_MIME_TYPE",
            message=f"Unsupported content type '{normalized_mime}'. Expected application/pdf.",
        )

    size = len(data)
    if size == 0:
        raise PdfValidationError(
            code="EMPTY_FILE",
            message=f"'{clean_name}' is empty (0 bytes).",
        )

    if size > max_size_bytes:
        max_mb = round(max_size_bytes / (1024 * 1024), 1)
        raise PdfValidationError(
            code="FILE_TOO_LARGE",
            message=f"'{clean_name}' exceeds the maximum allowed size of {max_mb} MB.",
            status_code=413,
        )

    # Check actual file magic bytes rather than trusting extension or client MIME header.
    if not data[:1024].lstrip().startswith(_PDF_MAGIC):
        raise PdfValidationError(
            code="INVALID_PDF_MAGIC",
            message=f"'{clean_name}' does not have a valid PDF file header.",
        )

    content_hash = hashlib.sha256(data).hexdigest()
    return ValidatedPdf(
        original_filename=clean_name,
        content_hash=content_hash,
        file_size_bytes=size,
        data=data,
    )
