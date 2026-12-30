"""Health, liveness, and readiness probes performing real dependency checks."""

from __future__ import annotations

import platform
import time
from datetime import UTC, datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Request

from app.core.config import Settings, get_settings
from app.db.session import probe_database, probe_redis
from app.schemas.health import DependencyStatus, HealthResponse, LivenessResponse

router = APIRouter(prefix="/health", tags=["Health"])

SettingsDep = Annotated[Settings, Depends(get_settings)]

_STARTED_AT = time.monotonic()


async def probe_ollama(settings: Settings) -> DependencyStatus:
    """Perform a live HTTP probe against Ollama `/api/tags` with a strict timeout."""
    url = f"{settings.ollama_base_url}/api/tags"
    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=settings.ollama_health_timeout_seconds) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            payload = resp.json()
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        models = [
            item["name"]
            for item in payload.get("models", [])
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]
        detail = f"{len(models)} local model(s) available"
        if settings.ollama_model not in models:
            detail += f" (configured model '{settings.ollama_model}' not pulled)"
        return DependencyStatus(
            name="ollama",
            status="ok",
            latency_ms=latency_ms,
            detail=detail,
            models=models,
        )
    except httpx.TimeoutException:
        timeout = settings.ollama_health_timeout_seconds
        return DependencyStatus(
            name="ollama",
            status="unavailable",
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            detail=f"Timed out after {timeout}s connecting to Ollama",
        )
    except (httpx.HTTPError, ValueError) as exc:
        return DependencyStatus(
            name="ollama",
            status="unavailable",
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            detail=f"Unable to reach Ollama: {type(exc).__name__}",
        )


@router.get("/live", response_model=LivenessResponse)
async def liveness(settings: SettingsDep) -> LivenessResponse:
    """Minimal liveness probe confirming the FastAPI process is responsive."""
    return LivenessResponse(
        status="ok",
        service=settings.app_name,
        timestamp=datetime.now(UTC),
    )


@router.get("", response_model=HealthResponse)
async def health_check(
    request: Request,
    settings: SettingsDep,
) -> HealthResponse:
    """Return real application metadata and live downstream dependency checks."""
    ollama_status = await probe_ollama(settings)
    db_status = probe_database(settings)
    redis_status = probe_redis(settings)
    dependencies = [ollama_status, db_status, redis_status]

    overall = "ok" if all(dep.status == "ok" for dep in dependencies) else "degraded"
    return HealthResponse(
        status=overall,
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        python_version=platform.python_version(),
        uptime_seconds=round(time.monotonic() - _STARTED_AT, 2),
        timestamp=datetime.now(UTC),
        request_id=getattr(request.state, "request_id", None),
        configured_llm_model=settings.ollama_model,
        configured_embedding_model=settings.embedding_model,
        dependencies=dependencies,
    )
