"""EAOP BQR-C Regression Suite for Model Gateway (AI05: zero billing on pre-output streaming rejection)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ChatMessage
from app.models.gateway import AIModelCallLog, AITenantQuota
from app.routing.rate_limiter import GatewayRateLimiter
from app.services import invocation_service, registry_service
from tests.conftest import parse_sse_events


@pytest.mark.asyncio
async def test_ai05_streaming_upstream_rejection_before_output_records_zero_cost_and_preserves_budget(
    db_session: AsyncSession,
) -> None:
    """AI05: If upstream rejects an SSE stream BEFORE any content is emitted, record 0 tokens and 0 cost,
    and do NOT deduct from tenant daily/monthly budget; whereas mid-stream drop after partial output still bills partial."""
    tid = uuid4()
    uid = uuid4()
    prov, _ = await registry_service.create_provider(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        code="openai-ai05",
        name="OpenAI AI05",
        provider_type="openai",
        base_url="https://93.184.216.34/v1",
        api_key="sk-test-ai05-key",
    )
    model, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=prov.id,
        model_name="gpt-4o-ai05",
        display_name="GPT-4o AI05",
        model_type="CHAT",
        endpoint="https://93.184.216.34/v1/chat/completions",
        protocol="openai_compatible",
        capabilities={"chat": True, "streaming": True},
        context_window=128000,
        max_output_tokens=4096,
        currency="USD",
        input_price_per_1m=Decimal("10.000000"),
        output_price_per_1m=Decimal("30.000000"),
        cached_input_price_per_1m=Decimal("0"),
    )

    # Set a tight daily USD budget so that a single erroneously billed request would exhaust it
    db_session.add(
        AITenantQuota(
            tenant_id=tid,
            scope_type="TENANT",
            scope_id=str(tid),
            rpm_limit=100,
            tpm_limit=100000,
            max_concurrency=10,
            daily_budget_amount=Decimal("0.000100"),
            budget_currency="USD",
            is_active=True,
        )
    )
    await db_session.commit()

    # 1. Upstream immediately rejects with HTTP 401/429 BEFORE emitting any output
    def _reject_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=429,
            json={"error": {"message": "Upstream rate limit exceeded before generation"}},
        )

    limiter = GatewayRateLimiter(redis_url="")
    chunks: list[str] = []
    async for chunk in invocation_service.stream_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="eaop_console",
        trace_id="tr-ai05-reject",
        messages=[ChatMessage(role="user", content="A" * 400)],  # ~100 estimated input tokens -> would be $0.001 > budget!
        model_name=model.model_name,
        rate_limiter=limiter,
        http_transport=httpx.MockTransport(_reject_handler),
    ):
        chunks.append(chunk)

    events = parse_sse_events("".join(chunks))
    assert any(name == "error" for name, _ in events)
    assert not any(name == "content_delta" for name, _ in events)

    logs = (
        await db_session.scalars(
            select(AIModelCallLog).where(AIModelCallLog.tenant_id == tid).order_by(AIModelCallLog.created_at.asc())
        )
    ).all()
    assert len(logs) == 1
    rej_log = logs[0]
    assert rej_log.status == "FAILED"
    assert rej_log.input_tokens == 0
    assert rej_log.output_tokens == 0
    assert rej_log.total_tokens == 0
    assert rej_log.input_cost == Decimal("0.000000")
    assert rej_log.output_cost == Decimal("0.000000")
    assert rej_log.total_cost == Decimal("0.000000")

    # 2. Because rejected stream recorded 0 cost, tenant daily budget is NOT exhausted and a follow-up call still passes budget check!
    sse_ok_body = (
        'data: {"id":"cmpl-1","choices":[{"delta":{"content":"Hi"}}]}\n\n'
        'data: {"id":"cmpl-1","choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":1,"total_tokens":6}}\n\n'
        "data: [DONE]\n\n"
    )

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            headers={"content-type": "text/event-stream"},
            content=sse_ok_body.encode("utf-8"),
        )

    ok_chunks: list[str] = []
    async for chunk in invocation_service.stream_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="eaop_console",
        trace_id="tr-ai05-ok",
        messages=[ChatMessage(role="user", content="Hi")],
        model_name=model.model_name,
        rate_limiter=limiter,
        http_transport=httpx.MockTransport(_ok_handler),
    ):
        ok_chunks.append(chunk)

    ok_events = parse_sse_events("".join(ok_chunks))
    assert any(name == "content_delta" for name, _ in ok_events)
    assert any(name == "message_complete" for name, _ in ok_events)
