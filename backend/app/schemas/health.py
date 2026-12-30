"""Schemas for health, liveness, and readiness endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DependencyStatus(BaseModel):
    """Real probed state of an external or downstream component."""

    name: str
    status: Literal["ok", "unavailable", "not_configured"]
    latency_ms: float | None = None
    detail: str | None = None
    models: list[str] = Field(default_factory=list)


class LivenessResponse(BaseModel):
    """Minimal liveness probe payload."""

    status: Literal["ok"]
    service: str
    timestamp: datetime


class HealthResponse(BaseModel):
    """Detailed real-time system health report."""

    status: Literal["ok", "degraded"]
    service: str
    version: str
    environment: str
    python_version: str
    uptime_seconds: float
    timestamp: datetime
    request_id: str | None = None
    configured_llm_model: str
    configured_embedding_model: str
    dependencies: list[DependencyStatus]
