"""Categories 13, 14, 15, 16 & 17: Idempotency, Concurrency, Redis Lease Safety, Timeout, Cancel & Worker Recovery."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.models.agent import AgentRun
from app.runtime.coordinator import RunCoordinator
from app.runtime.state_machine import AgentRunStatus
from tests.conftest import MockModelGatewayTransport, RS256TestIssuer


@pytest.mark.asyncio
async def test_idempotent_submission_prevents_duplicate_runs(
    client: AsyncClient, rs256_issuer: RS256TestIssuer, mock_gateway: MockModelGatewayTransport
) -> None:
    tid = uuid4()
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_idem", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}", "Idempotency-Key": "idem-order-9988"}

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers={"Authorization": f"Bearer {tok}"},
            json={"agent_code": "idem_agent", "agent_name": "Idempotent Agent"},
        )
    ).json()["data"]["agent_id"]

    r1 = await client.post("/api/v1/ai/runs", headers=headers, json={"agent_id": aid, "prompt": "Execute once"})
    r2 = await client.post("/api/v1/ai/runs", headers=headers, json={"agent_id": aid, "prompt": "Execute once"})
    assert r1.status_code == 200 and r2.status_code == 200
    d1, d2 = r1.json()["data"], r2.json()["data"]
    assert d1["run_id"] == d2["run_id"]
    assert d1["idempotent_reused"] is False
    assert d2["idempotent_reused"] is True
    # Model Gateway was called EXACTLY ONCE despite duplicate submission!
    assert len(mock_gateway.calls) == 1


@pytest.mark.asyncio
async def test_concurrent_runs_lease_fencing_and_redis_prefix_safety() -> None:
    coord = RunCoordinator(redis_url="", key_prefix="eaop:ai:agent:")
    tid = uuid4()
    aid = uuid4()
    rid1 = uuid4()
    rid2 = uuid4()

    # Acquire lease for run1 with max_agent_concurrency=1
    lease1 = await coord.acquire_run_lease(
        tenant_id=tid, agent_id=aid, run_id=rid1, worker_id="w1", ttl_seconds=30, max_agent_concurrency=1
    )
    assert lease1.lock_key.startswith("eaop:ai:agent:lock:")
    assert lease1.fencing_token == 1

    # Duplicate lease on same run blocked
    with pytest.raises(ConflictError):
        await coord.acquire_run_lease(tenant_id=tid, agent_id=aid, run_id=rid1, worker_id="w2", ttl_seconds=30)

    # Second concurrent run for same agent blocked by max_agent_concurrency=1
    with pytest.raises(ConflictError):
        await coord.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=rid2, worker_id="w2", ttl_seconds=30, max_agent_concurrency=1
        )

    assert await coord.heartbeat_lease(lease1) is True
    await coord.release_run_lease(lease1)

    # Re-acquiring increments monotonic fencing_token to 2
    lease1_v2 = await coord.acquire_run_lease(
        tenant_id=tid, agent_id=aid, run_id=rid1, worker_id="w2", ttl_seconds=30, max_agent_concurrency=1
    )
    assert lease1_v2.fencing_token == 2
    await coord.release_run_lease(lease1_v2)


@pytest.mark.asyncio
async def test_cancel_pause_timeout_and_stale_worker_recovery(
    client: AsyncClient, db_session: AsyncSession, rs256_issuer: RS256TestIssuer
) -> None:
    tid = uuid4()
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_rec", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}

    # Register slow_probe tool with 1s timeout to test tool timeout
    assert (
        await client.post(
            "/api/v1/ai/tools",
            headers=headers,
            json={
                "tool_name": "slow_probe",
                "tool_type": "FUNCTION_CALLING",
                "description": "Slow tool for timeout test",
                "permissions": ["ai:agent:run"],
                "timeout_seconds": 1,
            },
        )
    ).status_code == 200

    aid = (
        await client.post(
            "/api/v1/ai/agents",
            headers=headers,
            json={
                "agent_code": "recovery_agent",
                "agent_name": "Recovery Agent",
                "tool_permissions": ["slow_probe"],
            },
        )
    ).json()["data"]["agent_id"]

    # 1. Tool timeout recorded cleanly in agent_tool_calls without crashing engine
    t_run = await client.post(
        "/api/v1/ai/runs",
        headers=headers,
        json={"agent_id": aid, "prompt": 'Probe [CALL_TOOL:slow_probe:{"sleep_seconds":2.0}]'},
    )
    assert t_run.status_code == 200
    t_calls = (await client.get(f"/api/v1/ai/runs/{t_run.json()['data']['run_id']}/tool-calls", headers=headers)).json()["data"]
    assert len(t_calls) == 1 and t_calls[0]["status"] == "TIMEOUT"

    # 2. Create READY run (auto_start=False) -> Cancel cleanly transitions READY -> CANCELLED
    ready_run = (
        await client.post(
            "/api/v1/ai/runs",
            headers=headers,
            json={"agent_id": aid, "prompt": "Cancel before start", "auto_start": False},
        )
    ).json()["data"]
    assert ready_run["status"] == "READY"
    cancelled = await client.post(f"/api/v1/ai/runs/{ready_run['run_id']}/cancel", headers=headers)
    assert cancelled.status_code == 200 and cancelled.json()["data"]["status"] == "CANCELLED"

    # 3. Worker Crash Recovery: simulate a run stuck in RUNNING with expired lease + persisted checkpoint
    base_run = (
        await client.post(
            "/api/v1/ai/runs",
            headers=headers,
            json={"agent_id": aid, "prompt": "Simulate crashed worker mid-run"},
        )
    ).json()["data"]
    row = await db_session.get(AgentRun, UUID(base_run["run_id"]))
    assert row is not None
    old_fence = row.fencing_token
    row.status = AgentRunStatus.RUNNING
    row.lease_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    row.completed_at = None
    await db_session.commit()

    rec = await client.post("/api/v1/ai/runs/recover-stale", headers=headers)
    assert rec.status_code == 200
    rec_data = rec.json()["data"]
    assert rec_data["recovered_count"] == 1
    assert rec_data["runs"][0]["status"] == "SUCCEEDED"
    assert rec_data["runs"][0]["fencing_token"] > old_fence  # Stale worker fenced out!

    # 4. Concurrent API submissions succeed cleanly without race errors
    batch = await asyncio.gather(
        *(
            client.post("/api/v1/ai/runs", headers=headers, json={"agent_id": aid, "prompt": f"Concurrent task #{i}"})
            for i in range(4)
        )
    )
    assert all(r.status_code == 200 and r.json()["data"]["status"] == "SUCCEEDED" for r in batch)


@pytest.mark.asyncio
async def test_redis_lua_lease_safety_and_run_timeout_status(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    """Verify Redis distributed lock enforces TTL, safe owner_token Lua release, and zero FLUSHDB/FLUSHALL."""

    class _FakeRedis:
        def __init__(self) -> None:
            self.kv: dict[str, str] = {}
            self.ttls: dict[str, int] = {}
            self.counters: dict[str, int] = {}

        async def set(self, k: str, val: str, nx: bool = False, ex: int | None = None) -> bool:
            if nx and k in self.kv:
                return False
            self.kv[k] = str(val)
            if ex is not None:
                self.ttls[k] = ex
            return True

        async def incr(self, k: str) -> int:
            self.counters[k] = self.counters.get(k, 0) + 1
            return self.counters[k]

        async def decr(self, k: str) -> int:
            self.counters[k] = self.counters.get(k, 0) - 1
            return self.counters[k]

        async def expire(self, k: str, sec: int) -> bool:
            self.ttls[k] = sec
            return True

        async def eval(self, script: str, _numkeys: int, key: str, owner: str, *extra: str) -> int:
            if self.kv.get(key) != owner:
                return 0
            if "del" in script:
                del self.kv[key]
                return 1
            if "expire" in script and extra:
                self.ttls[key] = int(extra[0])
                return 1
            return 0

        async def flushdb(self) -> None:  # pragma: no cover
            raise AssertionError("FLUSHDB must NEVER be called!")

        async def flushall(self) -> None:  # pragma: no cover
            raise AssertionError("FLUSHALL must NEVER be called!")

    fake = _FakeRedis()
    coord = RunCoordinator(redis_url="", key_prefix="eaop:ai:agent:")
    coord._redis = fake  # type: ignore[assignment]
    coord._get_redis = lambda: fake  # type: ignore[method-assign]

    tid, aid, rid = uuid4(), uuid4(), uuid4()
    lease = await coord.acquire_run_lease(tenant_id=tid, agent_id=aid, run_id=rid, worker_id="w-redis", ttl_seconds=20)
    assert all(k.startswith("eaop:ai:agent:") for k in list(fake.kv.keys()) + list(fake.counters.keys()))
    assert all(ttl > 0 for ttl in fake.ttls.values())
    assert await coord.heartbeat_lease(lease) is True

    # Stale worker with wrong owner_token CANNOT release or steal active lock!
    wrong_lease = type(lease)(
        run_id=lease.run_id,
        lock_key=lease.lock_key,
        owner_token="stale-worker:wrong",
        fencing_token=lease.fencing_token,
        ttl_seconds=20,
        concurrency_keys=(),
    )
    await coord.release_run_lease(wrong_lease)
    assert lease.lock_key in fake.kv  # Active owner's lock STILL intact!

    # Legitimate owner releases safely
    await coord.release_run_lease(lease)
    assert lease.lock_key not in fake.kv

    # Verify Run-level TIMEOUT transition when agent run exceeds timeout_seconds
    tok, _ = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_to", roles=["TENANT_ADMIN"])
    headers = {"Authorization": f"Bearer {tok}"}
    assert (
        await client.post(
            "/api/v1/ai/tools",
            headers=headers,
            json={
                "tool_name": "slow_probe",
                "tool_type": "FUNCTION_CALLING",
                "description": "Slow tool",
                "permissions": ["ai:agent:run"],
                "timeout_seconds": 10,
            },
        )
    ).status_code == 200
    agent_id = (
        await client.post(
            "/api/v1/ai/agents",
            headers=headers,
            json={
                "agent_code": "timeout_agent",
                "agent_name": "Timeout Agent",
                "tool_permissions": ["slow_probe"],
                "configuration": {"max_steps": 6, "timeout_seconds": 5},
            },
        )
    ).json()["data"]["agent_id"]

    # Force a 5.2s slow tool inside a 5s run -> next node check immediately transitions run to TIMEOUT!
    res = await client.post(
        "/api/v1/ai/runs",
        headers=headers,
        json={
            "agent_id": agent_id,
            "prompt": 'Trigger run timeout [CALL_TOOL:slow_probe:{"sleep_seconds":5.2}]',
            "timeout_seconds": 5,
        },
    )
    assert res.status_code == 200
    assert res.json()["data"]["status"] == "TIMEOUT"


@pytest.mark.asyncio
async def test_tool_receipt_idempotency_prevents_duplicate_side_effects_on_recovery(
    db_session: AsyncSession, monkeypatch
) -> None:
    """Section 4 (#4/#6): Replaying tool execution on recovery reuses SUCCEEDED receipt with zero duplicate calls."""
    import socket
    import httpx
    from app.core.iam_auth import AgentIdentity
    from app.models.agent import AgentTool
    from app.tools.executor import ToolExecutor

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda _h, p, **_kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", p))],
    )

    tid = uuid4()
    uid = uuid4()
    aid = uuid4()
    rid = uuid4()
    seen_calls: list[dict[str, str]] = []

    def _handler(req: httpx.Request) -> httpx.Response:
        seen_calls.append({"url": str(req.url), "idem": req.headers.get("X-Idempotency-Key", "")})
        return httpx.Response(200, json={"voucher_no": "VCH-2026-001", "posted": True})

    tool = AgentTool(
        tenant_id=tid,
        tool_name="erp_voucher_post",
        tool_type="INTERNAL_REST",
        description="Idempotent ERP voucher posting endpoint",
        execution_config={"endpoint": "https://erp.eaop.example/api/v1/vouchers", "method": "POST"},
        permissions=["ai:agent:run"],
        risk_level="LOW",
        enabled=True,
        created_by=uid,
    )
    db_session.add(tool)
    await db_session.commit()

    identity = AgentIdentity(
        user_id=uid,
        tenant_id=tid,
        tenant_code="sub_idem_tool",
        tenant_type="SUBSIDIARY",
        email="ops@sub.internal",
        display_name="Ops",
        roles=frozenset({"TENANT_ADMIN"}),
        permissions=frozenset({"ai:agent:run"}),
        is_hq_supervisory=False,
        application_id="eaop_console",
        trace_id="trace-idem-tool-1",
        raw_bearer_token="tok-dummy",
    )
    executor = ToolExecutor(http_transport=httpx.MockTransport(_handler))
    args = {"order_no": "ORD-9001", "amount": "1200.00"}

    # First execution hits downstream HTTP endpoint with deterministic X-Idempotency-Key
    r1 = await executor.execute_authorized_tool(
        db_session,
        tool=tool,
        identity=identity,
        args=args,
        run_id=rid,
        agent_id=aid,
        step_number=1,
        tool_call_id="call_voucher_1",
    )
    await db_session.commit()
    assert r1.status == "SUCCEEDED"
    assert r1.reused_from_receipt is False
    assert r1.output["voucher_no"] == "VCH-2026-001"
    assert len(seen_calls) == 1
    assert seen_calls[0]["idem"] == f"eaop-tool:{rid}:1:call_voucher_1"

    # Simulated worker crash recovery replaying the same step/tool/args: MUST reuse receipt, ZERO 2nd HTTP call!
    r2 = await executor.execute_authorized_tool(
        db_session,
        tool=tool,
        identity=identity,
        args=args,
        run_id=rid,
        agent_id=aid,
        step_number=1,
        tool_call_id="call_voucher_1",
    )
    assert r2.status == "SUCCEEDED"
    assert r2.reused_from_receipt is True
    assert r2.output == r1.output
    assert len(seen_calls) == 1  # Strictly zero duplicate side effects!


@pytest.mark.asyncio
async def test_stale_worker_release_never_decrements_active_concurrency_and_fencing_floor() -> None:
    """C1 hardening: stale owner release must return False & preserve active concurrency; fencing floor must hold."""
    coord_mem = RunCoordinator(redis_url="", key_prefix="eaop:ai:agent:")
    tid, aid, rid = uuid4(), uuid4(), uuid4()

    lease = await coord_mem.acquire_run_lease(
        tenant_id=tid, agent_id=aid, run_id=rid, worker_id="active-w", ttl_seconds=30, max_agent_concurrency=1
    )
    stale = type(lease)(
        run_id=lease.run_id,
        lock_key=lease.lock_key,
        owner_token="stale-w:expired",
        fencing_token=lease.fencing_token,
        ttl_seconds=30,
        concurrency_keys=lease.concurrency_keys,
    )
    # Stale release MUST return False and MUST NOT decrement active concurrency counter!
    assert await coord_mem.release_run_lease(stale) is False
    # Because active concurrency is still 1/1, a 2nd run for the same agent MUST STILL be blocked!
    with pytest.raises(ConflictError):
        await coord_mem.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=uuid4(), worker_id="intruder-w", ttl_seconds=30, max_agent_concurrency=1
        )
    assert await coord_mem.release_run_lease(lease) is True

    # Simulate cold restart (empty memory) with DB min_fencing_token=10 -> must return 11
    coord_mem.reset_memory_for_tests()
    recovered = await coord_mem.acquire_run_lease(
        tenant_id=tid, agent_id=aid, run_id=rid, worker_id="rec-w", ttl_seconds=30, min_fencing_token=10
    )
    assert recovered.fencing_token == 11
    assert await coord_mem.release_run_lease(recovered) is True

    # Verify disconnect -> reset_connection -> reconnect transition on mocked Redis client
    from redis.exceptions import ConnectionError as RedisConnError

    class _DroppingRedis:
        def __init__(self, alive: bool) -> None:
            self.alive = alive
            self.closed = False

        async def ping(self) -> bool:
            if not self.alive:
                raise RedisConnError("Redis restarting")
            return True

        async def aclose(self) -> None:
            self.closed = True

    c_down1, c_down2, c_up = _DroppingRedis(False), _DroppingRedis(False), _DroppingRedis(True)
    pool = [c_down1, c_down2, c_up]
    idx = {"i": 0}
    coord_r = RunCoordinator(redis_url="redis://127.0.0.1:6391/2", key_prefix="eaop:ai:agent:")

    def _get():
        if coord_r._redis is None:
            coord_r._redis = pool[min(idx["i"], len(pool) - 1)]
            idx["i"] += 1
        return coord_r._redis

    coord_r._get_redis = _get  # type: ignore[method-assign]
    assert await coord_r.check_health() == {"status": "degraded", "connected": False}
    assert c_down1.closed is True and c_down2.closed is True
    assert await coord_r.check_health() == {"status": "ok", "connected": True}


@pytest.mark.asyncio
@pytest.mark.skipif(not __import__("os").getenv("AI_REDIS7_TEST_URL"), reason="Live Redis 7 test requires AI_REDIS7_TEST_URL")
async def test_live_redis7_lua_lease_ttl_fencing_and_isolation() -> None:
    """Verify live Redis 7 Lua atomic release/renew, bounded TTL expiry, fencing token, race safety, and prefix isolation."""
    import os

    redis_url = os.environ["AI_REDIS7_TEST_URL"]
    coord = RunCoordinator(redis_url=redis_url, key_prefix="eaop:ai:agent:")
    tid, aid, rid, race_rid = uuid4(), uuid4(), uuid4(), uuid4()
    r = coord._get_redis()
    assert r is not None

    try:
        assert await coord.check_health() == {"status": "ok", "connected": True}

        # 1. Acquire lock with bounded TTL & verify key prefix + real Redis TTL
        lease1 = await coord.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=rid, worker_id="ci-worker-1", ttl_seconds=6
        )
        assert lease1.lock_key.startswith("eaop:ai:agent:lock:")
        assert lease1.fencing_token == 1
        ttl1 = await r.ttl(lease1.lock_key)
        assert 1 <= ttl1 <= 6

        # 2. Concurrent worker acquire blocked by real Redis SET NX
        with pytest.raises(ConflictError):
            await coord.acquire_run_lease(
                tenant_id=tid, agent_id=aid, run_id=rid, worker_id="ci-worker-2", ttl_seconds=6
            )

        # 3. Real Redis Lua _LUA_SAFE_RENEW heartbeat succeeds for active owner
        assert await coord.heartbeat_lease(lease1) is True

        # 4. Stale worker with wrong owner_token CANNOT release active lock OR decrement active concurrency counters!
        stale_lease = type(lease1)(
            run_id=lease1.run_id,
            lock_key=lease1.lock_key,
            owner_token="stale-worker:forged",
            fencing_token=lease1.fencing_token,
            ttl_seconds=6,
            concurrency_keys=lease1.concurrency_keys,
        )
        assert await coord.release_run_lease(stale_lease) is False
        assert await r.get(lease1.lock_key) == lease1.owner_token
        assert int(await r.get(lease1.concurrency_keys[0]) or "0") == 1

        # 5. Legitimate owner Lua safe release removes lock & zeroes concurrency; re-acquire bumps fencing_token -> 2
        assert await coord.release_run_lease(lease1) is True
        assert await r.get(lease1.lock_key) is None
        assert int(await r.get(lease1.concurrency_keys[0]) or "0") == 0

        lease2 = await coord.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=rid, worker_id="ci-worker-2", ttl_seconds=6
        )
        assert lease2.fencing_token == 2

        # 6. Simulate real Redis TTL auto-expiry -> next worker safely acquires lock with fencing_token -> 3
        await r.pexpire(lease2.lock_key, 150)
        await asyncio.sleep(0.25)
        assert await r.get(lease2.lock_key) is None

        lease3 = await coord.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=rid, worker_id="ci-worker-3", ttl_seconds=6
        )
        assert lease3.fencing_token == 3
        assert await coord.release_run_lease(lease3) is True

        # 7. Simulate cold restart losing fence key while DB holds fencing_token=10 -> Lua floor returns 11
        await r.delete(coord.make_key("fence", str(rid)))
        lease4 = await coord.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=rid, worker_id="ci-worker-4", ttl_seconds=6, min_fencing_token=10
        )
        assert lease4.fencing_token == 11
        assert await coord.release_run_lease(lease4) is True

        # 8. 8-way simultaneous contention race: exactly 1 worker acquires lease, 7 get ConflictError
        winners = []
        conflicts = 0

        async def _contend(i: int) -> None:
            nonlocal conflicts
            try:
                winners.append(
                    await coord.acquire_run_lease(
                        tenant_id=tid, agent_id=aid, run_id=race_rid, worker_id=f"race-{i}", ttl_seconds=10
                    )
                )
            except ConflictError:
                conflicts += 1

        await asyncio.gather(*(_contend(i) for i in range(8)))
        assert len(winners) == 1 and conflicts == 7
        assert await coord.release_run_lease(winners[0]) is True
    finally:
        # Clean up ONLY this test's scoped keys (NEVER FLUSHDB / FLUSHALL!)
        cleanup_keys = [
            coord.make_key("lock", str(rid)),
            coord.make_key("fence", str(rid)),
            coord.make_key("lock", str(race_rid)),
            coord.make_key("fence", str(race_rid)),
            coord.make_key("conc:tenant", str(tid)),
            coord.make_key("conc:agent", f"{tid}:{aid}"),
        ]
        await r.delete(*cleanup_keys)
        await coord.reset_connection()
