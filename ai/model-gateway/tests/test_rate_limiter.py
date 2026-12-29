"""Category 7: Redis/sliding-window RPM, TPM, concurrency, key-prefix safety, payload size guard, and budget quotas."""

from __future__ import annotations

import os
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ChatMessage
from app.core.errors import GatewayError, GatewayErrorCategory, RateLimitExceededError
from app.routing.rate_limiter import GatewayRateLimiter, QuotaCheckSpec
from app.services import invocation_service, registry_service
from tests.conftest import RS256TestIssuer


@pytest.mark.asyncio
async def test_sliding_window_rpm_tpm_concurrency_and_key_prefix() -> None:
    limiter = GatewayRateLimiter(redis_url="", key_prefix="eaop:ai:gateway:")
    assert limiter.make_key("rpm", "tenant:1") == "eaop:ai:gateway:rpm:tenant:1"

    spec = [QuotaCheckSpec(scope_label="tenant:t1", scope_key="tenant:t1", rpm_limit=2, tpm_limit=500, max_concurrency=1)]

    # First acquire succeeds and holds concurrency slot
    keys1 = await limiter.acquire(spec, request_id="r1", estimated_tokens=200)
    assert keys1 == ["eaop:ai:gateway:conc:tenant:t1"]

    # Second concurrent request blocked by max_concurrency=1
    with pytest.raises(RateLimitExceededError) as exc_conc:
        await limiter.acquire(spec, request_id="r2", estimated_tokens=100)
    assert "Concurrency limit exceeded" in exc_conc.value.message
    assert exc_conc.value.status_code == 429

    # Release first slot -> second request succeeds
    await limiter.release(keys1)
    keys2 = await limiter.acquire(spec, request_id="r2", estimated_tokens=200)
    await limiter.release(keys2)

    # Third request within 60s blocked by rpm_limit=2
    with pytest.raises(RateLimitExceededError) as exc_rpm:
        await limiter.acquire(spec, request_id="r3", estimated_tokens=50)
    assert "RPM limit exceeded" in exc_rpm.value.message
    assert exc_rpm.value.retry_after_seconds == 60

    # Separate scope tests TPM exhaustion + actual token reconciliation
    tpm_spec = [QuotaCheckSpec(scope_label="tenant:t2", scope_key="tenant:t2", rpm_limit=10, tpm_limit=300, max_concurrency=5)]
    k_a = await limiter.acquire(tpm_spec, request_id="t1", estimated_tokens=100)
    await limiter.reconcile_actual_tokens(tpm_spec, request_id="t1", estimated_tokens=100, actual_tokens=260)
    await limiter.release(k_a)
    with pytest.raises(RateLimitExceededError) as exc_tpm:
        await limiter.acquire(tpm_spec, request_id="t2", estimated_tokens=100)
    assert "TPM limit exceeded" in exc_tpm.value.message


@pytest.mark.asyncio
async def test_mocked_redis_zset_commands_and_zero_flush_calls() -> None:
    """Verify Redis ZSET sliding window uses strict `eaop:ai:gateway:` keys with TTL and NEVER calls FLUSHDB/FLUSHALL."""

    class _FakeRedisPipeline:
        def __init__(self, store: _FakeRedis) -> None:
            self.store = store
            self.ops: list[tuple] = []

        def zremrangebyscore(self, k: str, mn: str, mx: float) -> _FakeRedisPipeline:
            self.ops.append(("zremrangebyscore", k, mn, mx))
            return self

        def zcard(self, k: str) -> _FakeRedisPipeline:
            self.ops.append(("zcard", k))
            return self

        def zadd(self, k: str, mapping: dict[str, float]) -> _FakeRedisPipeline:
            self.ops.append(("zadd", k, mapping))
            return self

        def pexpire(self, k: str, ms: int) -> _FakeRedisPipeline:
            self.ops.append(("pexpire", k, ms))
            return self

        async def execute(self) -> list[object]:
            results: list[object] = []
            for op in self.ops:
                name = op[0]
                if name == "zremrangebyscore":
                    _, k, _, mx = op
                    results.append(await self.store.zremrangebyscore(k, "-inf", mx))
                elif name == "zcard":
                    _, k = op
                    results.append(len(self.store.zsets.get(k, {})))
                elif name == "zadd":
                    _, k, mapping = op
                    self.store.zsets.setdefault(k, {}).update(mapping)
                    results.append(len(mapping))
                elif name == "pexpire":
                    _, k, ms = op
                    self.store.ttls[k] = ms
                    results.append(True)
            return results

    class _FakeRedis:
        def __init__(self) -> None:
            self.zsets: dict[str, dict[str, float]] = {}
            self.counters: dict[str, int] = {}
            self.ttls: dict[str, int] = {}

        def pipeline(self) -> _FakeRedisPipeline:
            return _FakeRedisPipeline(self)

        async def zremrangebyscore(self, k: str, _mn: str, mx: float) -> int:
            z = self.zsets.get(k, {})
            rm = [m for m, score in z.items() if score <= mx]
            for m in rm:
                del z[m]
            return len(rm)

        async def zrange(self, k: str, _start: int, _end: int) -> list[str]:
            return list(self.zsets.get(k, {}).keys())

        async def incr(self, k: str) -> int:
            self.counters[k] = self.counters.get(k, 0) + 1
            return self.counters[k]

        async def decr(self, k: str) -> int:
            self.counters[k] = self.counters.get(k, 0) - 1
            return self.counters[k]

        async def expire(self, k: str, sec: int) -> bool:
            self.ttls[k] = sec * 1000
            return True

        async def set(self, k: str, val: int, ex: int = 60) -> bool:
            self.counters[k] = val
            self.ttls[k] = ex * 1000
            return True

        async def flushdb(self) -> None:  # pragma: no cover
            raise AssertionError("FLUSHDB must NEVER be called!")

        async def flushall(self) -> None:  # pragma: no cover
            raise AssertionError("FLUSHALL must NEVER be called!")

    fake = _FakeRedis()
    limiter = GatewayRateLimiter(redis_url="", key_prefix="eaop:ai:gateway:")
    limiter._redis = fake  # type: ignore[assignment]
    limiter._get_redis = lambda: fake  # type: ignore[method-assign]

    spec = [QuotaCheckSpec(scope_label="tenant:r1", scope_key="tenant:r1", rpm_limit=1, tpm_limit=1000, max_concurrency=2)]
    conc = await limiter.acquire(spec, request_id="req-1", estimated_tokens=100)
    await limiter.release(conc)

    assert all(k.startswith("eaop:ai:gateway:") for k in list(fake.zsets.keys()) + list(fake.counters.keys()))
    assert all(ttl > 0 for ttl in fake.ttls.values())
    with pytest.raises(RateLimitExceededError):
        await limiter.acquire(spec, request_id="req-2", estimated_tokens=100)


@pytest.mark.asyncio
async def test_per_currency_daily_budget_quota_blocks_when_exceeded(db_session: AsyncSession) -> None:
    tid = uuid4()
    uid = uuid4()
    prov, _ = await registry_service.create_provider(
        db_session, tenant_id=tid, actor_user_id=uid, code="mock-b", name="Mock B", provider_type="mock", base_url="mock://b"
    )
    model, _ = await registry_service.register_model(
        db_session,
        tenant_id=tid,
        actor_user_id=uid,
        provider_id=prov.id,
        model_name="mock-expensive",
        display_name="Mock Expensive",
        model_type="CHAT",
        endpoint=None,
        protocol=None,
        capabilities={"chat": True},
        context_window=8192,
        max_output_tokens=1024,
        currency="USD",
        input_price_per_1m=Decimal("100000.000000"),
        output_price_per_1m=Decimal("100000.000000"),
        cached_input_price_per_1m=Decimal("0"),
    )
    await registry_service.upsert_quota(
        db_session,
        tenant_id=tid,
        scope_type="TENANT",
        scope_id=str(tid),
        rpm_limit=100,
        tpm_limit=1000000,
        max_concurrency=10,
        max_request_bytes=1048576,
        daily_budget_amount=Decimal("0.500000"),
        monthly_budget_amount=Decimal("10.000000"),
        budget_currency="USD",
    )

    # First call succeeds and spends > $0.50
    res1 = await invocation_service.invoke_chat_completion(
        db_session,
        tenant_id=tid,
        user_id=uid,
        application_id="eaop_console",
        trace_id="tr-b1",
        messages=[ChatMessage(role="user", content="Trigger daily budget spend.")],
        model_name=model.model_name,
        rate_limiter=GatewayRateLimiter(redis_url=""),
    )
    assert Decimal(res1["cost"]["total_cost"]) > Decimal("0.500000")

    # Second call in USD is strictly blocked with 429 QUOTA_ERROR
    with pytest.raises(GatewayError) as exc:
        await invocation_service.invoke_chat_completion(
            db_session,
            tenant_id=tid,
            user_id=uid,
            application_id="eaop_console",
            trace_id="tr-b2",
            messages=[ChatMessage(role="user", content="Should be rejected by daily budget")],
            model_name=model.model_name,
            rate_limiter=GatewayRateLimiter(redis_url=""),
        )
    assert exc.value.category == GatewayErrorCategory.QUOTA_ERROR
    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_request_payload_size_guard_returns_413(client: AsyncClient, rs256_issuer: RS256TestIssuer) -> None:
    tok = rs256_issuer.mint_token(tenant_id=uuid4(), tenant_code="sub_size")
    resp = await client.post(
        "/api/v1/ai/chat/completions",
        headers={"Authorization": f"Bearer {tok}", "Content-Length": "99999999"},
        json={"messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 413
    assert resp.json()["code"] == "PAYLOAD_TOO_LARGE"


@pytest.mark.asyncio
async def test_redis_disconnect_resets_pool_and_recovers_on_reconnect() -> None:
    """Verify GatewayRateLimiter drops dead Redis sockets, degrades safely, and auto-reconnects when Redis returns."""
    from redis.exceptions import ConnectionError as RedisConnError

    class _FlakyRedis:
        def __init__(self, alive: bool) -> None:
            self.alive = alive
            self.closed = False
            self.zsets: dict[str, dict[str, float]] = {}
            self.counters: dict[str, int] = {}

        async def ping(self) -> bool:
            if not self.alive:
                raise RedisConnError("Connection closed by server")
            return True

        async def aclose(self) -> None:
            self.closed = True

        def pipeline(self):
            parent = self

            class _Pipe:
                def __init__(self) -> None:
                    self.ops: list[tuple] = []

                def zremrangebyscore(self, k: str, mn: str, mx: float):
                    self.ops.append(("zrem", k, mx))
                    return self

                def zcard(self, k: str):
                    self.ops.append(("zcard", k))
                    return self

                def zadd(self, k: str, mapping: dict[str, float]):
                    self.ops.append(("zadd", k, mapping))
                    return self

                def pexpire(self, k: str, ms: int):
                    self.ops.append(("pexpire", k, ms))
                    return self

                async def execute(self):
                    if not parent.alive:
                        raise RedisConnError("Broken pipe during Redis restart")
                    out = []
                    for op in self.ops:
                        if op[0] == "zrem":
                            z = parent.zsets.get(op[1], {})
                            for m in [k for k, s in z.items() if s <= op[2]]:
                                del z[m]
                            out.append(0)
                        elif op[0] == "zcard":
                            out.append(len(parent.zsets.get(op[1], {})))
                        elif op[0] == "zadd":
                            parent.zsets.setdefault(op[1], {}).update(op[2])
                            out.append(len(op[2]))
                        elif op[0] == "pexpire":
                            out.append(True)
                    return out

            return _Pipe()

        async def zremrangebyscore(self, k: str, _mn: str, mx: float) -> int:
            if not self.alive:
                raise RedisConnError("Broken pipe")
            return 0

        async def zrange(self, k: str, _s: int, _e: int) -> list[str]:
            if not self.alive:
                raise RedisConnError("Broken pipe")
            return list(self.zsets.get(k, {}).keys())

        async def incr(self, k: str) -> int:
            if not self.alive:
                raise RedisConnError("Broken pipe")
            self.counters[k] = self.counters.get(k, 0) + 1
            return self.counters[k]

        async def decr(self, k: str) -> int:
            if not self.alive:
                raise RedisConnError("Broken pipe")
            self.counters[k] = self.counters.get(k, 0) - 1
            return self.counters[k]

        async def expire(self, k: str, sec: int) -> bool:
            return True

        async def set(self, k: str, val: int, ex: int = 60) -> bool:
            self.counters[k] = val
            return True

        async def eval(self, script: str, numkeys: int, *args):
            if not self.alive:
                raise RedisConnError("Broken pipe during Lua eval")
            if "ZREMRANGEBYSCORE" in script:
                return ["OK"]
            for ck in args[:numkeys]:
                self.counters[ck] = max(0, self.counters.get(ck, 0) - 1)
            return 1

    clients = [_FlakyRedis(alive=False), _FlakyRedis(alive=False), _FlakyRedis(alive=True)]
    idx = {"n": 0}
    limiter = GatewayRateLimiter(redis_url="redis://127.0.0.1:6391/1", key_prefix="eaop:ai:gateway:")

    def _factory():
        if limiter._redis is None:
            limiter._redis = clients[min(idx["n"], len(clients) - 1)]
            idx["n"] += 1
        return limiter._redis

    limiter._get_redis = _factory  # type: ignore[method-assign]
    spec = [QuotaCheckSpec(scope_label="tenant:flaky", scope_key="tenant:flaky", rpm_limit=5, tpm_limit=5000, max_concurrency=2)]

    # 1. Both attempts down -> drops stale sockets and degrades gracefully to in-memory fallback
    keys_fb = await limiter.acquire(spec, request_id="fb-1", estimated_tokens=100)
    assert limiter.last_backend == "memory_fallback"
    assert clients[0].closed is True and clients[1].closed is True
    await limiter.release(keys_fb)

    # 2. Redis comes back -> next acquire + health check transparently reconnects to live Redis!
    keys_live = await limiter.acquire(spec, request_id="live-rec-1", estimated_tokens=100)
    assert limiter.last_backend == "redis"
    await limiter.release(keys_live)
    health = await limiter.check_health()
    assert health == {"status": "ok", "connected": True}


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("AI_REDIS7_TEST_URL"), reason="Live Redis 7 test requires AI_REDIS7_TEST_URL")
async def test_live_redis7_sliding_window_and_acl_prefix() -> None:
    redis_url = os.environ["AI_REDIS7_TEST_URL"]
    limiter = GatewayRateLimiter(redis_url=redis_url, key_prefix="eaop:ai:gateway:")
    scope = f"live-ci:{uuid4().hex[:8]}"
    spec = [QuotaCheckSpec(scope_label=scope, scope_key=scope, rpm_limit=1, tpm_limit=5000, max_concurrency=2)]
    try:
        health = await limiter.check_health()
        assert health == {"status": "ok", "connected": True}
        conc = await limiter.acquire(spec, request_id="live-1", estimated_tokens=100)
        assert limiter.last_backend == "redis"
        await limiter.reconcile_actual_tokens(spec, request_id="live-1", estimated_tokens=100, actual_tokens=250)
        await limiter.release(conc)
        with pytest.raises(RateLimitExceededError):
            await limiter.acquire(spec, request_id="live-2", estimated_tokens=100)

        # MGW-03: Verify two-phase Lua atomicity on live Redis 7 (scope 2 reject leaves scope 1 untouched)
        scope_clean = f"live-clean:{uuid4().hex[:8]}"
        spec_clean = QuotaCheckSpec(scope_label=scope_clean, scope_key=scope_clean, rpm_limit=1, tpm_limit=5000, max_concurrency=1)
        with pytest.raises(RateLimitExceededError):
            await limiter.acquire([spec_clean, spec[0]], request_id="live-atomic-reject", estimated_tokens=100)
        # scope_clean must still be completely untouched (RPM=0/1)
        conc_clean = await limiter.acquire([spec_clean], request_id="live-clean-ok", estimated_tokens=100)
        await limiter.release(conc_clean)
        r_clean = limiter._get_redis()
        if r_clean is not None:
            await r_clean.delete(
                limiter.make_key("rpm", scope_clean),
                limiter.make_key("tpm", scope_clean),
                limiter.make_key("conc", scope_clean),
            )
    finally:
        r = limiter._get_redis()
        if r is not None:
            try:
                await r.delete(
                    limiter.make_key("rpm", scope),
                    limiter.make_key("tpm", scope),
                    limiter.make_key("conc", scope),
                )
            except Exception:
                pass
        await limiter.reset_connection()
