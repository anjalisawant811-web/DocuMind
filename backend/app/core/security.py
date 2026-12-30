"""Password hashing (Argon2id), JWT access tokens, and opaque refresh token helpers."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from jwt import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import Settings

_password_hasher = PasswordHash.recommended()  # Argon2id with safe modern parameters


class TokenError(Exception):
    """Raised when an access token is missing, malformed, expired, or wrong type."""


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id with a unique random salt."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash in constant time."""
    try:
        return _password_hasher.verify(plain_password, password_hash)
    except Exception:
        return False


def create_access_token(
    *,
    subject: str,
    settings: Settings,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, int]:
    """Create a short-lived signed JWT access token and return `(token, expires_in_seconds)`."""
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=settings.jwt_access_token_expire_minutes)
    exp = now + expires_delta

    payload: dict[str, Any] = {
        "sub": subject,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)

    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    """Decode and strictly verify a JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat", "type", "jti"]},
        )
    except InvalidTokenError as exc:
        raise TokenError("Invalid or expired access token.") from exc

    if payload.get("type") != "access":
        raise TokenError("Invalid token type.")

    try:
        uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise TokenError("Invalid token subject.") from exc

    return payload


def generate_refresh_token() -> tuple[str, str]:
    """Generate a high-entropy opaque refresh token and its SHA-256 hash for DB storage."""
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh_token(raw)


def hash_refresh_token(raw_token: str) -> str:
    """Hash a raw opaque refresh token with SHA-256 (never store raw tokens in DB)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
