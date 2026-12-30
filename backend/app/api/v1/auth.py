"""Authentication endpoints: register, login, refresh rotation, logout, and /me."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUserDep, DbSessionDep, SettingsDep, enforce_auth_rate_limit
from app.core.config import Settings
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.user import RefreshToken, User
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    UserResponse,
)

logger = logging.getLogger("documind.auth")

router = APIRouter(prefix="/auth", tags=["Authentication"])

# Pre-computed dummy Argon2id hash to mitigate timing differences on unknown emails.
_DUMMY_PASSWORD_HASH = hash_password("dummy-timing-equalizer-password-1")


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes (e.g. from SQLite tests) to timezone-aware UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.jwt_refresh_token_expire_days * 86400,
        path=f"{settings.api_v1_prefix}/auth",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=f"{settings.api_v1_prefix}/auth",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def _issue_tokens(
    *,
    user: User,
    db: DbSessionDep,
    response: Response,
    settings: Settings,
) -> AuthResponse:
    access_token, expires_in = create_access_token(subject=str(user.id), settings=settings)
    raw_refresh, refresh_hash = generate_refresh_token()
    expires_at = datetime.now(UTC) + timedelta(days=settings.jwt_refresh_token_expire_days)

    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=expires_at,
        )
    )
    db.commit()

    _set_refresh_cookie(response, raw_refresh, settings)
    return AuthResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def register(
    payload: RegisterRequest,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> AuthResponse:
    """Create a new user account with Argon2id password hashing and issue tokens."""
    existing = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    logger.info("user_registered", extra={"user_id": str(user.id)})
    return _issue_tokens(user=user, db=db, response=response, settings=settings)


@router.post(
    "/login",
    response_model=AuthResponse,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def login(
    payload: LoginRequest,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> AuthResponse:
    """Authenticate an existing user and issue a short-lived JWT + rotating refresh cookie."""
    user = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if user is None:
        # Equalize Argon2id work to reduce user-enumeration timing signals.
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not verify_password(payload.password, user.password_hash):
        logger.warning("login_failed", extra={"user_id": str(user.id)})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is inactive.",
        )

    logger.info("user_logged_in", extra={"user_id": str(user.id)})
    return _issue_tokens(user=user, db=db, response=response, settings=settings)


@router.post(
    "/refresh",
    response_model=AuthResponse,
    dependencies=[Depends(enforce_auth_rate_limit)],
)
def refresh_session(
    request: Request,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> AuthResponse:
    """Rotate a valid HttpOnly refresh token cookie and detect token reuse attacks."""
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token cookie is missing.",
        )

    token_hash = hash_refresh_token(raw_token)
    stored = db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    ).scalar_one_or_none()

    if stored is None:
        _clear_refresh_cookie(response, settings)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    now = datetime.now(UTC)
    if stored.revoked_at is not None:
        # Reuse of an already-rotated token indicates potential compromise: revoke all sessions.
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == stored.user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        db.commit()
        _clear_refresh_cookie(response, settings)
        logger.warning(
            "refresh_token_reuse_detected",
            extra={"user_id": str(stored.user_id)},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked. Please sign in again.",
        )

    if _as_utc(stored.expires_at) <= now:
        stored.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response, settings)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired. Please sign in again.",
        )

    user = db.get(User, stored.user_id)
    if user is None or not user.is_active:
        stored.revoked_at = now
        db.commit()
        _clear_refresh_cookie(response, settings)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
        )

    # Mark old refresh token revoked before issuing replacement (rotation).
    stored.revoked_at = now
    db.flush()
    return _issue_tokens(user=user, db=db, response=response, settings=settings)


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    db: DbSessionDep,
    settings: SettingsDep,
) -> MessageResponse:
    """Revoke the current refresh token (if present) and clear the HttpOnly cookie."""
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    if raw_token:
        token_hash = hash_refresh_token(raw_token)
        stored = db.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        ).scalar_one_or_none()
        if stored is not None and stored.revoked_at is None:
            stored.revoked_at = datetime.now(UTC)
            db.commit()

    _clear_refresh_cookie(response, settings)
    return MessageResponse(message="Signed out successfully.")


@router.get("/me", response_model=UserResponse)
def get_me(current_user: CurrentUserDep) -> UserResponse:
    """Return the authenticated user's profile."""
    return UserResponse.model_validate(current_user)
