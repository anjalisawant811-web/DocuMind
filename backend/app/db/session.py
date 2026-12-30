"""SQLAlchemy engine, session factory, and live PostgreSQL/Redis probes."""

from __future__ import annotations

import time
from collections.abc import Generator
from functools import lru_cache

import redis
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.schemas.health import DependencyStatus


@lru_cache(maxsize=4)
def build_engine(database_url: str) -> Engine:
    """Create a cached SQLAlchemy engine tuned with pre-ping connection validation."""
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        return create_engine(database_url, connect_args=connect_args, future=True)

    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        pool_recycle=1800,
        connect_args={"connect_timeout": 2},
        future=True,
    )


def get_session_factory(database_url: str) -> sessionmaker[Session]:
    engine = build_engine(database_url)
    return sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """Yield a scoped database session per FastAPI request."""
    settings = get_settings()
    session_local = get_session_factory(settings.database_url)
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def probe_database(settings: Settings) -> DependencyStatus:
    """Check live PostgreSQL connectivity and verify the `pgvector` extension is enabled."""
    start = time.perf_counter()
    try:
        engine = build_engine(settings.database_url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            has_vector = False
            if conn.dialect.name == "postgresql":
                row = conn.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                ).scalar_one_or_none()
                has_vector = row is not None
                detail = (
                    f"Connected (pgvector {row})"
                    if has_vector
                    else "Connected, but pgvector extension is NOT installed (run Alembic upgrade)"
                )
            else:
                detail = f"Connected ({conn.dialect.name})"
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return DependencyStatus(
            name="postgresql_pgvector",
            status="ok" if (has_vector or engine.dialect.name != "postgresql") else "unavailable",
            latency_ms=latency_ms,
            detail=detail,
        )
    except (SQLAlchemyError, OSError) as exc:
        return DependencyStatus(
            name="postgresql_pgvector",
            status="unavailable",
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            detail=f"Unable to reach PostgreSQL: {type(exc).__name__}",
        )


@lru_cache(maxsize=4)
def get_redis_client(redis_url: str, timeout_seconds: float = 2.0) -> redis.Redis:
    """Return a cached thread-safe Redis client reusing its underlying connection pool."""
    return redis.Redis.from_url(
        redis_url,
        socket_connect_timeout=timeout_seconds,
        socket_timeout=timeout_seconds,
        health_check_interval=30,
    )


def probe_redis(settings: Settings) -> DependencyStatus:
    """Check live Redis connectivity with PING using a pooled client."""
    start = time.perf_counter()
    try:
        client = get_redis_client(settings.redis_url, settings.health_check_timeout_seconds)
        ok = bool(client.ping())
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return DependencyStatus(
            name="redis_celery",
            status="ok" if ok else "unavailable",
            latency_ms=latency_ms,
            detail="Redis PING succeeded (Celery broker ready)"
            if ok
            else "Redis PING returned false",
        )
    except (redis.RedisError, OSError) as exc:
        return DependencyStatus(
            name="redis_celery",
            status="unavailable",
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            detail=f"Unable to reach Redis: {type(exc).__name__}",
        )
