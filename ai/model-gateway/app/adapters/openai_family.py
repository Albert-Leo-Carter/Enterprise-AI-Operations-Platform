"""OpenAI & OpenAI-Compatible family adapters (OpenAI, OpenAI-Compatible, Qwen, DeepSeek, vLLM)."""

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
    UnifiedRerankRequest,
    UnifiedRerankResponse,
    UnifiedStreamEvent,
    classify_http_error,
    classify_transport_error,
)


def _estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


class OpenAIFamilyAdapter(ProviderAdapter):
    provider_type = "openai_compatible"

    def _headers(self, cfg: ProviderConnectionConfig) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **cfg.default_headers}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        return headers

    def _chat_url(self, cfg: ProviderConnectionConfig) -> str:
        base = cfg.endpoint.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _build_payload(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest, *, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": cfg.model_name,
            "messages": [
                {
                    "role": m.role,
                    "content": m.content,
                    **({"name": m.name} if m.name else {}),
                    **({"tool_call_id": m.tool_call_id} if m.tool_call_id else {}),
                }
                for m in req.messages
            ],
            "temperature": req.temperature,
            "stream": stream,
        }
        if req.max_tokens is not None:
            payload["max_tokens"] = req.max_tokens
        if req.tools:
            payload["tools"] = req.tools
        if req.response_format:
            payload["response_format"] = req.response_format
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    async def chat(self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest) -> UnifiedChatResponse:
        url = self._chat_url(cfg)
        payload = self._build_payload(cfg, req, stream=False)
        try:
            async with self._build_client(cfg) as client:
                resp = await client.post(url, headers=self._headers(cfg), json=payload)
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text, provider_type=self.provider_type)

        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        usage_raw = data.get("usage") or {}
        prompt_details = usage_raw.get("prompt_tokens_details") or {}
        cached = int(prompt_details.get("cached_tokens", usage_raw.get("prompt_cache_hit_tokens", 0)) or 0)
        usage = TokenUsage(
            input_tokens=int(usage_raw.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage_raw.get("completion_tokens", 0) or 0),
            cached_tokens=cached,
        )
        return UnifiedChatResponse(
            request_id=req.request_id,
            model_name=str(data.get("model") or cfg.model_name),
            provider_type=self.provider_type,
            content=str(msg.get("content") or ""),
            finish_reason=str(choice.get("finish_reason") or "stop"),
            tool_calls=list(msg.get("tool_calls") or []),
            reasoning_content=msg.get("reasoning_content"),
            usage=usage,
            raw_metadata={"upstream_id": data.get("id")},
        )

    async def stream_chat(
        self, cfg: ProviderConnectionConfig, req: UnifiedChatRequest
    ) -> AsyncIterator[UnifiedStreamEvent]:
        url = self._chat_url(cfg)
        payload = self._build_payload(cfg, req, stream=True)
        yield UnifiedStreamEvent(
            event="message_start",
            data={"request_id": req.request_id, "model": cfg.model_name, "provider": self.provider_type},
        )
        accumulated = []
        usage = TokenUsage()
        finish_reason = "stop"
        try:
            async with self._build_client(cfg) as client:
                async with client.stream("POST", url, headers=self._headers(cfg), json=payload) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="replace")
                        raise classify_http_error(resp.status_code, body, provider_type=self.provider_type)

                    async for line in resp.aiter_lines():
                        stripped = line.strip()
                        if not stripped or not stripped.startswith("data:"):
                            continue
                        raw_data = stripped[5:].strip()
                        if raw_data == "[DONE]":
                            break
                        chunk = json.loads(raw_data)
                        if chunk.get("usage"):
                            u = chunk["usage"]
                            details = u.get("prompt_tokens_details") or {}
                            usage = TokenUsage(
                                input_tokens=int(u.get("prompt_tokens", 0) or 0),
                                output_tokens=int(u.get("completion_tokens", 0) or 0),
                                cached_tokens=int(details.get("cached_tokens", u.get("prompt_cache_hit_tokens", 0)) or 0),
                            )
                        choices = chunk.get("choices") or []
                        if choices:
                            delta = choices[0].get("delta") or {}
                            if choices[0].get("finish_reason"):
                                finish_reason = str(choices[0]["finish_reason"])
                            piece = delta.get("content")
                            if piece:
                                accumulated.append(piece)
                                yield UnifiedStreamEvent(
                                    event="content_delta",
                                    data={"request_id": req.request_id, "delta": piece},
                                )
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc

        if usage.input_tokens == 0 and usage.output_tokens == 0:
            prompt_text = " ".join(m.content for m in req.messages)
            usage = TokenUsage(
                input_tokens=_estimate_tokens(prompt_text),
                output_tokens=_estimate_tokens("".join(accumulated)),
            )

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
                "content_length": sum(len(x) for x in accumulated),
            },
        )

    async def embed(self, cfg: ProviderConnectionConfig, req: UnifiedEmbeddingRequest) -> UnifiedEmbeddingResponse:
        base = cfg.endpoint.rstrip("/")
        url = base if base.endswith("/embeddings") else f"{base}/embeddings"
        payload: dict[str, Any] = {"model": cfg.model_name, "input": req.inputs}
        if req.dimensions is not None:
            payload["dimensions"] = req.dimensions
        try:
            async with self._build_client(cfg) as client:
                resp = await client.post(url, headers=self._headers(cfg), json=payload)
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text, provider_type=self.provider_type)
        data = resp.json()
        vectors = [item["embedding"] for item in sorted(data.get("data", []), key=lambda x: x.get("index", 0))]
        u = data.get("usage") or {}
        return UnifiedEmbeddingResponse(
            request_id=req.request_id,
            model_name=str(data.get("model") or cfg.model_name),
            provider_type=self.provider_type,
            embeddings=vectors,
            usage=TokenUsage(input_tokens=int(u.get("prompt_tokens", 0) or 0), output_tokens=0),
        )

    async def health_check(self, cfg: ProviderConnectionConfig) -> ProviderHealthResult:
        base = cfg.endpoint.rstrip("/")
        url = f"{base}/models" if not base.endswith("/models") else base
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


class OpenAIAdapter(OpenAIFamilyAdapter):
    provider_type = "openai"


class OpenAICompatibleAdapter(OpenAIFamilyAdapter):
    provider_type = "openai_compatible"


class QwenAdapter(OpenAIFamilyAdapter):
    provider_type = "qwen"


class DeepSeekAdapter(OpenAIFamilyAdapter):
    provider_type = "deepseek"


class VLLMAdapter(OpenAIFamilyAdapter):
    provider_type = "vllm"

    async def rerank(self, cfg: ProviderConnectionConfig, req: UnifiedRerankRequest) -> UnifiedRerankResponse:
        base = cfg.endpoint.rstrip("/")
        url = base if base.endswith("/rerank") else f"{base}/rerank"
        payload = {
            "model": cfg.model_name,
            "query": req.query,
            "documents": req.documents,
            "top_n": req.top_n,
        }
        try:
            async with self._build_client(cfg) as client:
                resp = await client.post(url, headers=self._headers(cfg), json=payload)
        except Exception as exc:
            raise classify_transport_error(exc, provider_type=self.provider_type) from exc
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text, provider_type=self.provider_type)
        data = resp.json()
        u = data.get("usage") or {}
        return UnifiedRerankResponse(
            request_id=req.request_id,
            model_name=cfg.model_name,
            provider_type=self.provider_type,
            results=list(data.get("results") or []),
            usage=TokenUsage(input_tokens=int(u.get("total_tokens", 0) or 0), output_tokens=0),
        )
