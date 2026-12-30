"""Typed environment configuration for DocuMind AI."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_SECRET_MARKERS = (
    "replace-with",
    "change-me",
    "secret",
    "dev-only",
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional `.env` file."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "DocuMind AI"
    app_env: Literal["development", "testing", "staging", "production"] = "development"
    app_version: str = "0.1.0"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Explicit comma-separated CORS allowlist.
    backend_cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database & Redis
    database_url: str = "postgresql+psycopg://documind:documind_dev_pw@127.0.0.1:5432/documind"
    redis_url: str = "redis://127.0.0.1:6379/0"
    health_check_timeout_seconds: float = Field(default=2.0, gt=0.1, le=10.0)

    # Authentication & JWT
    jwt_secret_key: str = "dev-only-insecure-placeholder-key-do-not-use-in-production-32b"
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    jwt_refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    refresh_cookie_name: str = "documind_refresh_token"
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # Rate limiting (per IP per route group)
    auth_rate_limit_requests: int = Field(default=20, ge=1, le=1000)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    ai_rate_limit_requests: int = Field(default=30, ge=1, le=1000)
    ai_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)

    # Storage & PDF uploads
    storage_backend: Literal["local"] = "local"
    local_storage_path: str = "./storage/uploads"
    max_upload_size_mb: int = Field(default=25, ge=1, le=200)
    max_files_per_upload: int = Field(default=10, ge=1, le=50)

    # Async processing (Celery + PyMuPDF chunking)
    celery_max_retries: int = Field(default=3, ge=0, le=10)
    chunk_target_chars: int = Field(default=1200, ge=200, le=8000)
    chunk_overlap_chars: int = Field(default=200, ge=0, le=1000)
    min_extracted_chars_per_doc: int = Field(default=20, ge=1, le=500)

    # Local Ollama service configuration
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_num_ctx: int = Field(default=2048, ge=512, le=32768)
    ollama_keep_alive: str = "30m"
    ollama_health_timeout_seconds: float = Field(default=2.0, gt=0.1, le=10.0)
    ollama_generate_timeout_seconds: float = Field(default=120.0, gt=1.0, le=300.0)
    ollama_max_retries: int = Field(default=1, ge=0, le=5)

    # RAG & Summarization configuration
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_history_turns: int = Field(default=4, ge=0, le=20)
    rag_min_dense_similarity: float = Field(default=0.30, ge=0.0, le=1.0)
    rag_max_context_chars: int = Field(default=4500, ge=1000, le=32000)
    summary_max_input_chars: int = Field(default=6000, ge=1000, le=40000)

    # Embedding model configuration (384-dim CPU model, keeps GPU VRAM free for Ollama)
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dimensions: int = Field(default=384, ge=64, le=4096)
    embedding_batch_size: int = Field(default=32, ge=1, le=256)
    hf_home: str | None = None

    # Hybrid search (Reciprocal Rank Fusion) parameters
    rrf_k: int = Field(default=60, ge=1, le=500)
    rrf_dense_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    rrf_sparse_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    search_candidate_pool: int = Field(default=30, ge=5, le=200)

    @field_validator("api_v1_prefix")
    @classmethod
    def normalize_prefix(cls, value: str) -> str:
        cleaned = "/" + value.strip("/")
        return cleaned if cleaned != "/" else ""

    @field_validator("ollama_base_url")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @model_validator(mode="after")
    def enforce_production_security(self) -> Settings:
        if self.app_env in ("staging", "production"):
            lowered = self.jwt_secret_key.lower()
            if len(self.jwt_secret_key) < 32 or any(m in lowered for m in _INSECURE_SECRET_MARKERS):
                raise ValueError(
                    "JWT_SECRET_KEY must be a strong random secret (>=32 chars) in staging/prod."
                )
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be True in staging/production.")
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse explicit CORS origins; drops empty entries and whitespace."""
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance for dependency injection."""
    return Settings()
