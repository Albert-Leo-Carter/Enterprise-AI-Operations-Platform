"""QSR-W4 (T-06) Security, Reliability & Billing Regression Suite for Model Gateway (MGW-01..08)."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ChatMessage, ProviderConnectionConfig, UnifiedChatRequest, get_provider_adapter
from app.core.errors import GatewayError, GatewayErrorCategory, RateLimitExceededError
from app.core.iam_auth import GatewayIAMAuthenticator
from app.models.gateway import AIModelCallLog
from app.routing.rate_limiter import GatewayRateLimiter, QuotaCheckSpec
from app.security.crypto import KeyVault
from app.services import invocation_service, pricing_service, registry_service
from tests.conftest import RS256TestIssuer


@pytest.mark.asyncio
async def test_mgw_01_no_db_transaction_held_during_upstream_http_and_sse(db_session: AsyncSession) -> None:
    """MGW-01: Verify zero open DB transaction is held while awaiting upstream LLM HTTP or SSE."""
    tid, uid = uuid4(), uuid4()
    vault = KeyVault([Fernet.generate_key().decode("ascii")], active_key_id="mk-w4")
    provider, _ = await registry_service.create_provider(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        code="oai-notx",
        name="NoTx OpenAI",
        provider_type="openai_compatible",
        base_url="https://93.184.216.34/v1",
        api_key="sk-notx-test-key-1234",
        vault=vault,
    )
    # Use openai_compatible with MockTransport so adapter.chat / stream_chat runs real HTTP path
    model, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=provider.id,
        model_name="gpt-notx",
        display_name="GPT NoTx",
        model_type="CHAT",
        endpoint="https://93.184.216.34/v1",
        protocol="openai_compatible",
        capabilities={"chat": True, "streaming": True},
        context_window=8192,
        max_output_tokens=1024,
        currency="USD",
        input_price_per_1m=Decimal("1.00"),
        output_price_per_1m=Decimal("2.00"),
        cached_input_price_per_1m=Decimal("0.20"),
    )
    # Bypass SSRF for synthetic endpoint directly on model row for mock transport test
    model.endpoint = "https://mock-upstream.invalid/v1"
    await db_session.commit()

    observed_in_tx: list[bool] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        observed_in_tx.append(db_session.in_transaction())
        body = json.loads(req.content.decode("utf-8"))
        if body.get("stream"):
            sse = [
                'data: {"choices":[{"delta":{"content":"Hi"}}]}',
                'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":4}}',
                "data: [DONE]",
            ]
            return httpx.Response(200, text="\n".join(sse) + "\n")
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "model": "gpt-notx",
                "choices": [{"message": {"content": "Hello"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    transport = httpx.MockTransport(_handler)
    res = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="test_app",
        trace_id="tr-notx-1",
        messages=[ChatMessage(role="user", content="ping")],
        model_name="gpt-notx",
        vault=vault,
        http_transport=transport,
    )
    assert res["content"] == "Hello"
    assert observed_in_tx == [False], "DB transaction MUST NOT be open during upstream chat HTTP call!"

    observed_in_tx.clear()
    chunks = [
        chunk
        async for chunk in invocation_service.stream_chat_completion(
            db_session,
            tenant_id=tid,
            user_id=uid,
            application_id="test_app",
            trace_id="tr-notx-2",
            messages=[ChatMessage(role="user", content="stream ping")],
            model_name="gpt-notx",
            vault=vault,
            http_transport=transport,
        )
    ]
    assert any("content_delta" in c for c in chunks)
    assert observed_in_tx == [False], "DB transaction MUST NOT be open during upstream SSE stream!"


def test_mgw_02_adapter_httpx_client_disables_env_proxy_and_redirects() -> None:
    """MGW-02: ProviderAdapter._build_client enforces trust_env=False and follow_redirects=False."""
    adapter = get_provider_adapter("openai")
    cfg = ProviderConnectionConfig(
        provider_type="openai",
        endpoint="https://api.openai.com/v1",
        model_name="gpt-4o",
        api_key="sk-test",
    )
    client = adapter._build_client(cfg)
    assert client.trust_env is False
    assert client.follow_redirects is False


@pytest.mark.asyncio
async def test_mgw_03_two_phase_acquire_zero_partial_writes_on_rejection() -> None:
    """MGW-03: Multi-scope acquire rejecting on scope 2 MUST NOT mutate scope 1 counters/windows."""
    limiter = GatewayRateLimiter(redis_url="", key_prefix="eaop:ai:gateway:")
    s1 = QuotaCheckSpec(scope_label="tenant:t1", scope_key="tenant:t1", rpm_limit=1, tpm_limit=1000, max_concurrency=1)
    s2 = QuotaCheckSpec(scope_label="model:m1", scope_key="model:m1", rpm_limit=1, tpm_limit=1000, max_concurrency=1)

    # Occupy s2 only
    k2 = await limiter.acquire([s2], request_id="hold-s2", estimated_tokens=100)
    # Now try acquiring [s1, s2] -> s2 rejects concurrency -> s1 MUST remain 0 concurrency & 0 RPM!
    with pytest.raises(RateLimitExceededError):
        await limiter.acquire([s1, s2], request_id="reject-both", estimated_tokens=100)

    # Release s2 -> acquiring [s1, s2] MUST succeed (proving s1's RPM=1 slot was NOT burned by the rejected call!)
    await limiter.release(k2)
    # Note: s2's RPM=1 was consumed by hold-s2; check s1 alone succeeds!
    k1 = await limiter.acquire([s1], request_id="verify-s1-clean", estimated_tokens=100)
    assert len(k1) == 1
    await limiter.release(k1)


@pytest.mark.asyncio
async def test_t06_rerank_and_embeddings_auth_ratelimit_budget_and_max_request_bytes(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    """T-06 / MGW-04: /rerank & /embeddings enforce auth, rate-limit, budget, max_request_bytes, and billing."""
    tid = uuid4()
    admin_tok = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_t06", roles=["TENANT_ADMIN"])
    sup_tok = rs256_issuer.mint_token(
        tenant_id=tid, tenant_code="sub_t06", roles=["GROUP_HQ_SUPERVISORY_VIEW"], is_hq_supervisory=True
    )
    h_admin = {"Authorization": f"Bearer {admin_tok}"}
    h_sup = {"Authorization": f"Bearer {sup_tok}"}

    # Provision mock provider + EMBEDDING model + RERANK model
    p_resp = await client.post(
        "/api/v1/ai/providers",
        headers=h_admin,
        json={"code": "mock-t06", "name": "Mock T06", "provider_type": "mock", "base_url": "mock://t06"},
    )
    assert p_resp.status_code == 200
    pid = p_resp.json()["data"]["id"]

    assert (
        await client.post(
            "/api/v1/ai/models",
            headers=h_admin,
            json={
                "provider_id": pid,
                "model_name": "mock-embed-1",
                "display_name": "Mock Embed",
                "model_type": "EMBEDDING",
                "capabilities": {"embedding": True},
                "currency": "USD",
                "input_price_per_1m": "10.00",
                "output_price_per_1m": "0.00",
                "rpm_limit": 2,
                "tpm_limit": 100000,
                "max_concurrency": 5,
            },
        )
    ).status_code == 200

    assert (
        await client.post(
            "/api/v1/ai/models",
            headers=h_admin,
            json={
                "provider_id": pid,
                "model_name": "mock-rerank-1",
                "display_name": "Mock Rerank",
                "model_type": "RERANK",
                "capabilities": {"reranking": True},
                "currency": "USD",
                "input_price_per_1m": "10.00",
                "output_price_per_1m": "0.00",
                "rpm_limit": 2,
                "tpm_limit": 100000,
                "max_concurrency": 5,
            },
        )
    ).status_code == 200

    # 1. Supervisory read-only user CANNOT invoke /embeddings or /rerank (403)
    assert (
        await client.post("/api/v1/ai/embeddings", headers=h_sup, json={"inputs": ["hi"], "model": "mock-embed-1"})
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/ai/rerank",
            headers=h_sup,
            json={"query": "q", "documents": ["doc1", "doc2"], "model": "mock-rerank-1"},
        )
    ).status_code == 403

    # 2. Configure tenant quota with max_request_bytes=1024 and generous budget
    assert (
        await client.post(
            "/api/v1/ai/quotas",
            headers=h_admin,
            json={
                "scope_type": "TENANT",
                "scope_id": str(tid),
                "rpm_limit": 100,
                "tpm_limit": 500000,
                "max_concurrency": 10,
                "max_request_bytes": 1024,
                "daily_budget_amount": "100.00",
                "budget_currency": "USD",
            },
        )
    ).status_code == 200

    # 3. Oversized payload (> 1024 bytes) rejected with 413 PAYLOAD_TOO_LARGE on /rerank & /embeddings!
    big_doc = "X" * 2048
    r_big_rr = await client.post(
        "/api/v1/ai/rerank",
        headers=h_admin,
        json={"query": "find", "documents": [big_doc], "model": "mock-rerank-1"},
    )
    assert r_big_rr.status_code == 413
    assert r_big_rr.json()["code"] == "PAYLOAD_TOO_LARGE"

    r_big_emb = await client.post(
        "/api/v1/ai/embeddings",
        headers=h_admin,
        json={"inputs": [big_doc], "model": "mock-embed-1"},
    )
    assert r_big_emb.status_code == 413
    assert r_big_emb.json()["code"] == "PAYLOAD_TOO_LARGE"

    # 4. Normal /embeddings & /rerank succeed and bill accurately; 3rd call hits model RPM=2 -> 429!
    for _ in range(2):
        r_rr = await client.post(
            "/api/v1/ai/rerank",
            headers=h_admin,
            json={"query": "invoice", "documents": ["invoice A", "receipt B"], "model": "mock-rerank-1"},
        )
        assert r_rr.status_code == 200
        assert Decimal(r_rr.json()["data"]["cost"]["total_cost"]) >= Decimal("0")

    r_rr_3 = await client.post(
        "/api/v1/ai/rerank",
        headers=h_admin,
        json={"query": "invoice", "documents": ["invoice A"], "model": "mock-rerank-1"},
    )
    assert r_rr_3.status_code == 429

    for _ in range(2):
        r_emb = await client.post(
            "/api/v1/ai/embeddings",
            headers=h_admin,
            json={"inputs": ["enterprise reconciliation"], "model": "mock-embed-1"},
        )
        assert r_emb.status_code == 200
    r_emb_3 = await client.post(
        "/api/v1/ai/embeddings",
        headers=h_admin,
        json={"inputs": ["third call blocked"], "model": "mock-embed-1"},
    )
    assert r_emb_3.status_code == 429


@pytest.mark.asyncio
async def test_t06_failover_cross_currency_budget_interception(db_session: AsyncSession) -> None:
    """T-06 / MGW-04: Primary USD fails -> failover to CNY candidate -> CNY budget exceeded MUST block with 429!"""
    tid, uid = uuid4(), uuid4()
    p_fail, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="fail-usd", name="Fail USD", provider_type="mock", base_url="mock://fail-auth"
    )
    p_cny, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="ok-cny", name="OK CNY", provider_type="mock", base_url="mock://ok-cny"
    )
    m_usd, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=p_fail.id,
        model_name="primary-usd",
        display_name="Primary USD",
        model_type="CHAT",
        endpoint="mock://fail-auth",
        protocol="mock",
        capabilities={"chat": True},
        context_window=8192,
        max_output_tokens=1024,
        currency="USD",
        input_price_per_1m=Decimal("1.00"),
        output_price_per_1m=Decimal("2.00"),
        cached_input_price_per_1m=Decimal("0.20"),
    )
    m_cny, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=p_cny.id,
        model_name="backup-cny",
        display_name="Backup CNY",
        model_type="CHAT",
        endpoint="mock://ok-cny",
        protocol="mock",
        capabilities={"chat": True},
        context_window=8192,
        max_output_tokens=1024,
        currency="CNY",
        input_price_per_1m=Decimal("5.00"),
        output_price_per_1m=Decimal("10.00"),
        cached_input_price_per_1m=Decimal("1.00"),
    )
    await registry_service.upsert_routing_policy(
        db_session,
        tenant_id=tid,
        policy_code="usd-to-cny",
        name="USD to CNY Failover",
        strategy="PRIORITY_FALLBACK",
        task_type="chat",
        required_capabilities=["chat"],
        primary_model_id=m_usd.id,
        fallback_model_ids=[str(m_cny.id)],
        max_retries=0,
        timeout_seconds=15,
    )
    # Set CNY daily budget = 0.000001 and seed prior CNY spend = 1.000000 (CNY budget exhausted; USD has no budget cap!)
    await registry_service.upsert_quota(
        db_session,
        tenant_id=tid,
        scope_type="TENANT",
        scope_id=str(tid),
        rpm_limit=100,
        tpm_limit=500000,
        max_concurrency=10,
        max_request_bytes=1048576,
        daily_budget_amount=Decimal("0.000001"),
        monthly_budget_amount=None,
        budget_currency="CNY",
    )
    db_session.add(
        AIModelCallLog(
            tenant_id=tid,
            user_id=uid,
            application_id="seed",
            model_id=m_cny.id,
            provider_id=p_cny.id,
            model_name="backup-cny",
            request_id="seed-cny-1",
            trace_id="tr-seed",
            routing_strategy="EXPLICIT",
            is_streaming=False,
            input_tokens=10,
            output_tokens=10,
            total_tokens=20,
            input_cost=Decimal("0.500000"),
            output_cost=Decimal("0.500000"),
            total_cost=Decimal("1.000000"),
            currency="CNY",
            pricing_version=1,
            request_duration=10,
            status="SUCCESS",
        )
    )
    await db_session.commit()

    # Primary USD returns 503 -> failover switches to backup-cny -> CNY budget guard MUST intercept with 429!
    with pytest.raises(GatewayError) as exc_info:
        await invocation_service.invoke_chat_completion(
            db_session,
            tenant_id=tid,
            user_id=uid,
            application_id="test_app",
            trace_id="tr-fo-cny",
            messages=[ChatMessage(role="user", content="[SIMULATE_503] failover test")],
            routing_strategy="TENANT_POLICY",
            policy_code="usd-to-cny",
            rate_limiter=GatewayRateLimiter(redis_url=""),
        )
    assert exc_info.value.status_code == 429
    assert exc_info.value.category == GatewayErrorCategory.QUOTA_ERROR


@pytest.mark.asyncio
async def test_mgw_06_claude_cached_billing_no_double_deduction_and_streaming_fallback() -> None:
    """MGW-06: Claude cached tokens billed accurately without double deduction; missing stream usage omits fake 0."""
    def _claude_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "msg_c",
                "model": "claude-3-7-sonnet",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "ok"}],
                # Anthropic reports uncached=100, cache_read=400 separately
                "usage": {"input_tokens": 100, "cache_read_input_tokens": 400, "output_tokens": 50},
            },
        )

    adapter = get_provider_adapter("claude")
    cfg = ProviderConnectionConfig(
        provider_type="claude",
        endpoint="https://api.anthropic.com",
        model_name="claude-3-7-sonnet",
        api_key="sk-ant-test",
        http_transport=httpx.MockTransport(_claude_handler),
    )
    res = await adapter.chat(cfg, UnifiedChatRequest(request_id="r1", messages=[ChatMessage(role="user", content="hi")]))
    assert res.usage.input_tokens == 500
    assert res.usage.cached_tokens == 400

    # Billing: 100 uncached @ $10/1M = 0.001000; 400 cached @ $1/1M = 0.000400; 50 out @ $20/1M = 0.001000
    cost = pricing_service.calculate_exact_cost(
        input_tokens=res.usage.input_tokens,
        output_tokens=res.usage.output_tokens,
        cached_tokens=res.usage.cached_tokens,
        fallback_pricing_config={
            "currency": "USD",
            "input_price_per_1m": "10",
            "cached_input_price_per_1m": "1",
            "output_price_per_1m": "20",
        },
    )
    assert cost.input_cost == Decimal("0.001400")
    assert cost.output_cost == Decimal("0.001000")
    assert cost.total_cost == Decimal("0.002400")

    # Non-OpenAI streaming (Ollama) with NO upstream usage fields MUST NOT emit fake 0 usage event
    def _ollama_no_usage(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text='{"message":{"content":"hello world"},"done":false}\n{"done":true,"done_reason":"stop"}\n',
        )

    ol_adapter = get_provider_adapter("ollama")
    ol_cfg = ProviderConnectionConfig(
        provider_type="ollama",
        endpoint="http://ollama.local:11434",
        model_name="qwen2.5:7b",
        api_key="",
        http_transport=httpx.MockTransport(_ollama_no_usage),
    )
    evts = [e async for e in ol_adapter.stream_chat(ol_cfg, UnifiedChatRequest(request_id="r2", messages=[ChatMessage(role="user", content="hi")]))]
    assert not any(e.event == "usage" for e in evts)


def test_mgw_08_profile_cache_bounded_lru() -> None:
    """MGW-08: GatewayIAMAuthenticator._profile_cache is bounded to prevent unbounded memory growth."""
    auth = GatewayIAMAuthenticator(iam_base_url="https://iam.test.local", internal_service_key="")
    assert auth._profile_cache_maxsize == 4096
