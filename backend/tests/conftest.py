"""Shared Pytest fixtures for backend API, DB, and authentication tests."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_storage_backend
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_rate_limiter
from app.db.session import get_db
from app.main import create_app
from app.models.conversation import (
    Conversation,
    ConversationDocument,
    Message,
    MessageCitation,
)
from app.models.document import Document, DocumentSummary, ProcessingJob
from app.models.user import RefreshToken, User
from app.services.storage import LocalStorageBackend


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        app_env="testing",
        log_level="WARNING",
        database_url="sqlite:///:memory:",
        redis_url="redis://127.0.0.1:6399/15",  # Unbound port -> tests deterministic fallback
        jwt_secret_key="test-secret-key-with-sufficient-entropy-for-unit-tests-only-12345",
        auth_rate_limit_requests=20,
        auth_rate_limit_window_seconds=60,
        local_storage_path=str(tmp_path / "uploads"),
        max_upload_size_mb=1,
        max_files_per_upload=5,
        backend_cors_origins="http://localhost:5173,http://127.0.0.1:5173",
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.1:latest",
    )


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Isolated in-memory SQLite session for auth/document/pipeline/RAG unit & API tests.

    PostgreSQL-specific `vector(384)` HNSW and `tsvector` GIN DDL are verified separately
    via Alembic against real PostgreSQL.
    """
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    User.__table__.create(bind=engine)
    RefreshToken.__table__.create(bind=engine)
    Document.__table__.create(bind=engine)
    ProcessingJob.__table__.create(bind=engine)
    DocumentSummary.__table__.create(bind=engine)
    Conversation.__table__.create(bind=engine)
    ConversationDocument.__table__.create(bind=engine)
    Message.__table__.create(bind=engine)
    MessageCitation.__table__.create(bind=engine)
    # SQLite lacks PostgreSQL's `to_tsvector(...)` generated column; mirror schema sans expr.
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE document_chunks (
                    id CHAR(32) PRIMARY KEY,
                    document_id CHAR(32) NOT NULL,
                    user_id CHAR(32) NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    page_number INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    token_count INTEGER NOT NULL DEFAULT 0,
                    embedding JSON,
                    search_tsv TEXT,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
    testing_session_local = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = testing_session_local()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def storage_backend(test_settings: Settings) -> LocalStorageBackend:
    return LocalStorageBackend(test_settings.local_storage_path)


@pytest.fixture()
def client(
    test_settings: Settings,
    db_session: Session,
    storage_backend: LocalStorageBackend,
) -> Generator[TestClient, None, None]:
    get_rate_limiter(test_settings).reset_memory()
    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_storage_backend] = lambda: storage_backend

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with (
        patch("app.api.v1.documents.enqueue_document_processing", return_value="mock-task-id"),
        TestClient(app) as test_client,
    ):
        yield test_client
