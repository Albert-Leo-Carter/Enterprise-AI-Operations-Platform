"""Anthropic Claude native Messages API adapter (non-streaming & SSE streaming)."""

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
    UnifiedStreamEvent,
    classify_http_error,
    classify_transport_error,
)


class ClaudeAdapter(ProviderAdapter):
    provider_type = "claude"

    def _headers(self, cfg: ProviderConnectionConfig) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-api-key": cfg.api_key,
            "anthropic-version": "2023-06-01",
            **cfg.default_headers,
        }

    def _build_body(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest, *, stream: bool) -> dict[str, Any]:
        system_chunks: list[str] = []
        messages: list[dict[str, str]] = []
        for m in req.messages:
            if m.role == "system":
                system_chunks.append(m.content)
            else:
                role = "assistant" if m.role == "assistant" else "user"
                messages.append({"role": role, "content": m.content})
        body: dict[str, Any] = {
            "model": cfg.model_name,
            "max_tokens": req.max_tokens or 2048,
            "temperature": req.temperature,
            "messages": messages,
            "stream": stream,
        }
        if system_chunks:
            body["system"] = "\n".join(system_chunks)
        return body

    async def chat(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest) -> UnifiedChatResponse:
        base = cfg.endpoint.rstrip("/")
        url = base if base.endswith("/v1/messages") else f"{base}/v1/messages"
        try:
            async with self._build_client(cfg) as client:
                resp = await client.post(url, headers=self._headers(cfg), json=self._build_body(cfg, req, stream=False))
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text, provider_type=self.provider_type)

        data = resp.json()
        blocks = data.get("content") or []
        text = "".join(str(b.get("text") or "") for b in blocks if b.get("type") == "text")
        tool_calls = [b for b in blocks if b.get("type") == "tool_use"]
        u = data.get("usage") or {}
        uncached_input = int(u.get("input_tokens", 0) or 0)
        cache_read = int(u.get("cache_read_input_tokens", 0) or 0)
        cache_creation = int(u.get("cache_creation_input_tokens", 0) or 0)
        # Normalize Anthropic input_tokens (which excludes cache hits) into total input tokens
        # so pricing_service can bill uncached + cached accurately without double deduction.
        usage = TokenUsage(
            input_tokens=uncached_input + cache_read + cache_creation,
            output_tokens=int(u.get("output_tokens", 0) or 0),
            cached_tokens=cache_read,
        )
        return UnifiedChatResponse(
            request_id=req.request_id,
            model_name=str(data.get("model") or cfg.model_name),
            provider_type=self.provider_type,
            content=text,
            finish_reason=str(data.get("stop_reason") or "end_turn"),
            tool_calls=tool_calls,
            usage=usage,
            raw_metadata={"upstream_id": data.get("id")},
        )

    async def stream_chat(
        self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest
    ) -> AsyncIterator[UnifiedStreamEvent]:
        base = cfg.endpoint.rstrip("/")
        url = base if base.endswith("/v1/messages") else f"{base}/v1/messages"
        yield UnifiedStreamEvent(
            event="message_start",
            data={"request_id": req.request_id, "model": cfg.model_name, "provider": self.provider_type},
        )
        input_tokens = 0
        output_tokens = 0
        cached_tokens = 0
        saw_upstream_usage = False
        finish_reason = "end_turn"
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
                        if not stripped.startswith("data:"):
                            continue
                        evt = json.loads(stripped[5:].strip())
                        etype = evt.get("type")
                        if etype == "message_start":
                            mu = (evt.get("message") or {}).get("usage") or {}
                            if mu:
                                uncached_in = int(mu.get("input_tokens", 0) or 0)
                                cache_read = int(mu.get("cache_read_input_tokens", 0) or 0)
                                cache_create = int(mu.get("cache_creation_input_tokens", 0) or 0)
                                input_tokens = uncached_in + cache_read + cache_create
                                cached_tokens = cache_read
                                if input_tokens > 0 or cached_tokens > 0:
                                    saw_upstream_usage = True
                        elif etype == "content_block_delta":
                            delta = evt.get("delta") or {}
                            piece = delta.get("text")
                            if piece:
                                total_chars += len(piece)
                                yield UnifiedStreamEvent(
                                    event="content_delta",
                                    data={"request_id": req.request_id, "delta": piece},
                                )
                        elif etype == "message_delta":
                            delta = evt.get("delta") or {}
                            if delta.get("stop_reason"):
                                finish_reason = str(delta["stop_reason"])
                            du = evt.get("usage") or {}
                            if du.get("output_tokens") is not None:
                                output_tokens = int(du["output_tokens"])
                                if output_tokens > 0:
                                    saw_upstream_usage = True
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if saw_upstream_usage:
            usage = TokenUsage(input_tokens=input_tokens, output_tokens=output_tokens, cached_tokens=cached_tokens)
            yield UnifiedStreamEvent(
                event="usage",
                data={
                    "request_id": req.request_id,
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                    "cached_tokens": usage.cached_tokens,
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

    async def health_check(self, cfg: ProviderConnectionConfig) -> ProviderHealthResult:
        base = cfg.endpoint.rstrip("/")
        url = f"{base}/v1/models"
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
