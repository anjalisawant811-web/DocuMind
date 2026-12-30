"""Shared FastAPI dependencies for settings, DB sessions, auth, and rate limiting."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rate_limit import client_identifier, get_rate_limiter
from app.core.security import TokenError, decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.services.storage import LocalStorageBackend, StorageBackend

SettingsDep = Annotated[Settings, Depends(get_settings)]
DbSessionDep = Annotated[Session, Depends(get_db)]

_bearer_scheme = HTTPBearer(auto_error=False)


def get_storage_backend(settings: SettingsDep) -> StorageBackend:
    """Return the configured private document storage backend."""
    return LocalStorageBackend(settings.local_storage_path)


StorageDep = Annotated[StorageBackend, Depends(get_storage_backend)]


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    db: DbSessionDep,
    settings: SettingsDep,
) -> User:
    """Resolve and verify the currently authenticated active user from a Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials, settings)
        user_id = uuid.UUID(str(payload["sub"]))
    except (TokenError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def enforce_auth_rate_limit(request: Request, settings: SettingsDep) -> None:
    """Apply rate limiting to sensitive authentication endpoints."""
    limiter = get_rate_limiter(settings)
    allow_fallback = settings.app_env in ("development", "testing")
    limiter.enforce(
        key=client_identifier(request, "auth"),
        limit=settings.auth_rate_limit_requests,
        window_seconds=settings.auth_rate_limit_window_seconds,
        allow_memory_fallback=allow_fallback,
    )


def enforce_ai_rate_limit(
    request: Request,
    current_user: CurrentUserDep,
    settings: SettingsDep,
) -> None:
    """Apply per-user rate limiting to expensive search, RAG, and summarization endpoints."""
    limiter = get_rate_limiter(settings)
    allow_fallback = settings.app_env in ("development", "testing")
    limiter.enforce(
        key=f"ai:{current_user.id}",
        limit=settings.ai_rate_limit_requests,
        window_seconds=settings.ai_rate_limit_window_seconds,
        allow_memory_fallback=allow_fallback,
    )
