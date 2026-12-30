"""LLM client abstraction and Ollama HTTP implementation with timeouts and retries."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import Settings

logger = logging.getLogger("documind.llm")


class LLMServiceError(Exception):
    """Raised when the configured LLM service is unreachable, times out, or fails."""

    def __init__(self, *, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class LLMResult:
    """Normalized response returned by an LLM provider."""

    content: str
    model_name: str
    latency_ms: int


class LLMClient(Protocol):
    """Swappable LLM interface (Ollama local now, optional cloud API later)."""

    @property
    def model_name(self) -> str: ...
    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> LLMResult: ...


class OllamaClient:
    """Synchronous HTTP client for Ollama `/api/chat` with bounded retries and safe errors."""

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str,
        num_ctx: int = 2048,
        timeout_seconds: float = 120.0,
        max_retries: int = 1,
        keep_alive: str = "30m",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model_name = model_name
        self._num_ctx = num_ctx
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._keep_alive = keep_alive

    @property
    def model_name(self) -> str:
        return self._model_name

    @staticmethod
    def _extract_error_detail(resp: httpx.Response) -> str:
        try:
            body = resp.json()
            if isinstance(body, dict) and isinstance(body.get("error"), str):
                return body["error"].strip()
        except ValueError:
            pass
        return (resp.text or "").strip()[:300]

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.1,
        max_tokens: int = 650,
    ) -> LLMResult:
        url = f"{self._base_url}/api/chat"
        payload: dict[str, Any] = {
            "model": self._model_name,
            "messages": messages,
            "stream": False,
            "keep_alive": self._keep_alive,
            "options": {
                "temperature": temperature,
                "num_ctx": self._num_ctx,
                "num_predict": max_tokens,
            },
        }

        last_error: LLMServiceError | None = None
        for attempt in range(self._max_retries + 1):
            start = time.perf_counter()
            try:
                with httpx.Client(timeout=self._timeout_seconds) as client:
                    resp = client.post(url, json=payload)
                if resp.status_code >= 500:
                    detail = self._extract_error_detail(resp)
                    lowered = detail.lower()
                    if any(
                        marker in lowered
                        for marker in ("unable to allocate", "out of memory", "failed to allocate")
                    ):
                        logger.error(
                            "ollama_out_of_memory",
                            extra={"model": self._model_name, "detail": detail[:240]},
                        )
                        raise LLMServiceError(
                            code="LLM_OUT_OF_MEMORY",
                            message=(
                                f"Ollama ran out of memory while loading '{self._model_name}'. "
                                "Close memory-heavy apps to free ~2 GB RAM, or switch "
                                "OLLAMA_MODEL to a smaller model (e.g. qwen2.5:3b)."
                            ),
                        )
                    safe_detail = detail[:200] if detail else f"HTTP {resp.status_code}"
                    last_error = LLMServiceError(
                        code="LLM_SERVER_ERROR",
                        message=f"Ollama returned HTTP {resp.status_code}: {safe_detail}",
                    )
                    if attempt < self._max_retries:
                        time.sleep(0.5 * (attempt + 1))
                        continue
                    raise last_error
                if resp.status_code == 404:
                    raise LLMServiceError(
                        code="LLM_MODEL_NOT_FOUND",
                        message=(
                            f"Configured Ollama model '{self._model_name}' was not found. "
                            "Verify it is pulled via `ollama list`."
                        ),
                    )
                resp.raise_for_status()
                body = resp.json()
                message = body.get("message")
                content = message.get("content") if isinstance(message, dict) else None
                if not isinstance(content, str) or not content.strip():
                    raise LLMServiceError(
                        code="LLM_EMPTY_RESPONSE",
                        message="Ollama returned an empty response.",
                    )
                latency_ms = int((time.perf_counter() - start) * 1000)
                return LLMResult(
                    content=content.strip(),
                    model_name=str(body.get("model") or self._model_name),
                    latency_ms=latency_ms,
                )
            except LLMServiceError:
                raise
            except httpx.TimeoutException as exc:
                last_error = LLMServiceError(
                    code="LLM_TIMEOUT",
                    message=(
                        f"AI service timed out after {self._timeout_seconds:.0f}s. "
                        "Please try again or ask a shorter question."
                    ),
                )
                logger.warning("ollama_timeout", extra={"attempt": attempt + 1})
                if attempt < self._max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_error from exc
            except (httpx.ConnectError, httpx.NetworkError) as exc:
                last_error = LLMServiceError(
                    code="LLM_UNAVAILABLE",
                    message=(
                        "Local Ollama AI service is currently unavailable. "
                        "Ensure Ollama is running on port 11434."
                    ),
                )
                logger.warning(
                    "ollama_unreachable",
                    extra={"attempt": attempt + 1, "error": type(exc).__name__},
                )
                if attempt < self._max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_error from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise LLMServiceError(
                    code="LLM_PROTOCOL_ERROR",
                    message=f"Unexpected error communicating with Ollama: {type(exc).__name__}",
                ) from exc

        raise last_error or LLMServiceError(
            code="LLM_UNAVAILABLE",
            message="Local AI service is unavailable.",
        )


def get_llm_client(settings: Settings) -> LLMClient:
    """Create an OllamaClient configured from application settings."""
    return OllamaClient(
        base_url=settings.ollama_base_url,
        model_name=settings.ollama_model,
        num_ctx=settings.ollama_num_ctx,
        timeout_seconds=settings.ollama_generate_timeout_seconds,
        max_retries=settings.ollama_max_retries,
        keep_alive=settings.ollama_keep_alive,
    )
