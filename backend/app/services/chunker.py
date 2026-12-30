"""Deterministic page-preserving text chunker with configurable overlap."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.pdf_extractor import ExtractedPage


@dataclass(frozen=True)
class TextChunk:
    """Single text chunk retaining exact 1-indexed source page provenance."""

    chunk_index: int
    page_number: int
    content: str
    token_count: int


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimate (~1.3x whitespace words for English prose)."""
    words = len(text.split())
    return max(1, round(words * 1.3)) if words else 0


def _split_long_block(block: str, max_chars: int) -> list[str]:
    """Split a single paragraph/block larger than `max_chars` along sentence or word boundaries."""
    if len(block) <= max_chars:
        return [block]

    sentences = _SENTENCE_SPLIT.split(block)
    pieces: list[str] = []
    current = ""

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > max_chars:
            # Hard-wrap single huge sentence along word boundaries.
            if current:
                pieces.append(current)
                current = ""
            words = sentence.split()
            word_buf = ""
            for word in words:
                candidate = f"{word_buf} {word}".strip()
                if len(candidate) <= max_chars:
                    word_buf = candidate
                else:
                    if word_buf:
                        pieces.append(word_buf)
                    word_buf = word
            if word_buf:
                current = word_buf
            continue

        candidate = f"{current} {sentence}".strip() if current else sentence
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                pieces.append(current)
            current = sentence

    if current:
        pieces.append(current)
    return pieces


def _tail_overlap(text: str, overlap_chars: int) -> str:
    """Extract a clean word-aligned trailing overlap slice from the previous chunk."""
    if overlap_chars <= 0 or not text:
        return ""
    if len(text) <= overlap_chars:
        return text
    snippet = text[-overlap_chars:]
    space_idx = snippet.find(" ")
    if space_idx != -1 and space_idx < len(snippet) - 1:
        snippet = snippet[space_idx + 1 :]
    return snippet.strip()


def chunk_pages(
    pages: list[ExtractedPage],
    *,
    target_chars: int = 1200,
    overlap_chars: int = 200,
) -> list[TextChunk]:
    """Chunk extracted PDF pages while strictly preserving 1-indexed page numbers.

    Each chunk comes from a single page so every page-level citation points unambiguously
    to the exact page containing the text.
    """
    if target_chars < 100:
        raise ValueError("target_chars must be at least 100.")
    if overlap_chars < 0 or overlap_chars >= target_chars:
        raise ValueError("overlap_chars must satisfy 0 <= overlap_chars < target_chars.")

    chunks: list[TextChunk] = []
    chunk_index = 0

    for page in pages:
        if not page.text:
            continue

        paragraphs = [p.strip() for p in page.text.split("\n\n") if p.strip()]
        units: list[str] = []
        for para in paragraphs:
            units.extend(_split_long_block(para, target_chars))

        buffer = ""
        for unit in units:
            candidate = f"{buffer}\n\n{unit}".strip() if buffer else unit
            if len(candidate) <= target_chars:
                buffer = candidate
                continue

            if buffer:
                chunks.append(
                    TextChunk(
                        chunk_index=chunk_index,
                        page_number=page.page_number,
                        content=buffer,
                        token_count=estimate_tokens(buffer),
                    )
                )
                chunk_index += 1
                overlap = _tail_overlap(buffer, overlap_chars)
                with_overlap = f"{overlap}\n\n{unit}".strip() if overlap else unit
                buffer = with_overlap if len(with_overlap) <= target_chars else unit
            else:
                buffer = unit

        if buffer:
            chunks.append(
                TextChunk(
                    chunk_index=chunk_index,
                    page_number=page.page_number,
                    content=buffer,
                    token_count=estimate_tokens(buffer),
                )
            )
            chunk_index += 1

    return chunks
