"""Page-aware PDF text extraction with empty, encrypted, corrupted, and scanned detection."""

from __future__ import annotations

import re
from dataclasses import dataclass

import pymupdf


class PdfExtractionError(Exception):
    """Structured extraction failure mapped to safe user-facing error codes."""

    def __init__(self, *, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True)
class ExtractedPage:
    """Normalized text extracted from a single 1-indexed PDF page."""

    page_number: int
    text: str
    char_count: int
    image_count: int


@dataclass(frozen=True)
class ExtractedDocument:
    """Complete extraction result for a PDF."""

    page_count: int
    total_chars: int
    total_images: int
    pages: list[ExtractedPage]


_MULTIPLE_SPACES = re.compile(r"[ \t\f\v]+")
_EXCESS_NEWLINES = re.compile(r"\n{3,}")


def clean_page_text(raw_text: str) -> str:
    """Normalize PDF text while keeping paragraph boundaries intact."""
    text = raw_text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_MULTIPLE_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    joined = "\n".join(lines)
    return _EXCESS_NEWLINES.sub("\n\n", joined).strip()


def extract_pdf_pages(
    pdf_bytes: bytes,
    *,
    min_chars_per_doc: int = 20,
) -> ExtractedDocument:
    """Extract normalized per-page text from raw PDF bytes using PyMuPDF.

    Distinguishes encrypted, corrupted, empty, and image-only scanned PDFs cleanly
    so zero-text documents are never silently marked ready.
    """
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise PdfExtractionError(
            code="CORRUPTED_PDF",
            message="The PDF file appears corrupted or unreadable.",
            retryable=False,
        ) from exc

    try:
        if doc.is_encrypted:
            raise PdfExtractionError(
                code="ENCRYPTED_PDF",
                message="Password-protected PDFs are not supported. Please upload an unlocked PDF.",
                retryable=False,
            )

        page_count = doc.page_count
        if page_count == 0:
            raise PdfExtractionError(
                code="EMPTY_PDF",
                message="The uploaded PDF contains zero pages.",
                retryable=False,
            )

        pages: list[ExtractedPage] = []
        total_chars = 0
        total_images = 0

        for idx in range(page_count):
            page = doc.load_page(idx)
            cleaned = clean_page_text(page.get_text("text"))
            image_count = len(page.get_images(full=False))
            char_count = len(cleaned)
            total_chars += char_count
            total_images += image_count
            pages.append(
                ExtractedPage(
                    page_number=idx + 1,  # 1-indexed for user-facing citations
                    text=cleaned,
                    char_count=char_count,
                    image_count=image_count,
                )
            )

        if total_chars < min_chars_per_doc:
            if total_images > 0:
                raise PdfExtractionError(
                    code="SCANNED_PDF_NO_TEXT",
                    message=(
                        "This appears to be a scanned image-only PDF with no selectable text. "
                        "OCR is not enabled in this local environment."
                    ),
                    retryable=False,
                )
            raise PdfExtractionError(
                code="EMPTY_DOCUMENT_TEXT",
                message="No readable text could be extracted from this document.",
                retryable=False,
            )

        return ExtractedDocument(
            page_count=page_count,
            total_chars=total_chars,
            total_images=total_images,
            pages=pages,
        )
    finally:
        doc.close()
