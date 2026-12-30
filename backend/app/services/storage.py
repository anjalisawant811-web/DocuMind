"""Storage abstraction preventing path traversal and enabling local -> S3 swap."""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Protocol

logger = logging.getLogger("documind.storage")


class StorageError(Exception):
    """Raised on storage read/write failures or invalid keys."""


class StorageBackend(Protocol):
    """Interface for private document blob storage (local filesystem or AWS S3)."""

    def save(self, storage_key: str, data: bytes) -> None: ...
    def read_bytes(self, storage_key: str) -> bytes: ...
    def delete(self, storage_key: str) -> bool: ...
    def exists(self, storage_key: str) -> bool: ...
    def resolve_path(self, storage_key: str) -> Path: ...


def build_storage_key(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    """Generate a safe, non-enumerable server-controlled object key using UUIDs only."""
    return f"{user_id}/{document_id}.pdf"


class LocalStorageBackend:
    """Private filesystem storage restricted strictly to `base_dir`."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def resolve_path(self, storage_key: str) -> Path:
        if not storage_key or "\\" in storage_key or "\x00" in storage_key:
            raise StorageError("Invalid storage key.")
        candidate = (self.base_dir / storage_key).resolve()
        if not candidate.is_relative_to(self.base_dir) or candidate == self.base_dir:
            raise StorageError("Storage key escapes base directory.")
        return candidate

    def save(self, storage_key: str, data: bytes) -> None:
        target = self.resolve_path(storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)

        # Atomic write via temporary file in the same directory so readers never see partial PDFs.
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp_", suffix=".upload")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except OSError as exc:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise StorageError(f"Failed to persist file: {type(exc).__name__}") from exc

    def read_bytes(self, storage_key: str) -> bytes:
        target = self.resolve_path(storage_key)
        if not target.is_file():
            raise StorageError("Stored file not found.")
        return target.read_bytes()

    def exists(self, storage_key: str) -> bool:
        try:
            return self.resolve_path(storage_key).is_file()
        except StorageError:
            return False

    def delete(self, storage_key: str) -> bool:
        target = self.resolve_path(storage_key)
        if not target.exists():
            logger.warning("storage_file_missing_on_delete", extra={"storage_key": storage_key})
            return False
        try:
            target.unlink()
            # Remove empty per-user directory tidily if no files remain.
            parent = target.parent
            if parent != self.base_dir and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
            return True
        except OSError as exc:
            logger.error(
                "storage_delete_failed",
                extra={"storage_key": storage_key, "error": type(exc).__name__},
            )
            return False
