"""Ollama native REST & NDJSON streaming adapter."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

from app.adapters.base import (
    ProviderAdapter,
    ProviderConnectionConfig,
    ProviderHealthResult,
    TokenUsage,
    UnifiedChatRequest,
    UnifiedChatResponse,
    UnifiedEmbeddingRequest,
    UnifiedEmbeddingResponse,
    UnifiedStreamEvent,
    classify_http_error,
    classify_transport_error,
)


class OllamaAdapter(ProviderAdapter):
    provider_type = "ollama"

    def _headers(self, cfg: ProviderConnectionConfig) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **cfg.default_headers}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        return headers

    def _build_body(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest, *, stream: bool) -> dict[str, Any]:
        return {
            "model": cfg.model_name,
            "messages": [{"role": m.role, "content": m.content} for m in req.messages],
            "stream": stream,
            "options": {
                "temperature": req.temperature,
                **({"num_predict": req.max_tokens} if req.max_tokens is not None else {}),
            },
        }

    async def chat(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest) -> UnifiedChatResponse:
        url = f"{cfg.endpoint.rstrip('/')}/api/chat"
        try:
            async with self._build_client(cfg) as client:
                resp = await client.post(url, headers=self._headers(cfg), json=self._build_body(cfg, req, stream=False))
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text, provider_type=self.provider_type)

        data = resp.json()
        msg = data.get("message") or {}
        usage = TokenUsage(
            input_tokens=int(data.get("prompt_eval_count", 0) or 0),
            output_tokens=int(data.get("eval_count", 0) or 0),
        )
        return UnifiedChatResponse(
            request_id=req.request_id,
            model_name=str(data.get("model") or cfg.model_name),
            provider_type=self.provider_type,
            content=str(msg.get("content") or ""),
            finish_reason=str(data.get("done_reason") or "stop"),
            usage=usage,
        )

    async def stream_chat(
        self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest
    ) -> AsyncIterator[UnifiedStreamEvent]:
        url = f"{cfg.endpoint.rstrip('/')}/api/chat"
        yield UnifiedStreamEvent(
            event="message_start",
            data={"request_id": req.request_id, "model": cfg.model_name, "provider": self.provider_type},
        )
        usage = TokenUsage()
        saw_upstream_usage = False
        finish_reason = "stop"
        total_chars = 0
        try:
            async with self._build_client(cfg) as client:
                async with client.stream(
                    "POST", url, headers=self._headers(cfg), json=self._build_body(cfg, req, stream=True)
                ) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="replace")
                        raise classify_http_error(resp.status_code, body, provider_type=self.provider_type)
                    async for line in resp.aiter_lines():
                        stripped = line.strip()
                        if not stripped:
                            continue
                        chunk = json.loads(stripped)
                        piece = (chunk.get("message") or {}).get("content")
                        if piece:
                            total_chars += len(piece)
                            yield UnifiedStreamEvent(
                                event="content_delta",
                                data={"request_id": req.request_id, "delta": piece},
                            )
                        if chunk.get("done"):
                            finish_reason = str(chunk.get("done_reason") or "stop")
                            usage = TokenUsage(
                                input_tokens=int(chunk.get("prompt_eval_count", 0) or 0),
                                output_tokens=int(chunk.get("eval_count", 0) or 0),
                            )
                            if usage.input_tokens > 0 or usage.output_tokens > 0:
                                saw_upstream_usage = True
                            break
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if saw_upstream_usage:
            yield UnifiedStreamEvent(
                event="usage",
                data={
                    "request_id": req.request_id,
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                    "cached_tokens": 0,
                    "total_tokens": usage.total_tokens,
                },
            )
        yield UnifiedStreamEvent(
            event="message_complete",
            data={
                "request_id": req.request_id,
                "model": cfg.model_name,
                "finish_reason": finish_reason,
                "content_length": total_chars,
            },
        )

    async def embed(self, cfg: ProviderConnectionConfig, req: UnifiedEmbeddingRequest) -> UnifiedEmbeddingResponse:
        url = f"{cfg.endpoint.rstrip('/')}/api/embed"
        try:
            async with self._build_client(cfg) as client:
                resp = await client.post(
                    url,
                    headers=self._headers(cfg),
                    json={"model": cfg.model_name, "input": req.inputs},
                )
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text, provider_type=self.provider_type)
        data = resp.json()
        return UnifiedEmbeddingResponse(
            request_id=req.request_id,
            model_name=cfg.model_name,
            provider_type=self.provider_type,
            embeddings=list(data.get("embeddings") or []),
            usage=TokenUsage(input_tokens=int(data.get("prompt_eval_count", 0) or 0)),
        )

    async def health_check(self, cfg: ProviderConnectionConfig) -> ProviderHealthResult:
        url = f"{cfg.endpoint.rstrip('/')}/api/tags"
        t0 = time.perf_counter()
        try:
            async with self._build_client(cfg) as client:
                resp = await client.get(url, headers=self._headers(cfg))
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code < 400:
                return ProviderHealthResult(True, latency, "HEALTHY", f"HTTP {resp.status_code} ok")
            return ProviderHealthResult(False, latency, "UNHEALTHY", f"HTTP {resp.status_code}")
        except Exception as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            return ProviderHealthResult(False, latency, "UNHEALTHY", str(exc)[:180])
