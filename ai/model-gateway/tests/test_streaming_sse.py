"""Category 12: Unified 5-event SSE streaming, disconnect cleanup, mid-stream error, and guaranteed usage logging."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ChatMessage
from app.models.gateway import AIModelCallLog
from app.routing.rate_limiter import GatewayRateLimiter
from app.services import invocation_service, registry_service
from tests.conftest import RS256TestIssuer, parse_sse_events


@pytest.mark.asyncio
async def test_sse_streaming_http_contract_and_ledger_persistence(
    client: AsyncClient, db_session: AsyncSession, rs256_issuer: RS256TestIssuer
) -> None:
    tid = uuid4()
    tok = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_sse", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    p_resp = await client.post(
        "/api/v1/ai/providers",
        headers=headers,
        json={"code": "mock-sse", "name": "Mock SSE", "provider_type": "mock", "base_url": "mock://sse"},
    )
    assert p_resp.status_code == 200
    pid = p_resp.json()["data"]["id"]

    m_resp = await client.post(
        "/api/v1/ai/models",
        headers=headers,
        json={
            "provider_id": pid,
            "model_name": "mock-stream-model",
            "display_name": "Mock Stream",
            "model_type": "CHAT",
            "currency": "USD",
            "input_price_per_1m": "2.000000",
            "output_price_per_1m": "6.000000",
        },
    )
    assert m_resp.status_code == 200

    # 1. Normal SSE stream emits message_start -> content_delta* -> usage -> message_complete
    sse_resp = await client.post(
        "/api/v1/ai/chat/completions",
        headers=headers,
        json={"model": "mock-stream-model", "stream": True, "messages": [{"role": "user", "content": "Stream hello"}]},
    )
    assert sse_resp.status_code == 200
    assert "text/event-stream" in sse_resp.headers["content-type"]

    events = parse_sse_events(sse_resp.text)
    names = [name for name, _ in events]
    assert names[0] == "message_start"
    assert "content_delta" in names
    assert "usage" in names
    assert names[-1] == "message_complete"

    usage_payload = next(data for name, data in events if name == "usage")
    assert usage_payload["currency"] == "USD"
    assert Decimal(usage_payload["total_cost"]) > Decimal("0")

    # Verify call log persisted with is_streaming=True and exact token usage
    logs = (await db_session.scalars(select(AIModelCallLog).where(AIModelCallLog.tenant_id == tid))).all()
    assert len(logs) == 1
    assert logs[0].is_streaming is True
    assert logs[0].status == "SUCCESS"
    assert logs[0].total_tokens == usage_payload["total_tokens"]

    # 2. Mid-stream error emits `error` event and still persists FAILED log with partial token accounting
    err_resp = await client.post(
        "/api/v1/ai/chat/completions",
        headers=headers,
        json={
            "model": "mock-stream-model",
            "stream": True,
            "messages": [{"role": "user", "content": "__SIMULATE_STREAM_ERROR__ midstream"}],
        },
    )
    assert err_resp.status_code == 200
    err_events = parse_sse_events(err_resp.text)
    err_names = [name for name, _ in err_events]
    assert "error" in err_names

    logs_after = (
        await db_session.scalars(
            select(AIModelCallLog).where(AIModelCallLog.tenant_id == tid).order_by(AIModelCallLog.created_at.asc())
        )
    ).all()
    assert len(logs_after) == 2
    assert logs_after[1].status == "FAILED"
    assert logs_after[1].error_category == "RETRYABLE_TRANSIENT"
    assert logs_after[1].output_tokens > 0  # Partial streamed tokens still accounted!


@pytest.mark.asyncio
async def test_sse_client_disconnect_releases_concurrency_and_logs_cancelled(db_session: AsyncSession) -> None:
    tid = uuid4()
    uid = uuid4()
    prov, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="mock-disc", name="Mock Disc", provider_type="mock", base_url="mock://disc"
    )
    model, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=prov.id,
        model_name="mock-disc-model",
        display_name="Mock Disc",
        model_type="CHAT",
        endpoint=None,
        protocol=None,
        capabilities={"chat": True, "streaming": True},
        context_window=8192,
        max_output_tokens=1024,
        currency="USD",
        input_price_per_1m=Decimal("1.0"),
        output_price_per_1m=Decimal("2.0"),
        cached_input_price_per_1m=Decimal("0"),
        max_concurrency=1,
    )

    limiter = GatewayRateLimiter(redis_url="")
    checks = {"count": 0}

    async def _disconnect_after_two() -> bool:
        checks["count"] += 1
        return checks["count"] >= 3

    emitted = []
    async for chunk in invocation_service.stream_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="eaop_console",
        trace_id="tr-disc",
        messages=[ChatMessage(role="user", content="Cancel me halfway")],
        model_name=model.model_name,
        is_disconnected=_disconnect_after_two,
        rate_limiter=limiter,
    ):
        emitted.append(chunk)

    assert len(emitted) >= 2
    # Concurrency slot MUST be released back to 0 even on abrupt disconnect
    assert all(v == 0 for v in limiter._mem_concurrency.values())

    log = await db_session.scalar(select(AIModelCallLog).where(AIModelCallLog.tenant_id == tid))
    assert log is not None
    assert log.status == "CANCELLED"
    assert log.error_category == "STREAM_CANCELLED"
    assert log.total_tokens > 0
