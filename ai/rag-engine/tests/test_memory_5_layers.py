"""Unit & security tests for 5-Layer Controlled Memory, PII redaction, TTL cleanup, privacy erase & M4 contract."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import update

from app.core.db import get_session_factory
from app.core.ids import utc_now
from app.core.redis_client import M6RedisStore, set_redis_store_for_tests
from app.models.rag_memory import AIMemory
from app.services.memory_service import build_m4_long_term_memory_provider


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_5_layer_memory_isolation_pii_redaction_and_governance(m6_env):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    t_user1 = m6_env["tokens"]["a_user1"]
    t_user2 = m6_env["tokens"]["a_user2"]

    # Layer 1: SHORT_TERM_SESSION (Redis eaop:ai:m6:mem:short:...)
    s_write = await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_user1),
        json={
            "memory_type": "SHORT_TERM_SESSION",
            "session_id": "sess-001",
            "content": "Current turn check phone 13912345678 and Bearer eyJhbGciOiJSUzI1NiJ9.abcdef123456.sig1234567890",
        },
    )
    assert s_write.status_code == 200
    s_data = s_write.json()["data"]
    assert "13912345678" not in s_data["content_redacted"]
    assert "[REDACTED_PHONE]" in s_data["content_redacted"]
    assert "eyJhbGciOiJSUzI1NiJ9" not in s_data["content_redacted"]

    # User1 sees own short-term session; User2 does NOT
    u1_short = await client.get(
        "/api/v1/ai/memories?memory_type=SHORT_TERM_SESSION&session_id=sess-001",
        headers=_auth(t_user1),
    )
    assert len(u1_short.json()["data"]) == 1
    u2_short = await client.get(
        "/api/v1/ai/memories?memory_type=SHORT_TERM_SESSION&session_id=sess-001",
        headers=_auth(t_user2),
    )
    assert u2_short.json()["data"] == []

    # Layer 2: LONG_TERM_USER strictly isolated to owner_user_id within same tenant
    lt_write = await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_user1),
        json={
            "memory_type": "LONG_TERM_USER",
            "category": "PREFERENCE",
            "content": "Prefer CNY currency breakdown with sk-secretkey1234567890abcd stripped.",
        },
    )
    assert lt_write.status_code == 200
    lt_id = lt_write.json()["data"]["id"]
    assert "sk-secretkey" not in lt_write.json()["data"]["content_redacted"]
    assert "[REDACTED_KEY]" in lt_write.json()["data"]["content_redacted"]

    # User2 cannot list, retrieve, or delete User1's LONG_TERM_USER memory
    u2_list = await client.get("/api/v1/ai/memories?memory_type=LONG_TERM_USER", headers=_auth(t_user2))
    assert u2_list.json()["data"] == []
    u2_ret = await client.post(
        "/api/v1/ai/memories/retrieve",
        headers=_auth(t_user2),
        json={"query": "CNY currency breakdown", "memory_types": ["LONG_TERM_USER"]},
    )
    assert u2_ret.json()["data"] == []
    u2_del = await client.delete(f"/api/v1/ai/memories/{lt_id}", headers=_auth(t_user2))
    assert u2_del.status_code == 403

    # Layer 5: ENTERPRISE_KNOWLEDGE requires admin approval (operator -> 403, admin -> 200)
    op_promote = await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_user1),
        json={"memory_type": "ENTERPRISE_KNOWLEDGE", "category": "SOP", "content": "Approved SOP rule."},
    )
    assert op_promote.status_code == 403

    adm_promote = await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_admin),
        json={
            "memory_type": "ENTERPRISE_KNOWLEDGE",
            "category": "SOP",
            "source_type": "APPROVED_CASE",
            "content": "Approved ReconcileX month-end closing checklist.",
        },
    )
    assert adm_promote.status_code == 200
    assert adm_promote.json()["data"]["approved_by"] == str(m6_env["user_ids"]["a_admin"])


@pytest.mark.asyncio
async def test_memory_ttl_cleanup_privacy_erasure_and_m4_contract(m6_env):
    client = m6_env["client"]
    t_admin = m6_env["tokens"]["a_admin"]
    t_user1 = m6_env["tokens"]["a_user1"]
    t_user2 = m6_env["tokens"]["a_user2"]

    # Write AGENT_RUN & LONG_TERM_USER memories for User1
    r1 = await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_user1),
        json={
            "memory_type": "AGENT_RUN",
            "agent_id": str(uuid4()),
            "content": "ReconcileX batch #77 completed with zero variance.",
        },
    )
    mem_id = r1.json()["data"]["id"]

    await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_user1),
        json={
            "memory_type": "LONG_TERM_USER",
            "content": "User1 always inspects SAP GL account 100201 first.",
        },
    )
    await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_user1),
        json={
            "memory_type": "SHORT_TERM_SESSION",
            "session_id": "sess-erase",
            "content": "Temporary context to erase.",
        },
    )

    # Verify M4 LongTermMemoryInterface contract implementation
    async with get_session_factory()() as session:
        provider = build_m4_long_term_memory_provider(session)
        recalled = await provider.retrieve_relevant(
            tenant_id=m6_env["tenant_ids"]["tenant_a"],
            user_id=m6_env["user_ids"]["a_user1"],
            agent_id=uuid4(),
            query="SAP GL account 100201",
            limit=5,
        )
        assert any("100201" in item for item in recalled)

    # Force AGENT_RUN memory to be expired and trigger TTL cleanup
    async with get_session_factory()() as session:
        await session.execute(
            update(AIMemory)
            .where(AIMemory.id == uuid4() if not mem_id else AIMemory.memory_type == "AGENT_RUN")
            .values(expires_at=utc_now() - timedelta(minutes=5))
        )
        await session.commit()

    clean_resp = await client.post("/api/v1/ai/memories/cleanup", headers=_auth(t_admin))
    assert clean_resp.status_code == 200
    assert clean_resp.json()["data"]["purged_count"] == 1

    # Non-admin User2 cannot erase User1's memories (403)
    forbid_erase = await client.post(
        "/api/v1/ai/memories/erase",
        headers=_auth(t_user2),
        json={"target_user_id": str(m6_env["user_ids"]["a_user1"])},
    )
    assert forbid_erase.status_code == 403

    # User1 erases own memories (both PG16 & Redis)
    erase_resp = await client.post(
        "/api/v1/ai/memories/erase",
        headers=_auth(t_user1),
        json={"reason": "GDPR right to be forgotten"},
    )
    assert erase_resp.status_code == 200
    assert erase_resp.json()["data"]["erased_pg_count"] >= 1
    assert erase_resp.json()["data"]["erased_redis_keys"] >= 1

    # Confirm User1 has zero remaining memories
    rem = await client.get("/api/v1/ai/memories", headers=_auth(t_user1))
    assert rem.json()["data"] == []


@pytest.mark.asyncio
async def test_short_term_memory_redis_fail_closed(m6_env, monkeypatch):
    client = m6_env["client"]
    t_user1 = m6_env["tokens"]["a_user1"]

    # Disable test in-memory fallback and point Redis to unreachable port -> must Fail-Closed with 503
    monkeypatch.setenv("ALLOW_IN_MEMORY_REDIS_FOR_TESTS", "false")
    from app.core.config import clear_settings_cache
    clear_settings_cache()
    set_redis_store_for_tests(M6RedisStore(redis_url="redis://127.0.0.1:1/1"))

    resp = await client.post(
        "/api/v1/ai/memories",
        headers=_auth(t_user1),
        json={"memory_type": "SHORT_TERM_SESSION", "session_id": "s1", "content": "fail closed test"},
    )
    assert resp.status_code == 503
    assert resp.json()["code"] == "EAOP_M6_REDIS_UNAVAILABLE"
