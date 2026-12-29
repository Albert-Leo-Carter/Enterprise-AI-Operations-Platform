"""Category 1 & 5: Unified Provider Adapter unit tests across all 8 production providers + Mock + error taxonomy."""

from __future__ import annotations

import json

import httpx
import pytest

from app.adapters import (
    SUPPORTED_PROVIDER_TYPES,
    ChatMessage,
    ProviderConnectionConfig,
    UnifiedChatRequest,
    UnifiedEmbeddingRequest,
    UnifiedRerankRequest,
    get_provider_adapter,
)
from app.adapters.base import classify_http_error, classify_transport_error
from app.core.errors import GatewayErrorCategory


def test_all_nine_adapters_registered() -> None:
    expected = {"openai", "openai_compatible", "qwen", "deepseek", "gemini", "claude", "vllm", "ollama", "mock"}
    assert expected.issubset(set(SUPPORTED_PROVIDER_TYPES))
    for ptype in expected:
        adapter = get_provider_adapter(ptype)
        assert adapter.provider_type == ptype


@pytest.mark.asyncio
@pytest.mark.parametrize("ptype", ["openai", "openai_compatible", "qwen", "deepseek", "vllm"])
async def test_openai_family_adapters_chat_stream_and_embed(ptype: str) -> None:
    seen_headers: dict[str, str] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("stream"):
                sse_lines = [
                    'data: {"choices":[{"delta":{"content":"Hello "}}]}',
                    'data: {"choices":[{"delta":{"content":"EAOP"},"finish_reason":"stop"}]}',
                    'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5,"prompt_tokens_details":{"cached_tokens":4}}}',
                    "data: [DONE]",
                ]
                return httpx.Response(200, text="\n".join(sse_lines) + "\n")
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-test",
                    "model": body["model"],
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "role": "assistant",
                                "content": f"reply from {ptype}",
                                "reasoning_content": "step-by-step" if ptype == "deepseek" else None,
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 40,
                        "prompt_tokens_details": {"cached_tokens": 20},
                    },
                },
            )
        if request.url.path.endswith("/embeddings"):
            return httpx.Response(
                200,
                json={
                    "model": "text-embed",
                    "data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}],
                    "usage": {"prompt_tokens": 15},
                },
            )
        if request.url.path.endswith("/rerank"):
            return httpx.Response(
                200,
                json={
                    "results": [{"index": 1, "relevance_score": 0.92}],
                    "usage": {"total_tokens": 22},
                },
            )
        return httpx.Response(404)

    cfg = ProviderConnectionConfig(
        provider_type=ptype,
        endpoint="https://api.example.com/v1",
        model_name=f"{ptype}-model",
        api_key="sk-test-secret-12345678",
        http_transport=httpx.MockTransport(_handler),
    )
    adapter = get_provider_adapter(ptype)
    req = UnifiedChatRequest(request_id="gwreq-1", messages=[ChatMessage(role="user", content="hi")])

    resp = await adapter.chat(cfg, req)
    assert resp.content == f"reply from {ptype}"
    assert resp.usage.input_tokens == 100
    assert resp.usage.output_tokens == 40
    assert resp.usage.cached_tokens == 20
    assert resp.usage.total_tokens == 140
    assert seen_headers.get("authorization") == "Bearer sk-test-secret-12345678"
    if ptype == "deepseek":
        assert resp.reasoning_content == "step-by-step"

    events = [e async for e in adapter.stream_chat(cfg, UnifiedChatRequest(request_id="gwreq-2", messages=req.messages, stream=True))]
    event_names = [e.event for e in events]
    assert event_names == ["message_start", "content_delta", "content_delta", "usage", "message_complete"]
    assert "".join(e.data["delta"] for e in events if e.event == "content_delta") == "Hello EAOP"
    usage_evt = next(e for e in events if e.event == "usage")
    assert usage_evt.data["cached_tokens"] == 4

    emb = await adapter.embed(cfg, UnifiedEmbeddingRequest(request_id="gwreq-3", inputs=["hello"]))
    assert emb.embeddings == [[0.1, 0.2, 0.3]]

    if ptype == "vllm":
        rr = await adapter.rerank(cfg, UnifiedRerankRequest(request_id="gwreq-4", query="q", documents=["a", "b"], top_n=1))
        assert rr.results[0]["index"] == 1


@pytest.mark.asyncio
async def test_gemini_adapter_uses_header_not_query_param() -> None:
    captured_url = ""
    captured_key_header = ""

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_url, captured_key_header
        captured_url = str(request.url)
        captured_key_header = request.headers.get("x-goog-api-key", "")
        if "streamGenerateContent" in captured_url:
            lines = [
                'data: {"candidates":[{"content":{"parts":[{"text":"Gem "}]}}]}',
                'data: {"candidates":[{"content":{"parts":[{"text":"OK"}]},"finishReason":"STOP"}],"usageMetadata":{"promptTokenCount":14,"candidatesTokenCount":6,"cachedContentTokenCount":2}}',
            ]
            return httpx.Response(200, text="\n".join(lines) + "\n")
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Gemini native ok"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 12, "cachedContentTokenCount": 5},
            },
        )

    cfg = ProviderConnectionConfig(
        provider_type="gemini",
        endpoint="https://generativelanguage.googleapis.com/v1beta",
        model_name="gemini-2.5-pro",
        api_key="AIzaSyTestSecretKey123456",
        http_transport=httpx.MockTransport(_handler),
    )
    adapter = get_provider_adapter("gemini")
    req = UnifiedChatRequest(
        request_id="gwreq-gem",
        messages=[ChatMessage(role="system", content="Be concise"), ChatMessage(role="user", content="Ping")],
    )
    res = await adapter.chat(cfg, req)
    assert res.content == "Gemini native ok"
    assert res.usage.cached_tokens == 5
    assert "AIza" not in captured_url  # Security invariant: NEVER leak API key in URL query string!
    assert captured_key_header == "AIzaSyTestSecretKey123456"

    evts = [e async for e in adapter.stream_chat(cfg, req)]
    assert [e.event for e in evts] == ["message_start", "content_delta", "content_delta", "usage", "message_complete"]


@pytest.mark.asyncio
async def test_claude_adapter_native_messages_and_sse() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-api-key") == "sk-ant-test-9999"
        assert request.headers.get("anthropic-version") == "2023-06-01"
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse = [
                'data: {"type":"message_start","message":{"usage":{"input_tokens":50,"cache_read_input_tokens":10}}}',
                'data: {"type":"content_block_delta","delta":{"text":"Claude "}}',
                'data: {"type":"content_block_delta","delta":{"text":"Streams"}}',
                'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":9}}',
            ]
            return httpx.Response(200, text="\n".join(sse) + "\n")
        return httpx.Response(
            200,
            json={
                "id": "msg_1",
                "model": "claude-3-7-sonnet",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "Claude native reply"}],
                "usage": {"input_tokens": 80, "output_tokens": 25, "cache_read_input_tokens": 30},
            },
        )

    cfg = ProviderConnectionConfig(
        provider_type="claude",
        endpoint="https://api.anthropic.com",
        model_name="claude-3-7-sonnet",
        api_key="sk-ant-test-9999",
        http_transport=httpx.MockTransport(_handler),
    )
    adapter = get_provider_adapter("claude")
    req = UnifiedChatRequest(request_id="gwreq-cl", messages=[ChatMessage(role="user", content="hello")])
    res = await adapter.chat(cfg, req)
    assert res.content == "Claude native reply"
    # MGW-06: input_tokens normalized to total input (uncached 80 + cache_read 30 = 110)
    assert res.usage.input_tokens == 110
    assert res.usage.cached_tokens == 30

    evts = [e async for e in adapter.stream_chat(cfg, req)]
    assert "".join(e.data["delta"] for e in evts if e.event == "content_delta") == "Claude Streams"
    usage = next(e for e in evts if e.event == "usage")
    # MGW-06: streaming input_tokens normalized to total input (uncached 50 + cache_read 10 = 60)
    assert usage.data["input_tokens"] == 60 and usage.data["output_tokens"] == 9 and usage.data["cached_tokens"] == 10


@pytest.mark.asyncio
async def test_ollama_adapter_chat_ndjson_stream_and_embed() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/embed"):
            return httpx.Response(200, json={"embeddings": [[0.5, -0.5]], "prompt_eval_count": 7})
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            ndjson = [
                '{"message":{"content":"Local "},"done":false}',
                '{"message":{"content":"Ollama"},"done":true,"done_reason":"stop","prompt_eval_count":18,"eval_count":4}',
            ]
            return httpx.Response(200, text="\n".join(ndjson) + "\n")
        return httpx.Response(
            200,
            json={"model": "qwen2.5:7b", "message": {"content": "Ollama ready"}, "prompt_eval_count": 11, "eval_count": 6},
        )

    cfg = ProviderConnectionConfig(
        provider_type="ollama",
        endpoint="http://ollama.local:11434",
        model_name="qwen2.5:7b",
        api_key="",
        http_transport=httpx.MockTransport(_handler),
    )
    adapter = get_provider_adapter("ollama")
    req = UnifiedChatRequest(request_id="gwreq-ol", messages=[ChatMessage(role="user", content="hi")])
    res = await adapter.chat(cfg, req)
    assert res.content == "Ollama ready"
    assert res.usage.total_tokens == 17

    evts = [e async for e in adapter.stream_chat(cfg, req)]
    assert "".join(e.data["delta"] for e in evts if e.event == "content_delta") == "Local Ollama"

    emb = await adapter.embed(cfg, UnifiedEmbeddingRequest(request_id="gwreq-ol-e", inputs=["doc"]))
    assert emb.embeddings == [[0.5, -0.5]]


def test_fault_taxonomy_distinguishes_retryable_vs_billing_safe_timeout() -> None:
    e400 = classify_http_error(400, "invalid param", provider_type="openai")
    assert e400.category == GatewayErrorCategory.INVALID_REQUEST_ERROR
    assert not e400.retryable_same_model and not e400.allow_failover

    e401 = classify_http_error(401, "sk-secret1234567890 invalid", provider_type="openai")
    assert e401.category == GatewayErrorCategory.AUTH_ERROR
    assert not e401.retryable_same_model and e401.allow_failover
    assert "sk-secret1234567890" not in e401.message

    e_quota = classify_http_error(429, "insufficient_quota on billing account", provider_type="openai")
    assert e_quota.category == GatewayErrorCategory.QUOTA_ERROR
    assert not e_quota.retryable_same_model and e_quota.allow_failover

    e_transient = classify_http_error(429, "rate limit try again", provider_type="openai")
    assert e_transient.category == GatewayErrorCategory.RETRYABLE_TRANSIENT
    assert e_transient.retryable_same_model and e_transient.allow_failover

    e_conn = classify_transport_error(httpx.ConnectTimeout("connect timeout"), provider_type="openai")
    assert e_conn.category == GatewayErrorCategory.TIMEOUT_ERROR
    assert e_conn.retryable_same_model and e_conn.allow_failover

    e_read = classify_transport_error(httpx.ReadTimeout("read timeout"), provider_type="openai")
    assert e_read.category == GatewayErrorCategory.TIMEOUT_ERROR
    assert not e_read.retryable_same_model  # MUST NOT retry same model after request dispatched!
    assert e_read.allow_failover
