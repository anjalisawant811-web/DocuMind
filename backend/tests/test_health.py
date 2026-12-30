"""Tests for health probes, middleware headers, CORS, and uniform error envelopes."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.schemas.health import DependencyStatus


def test_root_endpoint(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "DocuMind AI"
    assert body["health"] == "/api/v1/health"


def test_liveness_probe_and_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": "trace-123"})
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["X-Request-ID"] == "trace-123"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_invalid_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/v1/health/live", headers={"X-Request-ID": "bad id\nheader"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] != "bad id\nheader"
    assert len(response.headers["X-Request-ID"]) == 36


def test_health_ok_when_all_dependencies_healthy(client: TestClient) -> None:
    mock_ollama = DependencyStatus(
        name="ollama",
        status="ok",
        latency_ms=12.4,
        detail="1 local model(s) available",
        models=["llama3.1:latest"],
    )
    mock_db = DependencyStatus(
        name="postgresql_pgvector",
        status="ok",
        latency_ms=3.1,
        detail="Connected (pgvector 0.8.0)",
    )
    mock_redis = DependencyStatus(
        name="redis_celery",
        status="ok",
        latency_ms=1.2,
        detail="Redis PING succeeded",
    )
    with (
        patch("app.api.v1.health.probe_ollama", new=AsyncMock(return_value=mock_ollama)),
        patch("app.api.v1.health.probe_database", return_value=mock_db),
        patch("app.api.v1.health.probe_redis", return_value=mock_redis),
    ):
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["request_id"] == response.headers["X-Request-ID"]
    assert data["configured_embedding_model"] == "BAAI/bge-small-en-v1.5"
    deps = {d["name"]: d for d in data["dependencies"]}
    assert deps["ollama"]["status"] == "ok"
    assert deps["ollama"]["models"] == ["llama3.1:latest"]
    assert deps["postgresql_pgvector"]["status"] == "ok"
    assert deps["redis_celery"]["status"] == "ok"


def test_health_degraded_when_any_dependency_unavailable(client: TestClient) -> None:
    mock_ollama = DependencyStatus(
        name="ollama",
        status="unavailable",
        latency_ms=5.0,
        detail="Unable to reach Ollama: ConnectError",
    )
    mock_db = DependencyStatus(
        name="postgresql_pgvector",
        status="ok",
        latency_ms=2.0,
        detail="Connected",
    )
    mock_redis = DependencyStatus(
        name="redis_celery",
        status="unavailable",
        latency_ms=1.5,
        detail="Unable to reach Redis: ConnectionError",
    )
    with (
        patch("app.api.v1.health.probe_ollama", new=AsyncMock(return_value=mock_ollama)),
        patch("app.api.v1.health.probe_database", return_value=mock_db),
        patch("app.api.v1.health.probe_redis", return_value=mock_redis),
    ):
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "degraded"
    deps = {d["name"]: d for d in data["dependencies"]}
    assert deps["ollama"]["status"] == "unavailable"
    assert deps["redis_celery"]["status"] == "unavailable"


async def test_probe_ollama_handles_connect_error(test_settings: Settings) -> None:
    from app.api.v1.health import probe_ollama

    with patch("httpx.AsyncClient.get", side_effect=httpx.ConnectError("refused")):
        result = await probe_ollama(test_settings)
    assert result.status == "unavailable"
    assert "ConnectError" in (result.detail or "")


def test_cors_allows_configured_origin_and_blocks_unknown(client: TestClient) -> None:
    allowed = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"

    blocked = client.options(
        "/api/v1/health",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert blocked.headers.get("access-control-allow-origin") is None


def test_404_returns_uniform_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "HTTP_404"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
    assert "Not Found" in body["error"]["message"]


def test_settings_normalizes_prefix_and_origins() -> None:
    cfg = Settings(
        api_v1_prefix="api/v1/",
        ollama_base_url="http://127.0.0.1:11434/",
        backend_cors_origins=" http://localhost:5173 , , http://127.0.0.1:5173 ",
    )
    assert cfg.api_v1_prefix == "/api/v1"
    assert cfg.ollama_base_url == "http://127.0.0.1:11434"
    assert cfg.cors_origins_list == ["http://localhost:5173", "http://127.0.0.1:5173"]
