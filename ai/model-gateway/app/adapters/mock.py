"""Deterministic offline Mock Provider Adapter for CI, unit, failover, and SSE testing."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator

from app.adapters.base import (
    ProviderAdapter,
    ProviderConnectionConfig,
    ProviderHealthResult,
    TokenUsage,
    UnifiedChatRequest,
    UnifiedChatResponse,
    UnifiedEmbeddingRequest,
    UnifiedEmbeddingResponse,
    UnifiedRerankRequest,
    UnifiedRerankResponse,
    UnifiedStreamEvent,
)
from app.core.errors import GatewayError, GatewayErrorCategory


class MockProviderAdapter(ProviderAdapter):
    provider_type = "mock"

    def _maybe_raise_simulated_fault(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest) -> None:
        text = " ".join(m.content for m in req.messages)
        ep = cfg.endpoint.lower()
        if "fail-transient" in ep or "__SIMULATE_429__" in text:
            raise GatewayError(
                "Simulated upstream 429 transient rate limit",
                category=GatewayErrorCategory.RETRYABLE_TRANSIENT,
                status_code=503,
                retryable_same_model=True,
                allow_failover=True,
                upstream_status=429,
            )
        if "fail-auth" in ep or "__SIMULATE_401__" in text:
            raise GatewayError(
                "Simulated upstream 401 authentication failure",
                category=GatewayErrorCategory.AUTH_ERROR,
                status_code=502,
                retryable_same_model=False,
                allow_failover=True,
                upstream_status=401,
            )
        if "fail-invalid" in ep or "__SIMULATE_400__" in text:
            raise GatewayError(
                "Simulated upstream 400 invalid parameter error",
                category=GatewayErrorCategory.INVALID_REQUEST_ERROR,
                status_code=400,
                retryable_same_model=False,
                allow_failover=False,
                upstream_status=400,
            )
        if "fail-timeout" in ep or "__SIMULATE_TIMEOUT__" in text:
            raise GatewayError(
                "Simulated upstream read timeout",
                category=GatewayErrorCategory.TIMEOUT_ERROR,
                status_code=504,
                retryable_same_model=False,
                allow_failover=True,
            )

    async def chat(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest) -> UnifiedChatResponse:
        self._maybe_raise_simulated_fault(cfg, req)
        user_text = next((m.content for m in reversed(req.messages) if m.role == "user"), "")
        reply = f"[mock:{cfg.model_name}] deterministic response for: {user_text[:120]}"
        in_tok = max(10, sum(max(1, len(m.content) // 4) for m in req.messages))
        out_tok = max(8, len(reply) // 4)
        return UnifiedChatResponse(
            request_id=req.request_id,
            model_name=cfg.model_name,
            provider_type=self.provider_type,
            content=reply,
            finish_reason="stop",
            usage=TokenUsage(input_tokens=in_tok, output_tokens=out_tok, cached_tokens=0),
        )

    async def stream_chat(
        self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest
    ) -> AsyncIterator[UnifiedStreamEvent]:
        self._maybe_raise_simulated_fault(cfg, req)
        user_text = next((m.content for m in reversed(req.messages) if m.role == "user"), "")
        yield UnifiedStreamEvent(
            event="message_start",
            data={"request_id": req.request_id, "model": cfg.model_name, "provider": self.provider_type},
        )
        chunks = [f"[mock:{cfg.model_name}] ", "stream ", "chunk: ", user_text[:60] or "ok"]
        emitted = 0
        for idx, chunk in enumerate(chunks):
            if "__SIMULATE_STREAM_ERROR__" in user_text and idx == 2:
                raise GatewayError(
                    "Simulated upstream mid-stream interruption",
                    category=GatewayErrorCategory.RETRYABLE_TRANSIENT,
                    status_code=503,
                    retryable_same_model=False,
                    allow_failover=False,
                )
            await asyncio.sleep(0.005)
            emitted += len(chunk)
            yield UnifiedStreamEvent(
                event="content_delta",
                data={"request_id": req.request_id, "delta": chunk},
            )

        in_tok = max(10, sum(max(1, len(m.content) // 4) for m in req.messages))
        out_tok = max(6, emitted // 4)
        yield UnifiedStreamEvent(
            event="usage",
            data={
                "request_id": req.request_id,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cached_tokens": 0,
                "total_tokens": in_tok + out_tok,
            },
        )
        yield UnifiedStreamEvent(
            event="message_complete",
            data={
                "request_id": req.request_id,
                "model": cfg.model_name,
                "finish_reason": "stop",
                "content_length": emitted,
            },
        )

    async def embed(self, cfg: ProviderConnectionConfig, req: UnifiedEmbeddingRequest) -> UnifiedEmbeddingResponse:
        dim = req.dimensions or 8
        vectors: list[list[float]] = []
        for text in req.inputs:
            digest = hashlib.sha256(f"{cfg.model_name}:{text}".encode("utf-8")).digest()
            vec = [round((digest[i % len(digest)] / 255.0) * 2 - 1, 6) for i in range(dim)]
            vectors.append(vec)
        in_tok = sum(max(1, len(t) // 4) for t in req.inputs)
        return UnifiedEmbeddingResponse(
            request_id=req.request_id,
            model_name=cfg.model_name,
            provider_type=self.provider_type,
            embeddings=vectors,
            usage=TokenUsage(input_tokens=in_tok, output_tokens=0),
        )

    async def rerank(self, cfg: ProviderConnectionConfig, req: UnifiedRerankRequest) -> UnifiedRerankResponse:
        q_terms = set(req.query.lower().split())
        scored = []
        for idx, doc in enumerate(req.documents):
            d_terms = set(doc.lower().split())
            overlap = len(q_terms & d_terms) / max(1, len(q_terms))
            scored.append({"index": idx, "relevance_score": round(overlap, 4), "document": doc})
        scored.sort(key=lambda x: x["relevance_score"], reverse=True)
        return UnifiedRerankResponse(
            request_id=req.request_id,
            model_name=cfg.model_name,
            provider_type=self.provider_type,
            results=scored[: req.top_n],
            usage=TokenUsage(input_tokens=max(4, len(req.query) // 4)),
        )

    async def health_check(self, cfg: ProviderConnectionConfig) -> ProviderHealthResult:
        if "unhealthy" in cfg.endpoint.lower():
            return ProviderHealthResult(False, 2, "UNHEALTHY", "Simulated unhealthy mock provider")
        return ProviderHealthResult(True, 1, "HEALTHY", "Mock deterministic provider ready")
