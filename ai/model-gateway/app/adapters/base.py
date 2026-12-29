"""Unified Provider Adapter interface, canonical DTOs, and upstream fault classifier."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.core.errors import GatewayError, GatewayErrorCategory
from app.security.crypto import redact_secrets_in_text


@dataclass(frozen=True)
class ProviderConnectionConfig:
    provider_type: str
    endpoint: str
    model_name: str
    api_key: str
    default_headers: dict[str, str] = field(default_factory=dict)
    connect_timeout: float = 5.0
    read_timeout: float = 30.0
    http_transport: httpx.AsyncBaseTransport | None = None


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None
    tool_call_id: str | None = None


@dataclass(frozen=True)
class UnifiedChatRequest:
    request_id: str
    messages: list[ChatMessage]
    temperature: float = 0.2
    max_tokens: int | None = None
    stream: bool = False
    tools: list[dict[str, Any]] | None = None
    response_format: dict[str, Any] | None = None
    extra_params: dict[str, Any] = field(default_factory=dict)


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class UnifiedChatResponse:
    request_id: str
    model_name: str
    provider_type: str
    content: str
    finish_reason: str = "stop"
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    reasoning_content: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    raw_metadata: dict[str, Any] = field(default_factory=dict)


StreamEventType = Literal["message_start", "content_delta", "usage", "message_complete", "error"]


@dataclass
class UnifiedStreamEvent:
    event: StreamEventType
    data: dict[str, Any]


@dataclass(frozen=True)
class UnifiedEmbeddingRequest:
    request_id: str
    inputs: list[str]
    dimensions: int | None = None


@dataclass
class UnifiedEmbeddingResponse:
    request_id: str
    model_name: str
    provider_type: str
    embeddings: list[list[float]]
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass(frozen=True)
class UnifiedRerankRequest:
    request_id: str
    query: str
    documents: list[str]
    top_n: int = 5


@dataclass
class UnifiedRerankResponse:
    request_id: str
    model_name: str
    provider_type: str
    results: list[dict[str, Any]]
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass
class ProviderHealthResult:
    healthy: bool
    latency_ms: int
    status: Literal["HEALTHY", "DEGRADED", "UNHEALTHY"]
    message: str


def classify_http_error(status_code: int, body_text: str, *, provider_type: str) -> GatewayError:
    safe_snippet = redact_secrets_in_text((body_text or "").strip())[:240]
    lower = safe_snippet.lower()

    if status_code in (400, 422):
        return GatewayError(
            f"Upstream {provider_type} rejected invalid parameters ({status_code}): {safe_snippet}",
            category=GatewayErrorCategory.INVALID_REQUEST_ERROR,
            status_code=400,
            retryable_same_model=False,
            allow_failover=False,
            upstream_status=status_code,
        )
    if status_code in (401, 403):
        return GatewayError(
            f"Upstream {provider_type} authentication failed ({status_code})",
            category=GatewayErrorCategory.AUTH_ERROR,
            status_code=502,
            retryable_same_model=False,
            allow_failover=True,
            upstream_status=status_code,
        )
    if status_code == 404:
        return GatewayError(
            f"Upstream {provider_type} model unavailable (404): {safe_snippet}",
            category=GatewayErrorCategory.MODEL_UNAVAILABLE,
            status_code=503,
            retryable_same_model=False,
            allow_failover=True,
            upstream_status=status_code,
        )
    if status_code == 402 or (status_code == 429 and any(k in lower for k in ("quota", "insufficient", "billing", "balance", "credit"))):
        return GatewayError(
            f"Upstream {provider_type} quota exhausted ({status_code})",
            category=GatewayErrorCategory.QUOTA_ERROR,
            status_code=429,
            retryable_same_model=False,
            allow_failover=True,
            upstream_status=status_code,
        )
    if status_code in (429, 502, 503, 504, 529):
        return GatewayError(
            f"Upstream {provider_type} transient error ({status_code}): {safe_snippet}",
            category=GatewayErrorCategory.RETRYABLE_TRANSIENT,
            status_code=503,
            retryable_same_model=True,
            allow_failover=True,
            upstream_status=status_code,
        )
    return GatewayError(
        f"Upstream {provider_type} error ({status_code}): {safe_snippet}",
        category=GatewayErrorCategory.INTERNAL_ERROR,
        status_code=502,
        retryable_same_model=False,
        allow_failover=True,
        upstream_status=status_code,
    )


def classify_transport_error(exc: Exception, *, provider_type: str) -> GatewayError:
    if isinstance(exc, GatewayError):
        return exc
    if isinstance(exc, httpx.ConnectTimeout):
        return GatewayError(
            f"Connection to {provider_type} timed out before request dispatch",
            category=GatewayErrorCategory.TIMEOUT_ERROR,
            status_code=504,
            retryable_same_model=True,
            allow_failover=True,
        )
    if isinstance(exc, httpx.ReadTimeout):
        # Do NOT retry same model after read timeout to prevent duplicate upstream billing
        return GatewayError(
            f"Upstream {provider_type} read timed out; same-model retry blocked to avoid duplicate billing",
            category=GatewayErrorCategory.TIMEOUT_ERROR,
            status_code=504,
            retryable_same_model=False,
            allow_failover=True,
        )
    if isinstance(exc, httpx.TimeoutException):
        return GatewayError(
            f"Upstream {provider_type} request timed out",
            category=GatewayErrorCategory.TIMEOUT_ERROR,
            status_code=504,
            retryable_same_model=False,
            allow_failover=True,
        )
    if isinstance(exc, httpx.ConnectError):
        return GatewayError(
            f"Failed to connect to {provider_type} endpoint",
            category=GatewayErrorCategory.RETRYABLE_TRANSIENT,
            status_code=503,
            retryable_same_model=True,
            allow_failover=True,
        )
    return GatewayError(
        f"Unexpected transport error calling {provider_type}: {redact_secrets_in_text(str(exc))}",
        category=GatewayErrorCategory.INTERNAL_ERROR,
        status_code=502,
        retryable_same_model=False,
        allow_failover=True,
    )


class ProviderAdapter(ABC):
    provider_type: str

    def _build_client(self, cfg: ProviderConnectionConfig) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            connect=cfg.connect_timeout,
            read=cfg.read_timeout,
            write=cfg.connect_timeout,
            pool=cfg.connect_timeout,
        )
        kwargs: dict[str, Any] = {
            "timeout": timeout,
            "trust_env": False,
            "follow_redirects": False,
        }
        if cfg.http_transport is not None:
            kwargs["transport"] = cfg.http_transport
        return httpx.AsyncClient(**kwargs)

    @abstractmethod
    async def chat(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest) -> UnifiedChatResponse:
        ...

    @abstractmethod
    def stream_chat(
        self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest
    ) -> AsyncIterator[UnifiedStreamEvent]:
        ...

    async def embed(self, cfg: ProviderConnectionConfig, req: UnifiedEmbeddingRequest) -> UnifiedEmbeddingResponse:
        raise GatewayError(
            f"Provider '{self.provider_type}' adapter does not support embedding",
            category=GatewayErrorCategory.CAPABILITY_UNSUPPORTED,
            status_code=400,
        )

    async def rerank(self, cfg: ProviderConnectionConfig, req: UnifiedRerankRequest) -> UnifiedRerankResponse:
        raise GatewayError(
            f"Provider '{self.provider_type}' adapter does not support reranking",
            category=GatewayErrorCategory.CAPABILITY_UNSUPPORTED,
            status_code=400,
        )

    @abstractmethod
    async def health_check(self, cfg: ProviderConnectionConfig) -> ProviderHealthResult:
        ...
