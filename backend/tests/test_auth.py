"""Comprehensive tests for Argon2id hashing, JWT, refresh rotation, auth flows & rate limits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.rate_limit import get_rate_limiter
from app.core.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.models.user import RefreshToken, User


def _register_user(
    client: TestClient,
    *,
    email: str = "alice@example.com",
    full_name: str = "Alice Engineer",
    password: str = "StrongPass123",
):
    return client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": full_name, "password": password},
    )


def test_argon2id_hashing_and_salting() -> None:
    h1 = hash_password("MySecurePass9")
    h2 = hash_password("MySecurePass9")
    assert h1.startswith("$argon2id$")
    assert h1 != h2  # Random salt per hash
    assert verify_password("MySecurePass9", h1) is True
    assert verify_password("WrongPass9", h1) is False


def test_jwt_validation_rejects_tampered_and_wrong_type(test_settings: Settings) -> None:
    token, expires_in = create_access_token(
        subject="11111111-1111-1111-1111-111111111111", settings=test_settings
    )
    assert expires_in == test_settings.jwt_access_token_expire_minutes * 60
    decoded = decode_access_token(token, test_settings)
    assert decoded["sub"] == "11111111-1111-1111-1111-111111111111"

    wrong_secret = jwt.encode(
        decoded, "another-secret-key-that-is-not-matching-1234567890", algorithm="HS256"
    )
    with pytest.raises(TokenError):
        decode_access_token(wrong_secret, test_settings)

    wrong_type_token, _ = create_access_token(
        subject="11111111-1111-1111-1111-111111111111",
        settings=test_settings,
        extra_claims={"type": "refresh"},
    )
    with pytest.raises(TokenError):
        decode_access_token(wrong_type_token, test_settings)


def test_production_config_rejects_weak_secret_and_insecure_cookie() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(_env_file=None, app_env="production", cookie_secure=True)
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(_env_file=None, app_env="production", jwt_secret_key="short", cookie_secure=True)
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(
            _env_file=None,
            app_env="production",
            jwt_secret_key="x" * 48,
            cookie_secure=False,
        )


def test_register_login_me_and_cookie_security(
    client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    reg = _register_user(client, email="  Alice@Example.COM  ")
    assert reg.status_code == 201
    body = reg.json()
    assert body["user"]["email"] == "alice@example.com"
    assert "password_hash" not in body["user"]
    assert "refresh_token" not in body

    # Refresh token must arrive in HttpOnly cookie, and only SHA-256 hash is stored in DB.
    cookie_header = reg.headers.get("set-cookie", "").lower()
    assert test_settings.refresh_cookie_name in cookie_header
    assert "httponly" in cookie_header
    raw_cookie = client.cookies.get(test_settings.refresh_cookie_name)
    assert raw_cookie is not None
    stored_token = db_session.execute(select(RefreshToken)).scalar_one()
    assert stored_token.token_hash == hash_refresh_token(raw_cookie)
    assert stored_token.token_hash != raw_cookie

    # Duplicate email rejected (case-insensitive).
    dup = _register_user(client, email="alice@example.com")
    assert dup.status_code == 409

    # /me returns exact authenticated user.
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "alice@example.com"

    # Login with wrong password returns generic 401.
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "IncorrectPassword1"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error"]["message"] == "Invalid email or password."

    # Login with unknown email returns identical generic 401 message.
    unknown_login = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "IncorrectPassword1"},
    )
    assert unknown_login.status_code == 401
    assert unknown_login.json()["error"]["message"] == "Invalid email or password."


def test_weak_password_rejected_with_422(client: TestClient) -> None:
    resp = _register_user(client, password="onlyletters")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_refresh_rotation_and_reuse_attack_revokes_all_sessions(
    client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    reg = _register_user(client)
    assert reg.status_code == 201
    old_cookie = client.cookies.get(test_settings.refresh_cookie_name)
    assert old_cookie is not None

    # First refresh succeeds and rotates the token.
    ref1 = client.post("/api/v1/auth/refresh")
    assert ref1.status_code == 200
    new_cookie = client.cookies.get(test_settings.refresh_cookie_name)
    assert new_cookie is not None
    assert new_cookie != old_cookie

    # Replaying the old (already rotated) refresh token triggers theft detection.
    client.cookies.set(test_settings.refresh_cookie_name, old_cookie)
    replayed = client.post("/api/v1/auth/refresh")
    assert replayed.status_code == 401

    # Even the legitimate new token must now be revoked.
    client.cookies.set(test_settings.refresh_cookie_name, new_cookie)
    after_theft = client.post("/api/v1/auth/refresh")
    assert after_theft.status_code == 401

    active_tokens = db_session.execute(
        select(RefreshToken).where(RefreshToken.revoked_at.is_(None))
    ).scalars().all()
    assert active_tokens == []


def test_expired_refresh_token_and_logout(
    client: TestClient, db_session: Session, test_settings: Settings
) -> None:
    _register_user(client)
    token_row = db_session.execute(select(RefreshToken)).scalar_one()
    token_row.expires_at = datetime.now(UTC) - timedelta(minutes=5)
    db_session.commit()

    resp = client.post("/api/v1/auth/refresh")
    assert resp.status_code == 401

    # Re-login and logout revokes active refresh cookie.
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "StrongPass123"},
    )
    assert login.status_code == 200
    old_cookie = client.cookies.get(test_settings.refresh_cookie_name)
    out = client.post("/api/v1/auth/logout")
    assert out.status_code == 200

    client.cookies.set(test_settings.refresh_cookie_name, old_cookie or "")
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_me_requires_valid_bearer_token_and_isolates_users(
    client: TestClient, db_session: Session
) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401
    bad_me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer invalid.jwt.here"},
    )
    assert bad_me.status_code == 401

    alice = _register_user(client, email="alice@example.com").json()
    bob = _register_user(client, email="bob@example.com").json()
    assert alice["user"]["id"] != bob["user"]["id"]

    me_alice = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {alice['access_token']}"}
    ).json()
    me_bob = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {bob['access_token']}"}
    ).json()
    assert me_alice["email"] == "alice@example.com"
    assert me_bob["email"] == "bob@example.com"

    # Deactivating Alice immediately blocks her existing JWT.
    alice_row = db_session.execute(
        select(User).where(User.email == "alice@example.com")
    ).scalar_one()
    alice_row.is_active = False
    db_session.commit()
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {alice['access_token']}"}
        ).status_code
        == 401
    )


def test_auth_rate_limiting_returns_429(client: TestClient, test_settings: Settings) -> None:
    test_settings.auth_rate_limit_requests = 3
    get_rate_limiter(test_settings).reset_memory()

    for _ in range(3):
        r = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "Password1"},
        )
        assert r.status_code == 401

    limited = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "Password1"},
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers
