"""Google Gemini native REST adapter (generateContent & streamGenerateContent SSE)."""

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


class GeminiAdapter(ProviderAdapter):
    provider_type = "gemini"

    def _headers(self, cfg: ProviderConnectionConfig) -> dict[str, str]:
        # Pass key via header (never query string) so access logs cannot leak credentials
        return {"Content-Type": "application/json", "x-goog-api-key": cfg.api_key, **cfg.default_headers}

    def _build_body(self, req: UnifiedChatRequest) -> dict[str, Any]:
        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, Any]] = []
        for msg in req.messages:
            if msg.role == "system":
                system_parts.append({"text": msg.content})
            else:
                role = "model" if msg.role == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": msg.content}]})
        body: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": req.temperature,
                **({"maxOutputTokens": req.max_tokens} if req.max_tokens is not None else {}),
            },
        }
        if system_parts:
            body["systemInstruction"] = {"parts": system_parts}
        return body

    async def chat(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest) -> UnifiedChatResponse:
        url = f"{cfg.endpoint.rstrip('/')}/models/{cfg.model_name}:generateContent"
        try:
            async with self._build_client(cfg) as client:
                resp = await client.post(url, headers=self._headers(cfg), json=self._build_body(req))
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text, provider_type=self.provider_type)

        data = resp.json()
        cand = (data.get("candidates") or [{}])[0]
        parts = ((cand.get("content") or {}).get("parts")) or []
        text = "".join(str(p.get("text") or "") for p in parts)
        um = data.get("usageMetadata") or {}
        usage = TokenUsage(
            input_tokens=int(um.get("promptTokenCount", 0) or 0),
            output_tokens=int(um.get("candidatesTokenCount", 0) or 0),
            cached_tokens=int(um.get("cachedContentTokenCount", 0) or 0),
        )
        return UnifiedChatResponse(
            request_id=req.request_id,
            model_name=cfg.model_name,
            provider_type=self.provider_type,
            content=text,
            finish_reason=str(cand.get("finishReason") or "STOP").lower(),
            usage=usage,
        )

    async def stream_chat(
        self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest
    ) -> AsyncIterator[UnifiedStreamEvent]:
        url = f"{cfg.endpoint.rstrip('/')}/models/{cfg.model_name}:streamGenerateContent?alt=sse"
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
                async with client.stream("POST", url, headers=self._headers(cfg), json=self._build_body(req)) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="replace")
                        raise classify_http_error(resp.status_code, body, provider_type=self.provider_type)
                    async for line in resp.aiter_lines():
                        stripped = line.strip()
                        if not stripped.startswith("data:"):
                            continue
                        chunk = json.loads(stripped[5:].strip())
                        um = chunk.get("usageMetadata") or {}
                        if um:
                            usage = TokenUsage(
                                input_tokens=int(um.get("promptTokenCount", 0) or 0),
                                output_tokens=int(um.get("candidatesTokenCount", 0) or 0),
                                cached_tokens=int(um.get("cachedContentTokenCount", 0) or 0),
                            )
                            if usage.input_tokens > 0 or usage.output_tokens > 0:
                                saw_upstream_usage = True
                        cands = chunk.get("candidates") or []
                        if cands:
                            if cands[0].get("finishReason"):
                                finish_reason = str(cands[0]["finishReason"]).lower()
                            parts = ((cands[0].get("content") or {}).get("parts")) or []
                            piece = "".join(str(p.get("text") or "") for p in parts)
                            if piece:
                                total_chars += len(piece)
                                yield UnifiedStreamEvent(
                                    event="content_delta",
                                    data={"request_id": req.request_id, "delta": piece},
                                )
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if saw_upstream_usage:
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
        url = f"{cfg.endpoint.rstrip('/')}/models"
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
