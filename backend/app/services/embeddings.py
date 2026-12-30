"""CPU-bound Sentence Transformers embedding service (lazy singleton loader)."""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Protocol

from app.core.config import Settings

logger = logging.getLogger("documind.embeddings")

# Recommended query instruction prefix for BAAI/bge-*-en-v1.5 asymmetric retrieval.
_BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class EmbeddingError(Exception):
    """Raised when the embedding model cannot be loaded or fails to encode text."""


class EmbeddingProvider(Protocol):
    """Minimal protocol allowing deterministic mocks in unit tests."""

    @property
    def model_name(self) -> str: ...
    @property
    def dimensions(self) -> int: ...
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, query: str) -> list[float]: ...


class SentenceTransformerEmbeddingService:
    """Thread-safe CPU singleton wrapper around `SentenceTransformer`."""

    def __init__(
        self,
        *,
        model_name: str,
        dimensions: int,
        batch_size: int = 32,
        hf_home: str | None = None,
    ) -> None:
        self._model_name = model_name
        self._dimensions = dimensions
        self._batch_size = batch_size
        self._hf_home = hf_home
        self._model: Any | None = None
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def _load_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model

            if self._hf_home:
                os.environ.setdefault("HF_HOME", self._hf_home)

            logger.info(
                "loading_embedding_model",
                extra={"model_name": self._model_name, "device": "cpu", "hf_home": self._hf_home},
            )
            try:
                from sentence_transformers import SentenceTransformer

                try:
                    model = SentenceTransformer(
                        self._model_name, device="cpu", local_files_only=True
                    )
                except OSError:
                    # Not yet cached locally; allow first-time download to HF_HOME.
                    model = SentenceTransformer(self._model_name, device="cpu")

                if hasattr(model, "get_embedding_dimension"):
                    actual_dim = model.get_embedding_dimension()
                else:
                    actual_dim = model.get_sentence_embedding_dimension()
                if actual_dim != self._dimensions:
                    raise EmbeddingError(
                        f"Model '{self._model_name}' outputs {actual_dim}-dim vectors, "
                        f"expected {self._dimensions}."
                    )
                self._model = model
                logger.info(
                    "embedding_model_loaded",
                    extra={"model_name": self._model_name, "dimensions": actual_dim},
                )
                return self._model
            except EmbeddingError:
                raise
            except Exception as exc:
                logger.exception(
                    "embedding_model_load_failed",
                    extra={"model_name": self._model_name, "error": type(exc).__name__},
                )
                raise EmbeddingError(
                    f"Unable to load embedding model '{self._model_name}': {type(exc).__name__}"
                ) from exc

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load_model()
        try:
            vectors = model.encode(
                texts,
                batch_size=self._batch_size,
                normalize_embeddings=True,
                show_progress_bar=False,
                convert_to_numpy=True,
            )
            return [[float(x) for x in row] for row in vectors]
        except Exception as exc:
            raise EmbeddingError(f"Failed to embed document chunks: {type(exc).__name__}") from exc

    def embed_query(self, query: str) -> list[float]:
        cleaned = query.strip()
        if not cleaned:
            raise EmbeddingError("Search query cannot be empty.")
        prefixed = (
            f"{_BGE_QUERY_PREFIX}{cleaned}" if "bge-" in self._model_name.lower() else cleaned
        )
        return self.embed_documents([prefixed])[0]


_service_lock = threading.Lock()
_service_cache: dict[tuple[str, int, str | None], SentenceTransformerEmbeddingService] = {}


def get_embedding_service(settings: Settings) -> SentenceTransformerEmbeddingService:
    """Return a cached CPU-bound embedding service instance for the active settings."""
    key = (settings.embedding_model, settings.embedding_dimensions, settings.hf_home)
    svc = _service_cache.get(key)
    if svc is not None:
        return svc
    with _service_lock:
        svc = _service_cache.get(key)
        if svc is None:
            svc = SentenceTransformerEmbeddingService(
                model_name=settings.embedding_model,
                dimensions=settings.embedding_dimensions,
                batch_size=settings.embedding_batch_size,
                hf_home=settings.hf_home,
            )
            _service_cache[key] = svc
    return svc
