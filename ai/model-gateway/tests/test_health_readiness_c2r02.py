"""C2R-02 Health & Readiness 10-scenario verification suite for EAOP Model Gateway."""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from app.core.config import get_settings
from app.core.db import get_engine, reset_engine_for_tests
from app.routing.rate_limiter import GatewayRateLimiter, reset_rate_limiter_for_tests


class _ControllableRedis:
    """Fake async Redis client simulating healthy, disconnected, slow timeout, and secret-bearing errors."""

    def __init__(self) -> None:
        self.mode = "ok"
        self.delay_s = 0.0
        self.closed = False
        self.ping_calls = 0

    async def ping(self) -> bool:
        self.ping_calls += 1
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        if self.mode == "ok":
            return True
        if self.mode == "auth_error":
            raise PermissionError("NOPERM for user eaop_ai_gw password=SUPER_SECRET_REDIS_PWD")
        raise ConnectionError("Connection refused redis://eaop_ai_gw:SUPER_SECRET_REDIS_PWD@eaop-iam-redis:6379/1")

    async def aclose(self) -> None:
        self.closed = True


class _ControllableEngine:
    """Fake async SQLAlchemy engine simulating DB outage, pool exhaustion, slow queries, and tracking active conns."""

    def __init__(self, real_engine: Any) -> None:
        self.real_engine = real_engine
        self.mode = "ok"
        self.delay_s = 0.0
        self.active_conns = 0
        self.max_concurrent_conns = 0

    @asynccontextmanager
    async def connect(self):
        if self.mode == "pool_exhausted":
            raise SQLAlchemyTimeoutError(
                "QueuePool limit of size 10 overflow 10 reached; postgresql://eaop_ai_app:SUPER_SECRET_DB_PWD@pg/eaop_ai"
            )
        if self.mode == "db_down":
            raise ConnectionError("FATAL: password authentication failed postgresql://eaop_ai_app:SUPER_SECRET_DB_PWD@pg/eaop_ai")
        self.active_conns += 1
        self.max_concurrent_conns = max(self.max_concurrent_conns, self.active_conns)
        try:
            if self.delay_s > 0:
                await asyncio.sleep(self.delay_s)
            async with self.real_engine.connect() as conn:
                yield conn
        finally:
            self.active_conns -= 1


def _assert_no_secrets(text: str) -> None:
    forbidden = [
        "SUPER_SECRET_DB_PWD",
        "SUPER_SECRET_REDIS_PWD",
        "eyJhbGciOiJSUzI1NiJ9",
        "postgresql://",
        "redis://",
        "eaop_ai_app:",
    ]
    for item in forbidden:
        assert item not in text, f"Secret/DSN leaked in health response: {item}"


@pytest.mark.asyncio
async def test_c2r02_1_db_normal_and_live_probe(client: AsyncClient) -> None:
    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "alive"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert body["redis"] == "in_memory_fallback"
    assert body["checks"]["database"]["status"] == "ok"


@pytest.mark.asyncio
async def test_c2r02_2_and_3_db_disconnect_503_no_leak_and_auto_recover(client: AsyncClient) -> None:
    real_engine = get_engine()
    fake = _ControllableEngine(real_engine)
    fake.mode = "db_down"
    reset_engine_for_tests(fake)  # type: ignore[arg-type]
    try:
        # Liveness must stay 200 even during DB outage (no infinite restart loop)
        live = await client.get("/health/live")
        assert live.status_code == 200

        r_down = await client.get("/health/ready", headers={"Authorization": "Bearer eyJhbGciOiJSUzI1NiJ9.fake.sig"})
        assert r_down.status_code == 503
        body = r_down.json()
        assert body["status"] == "degraded"
        assert body["database"] == "error"
        assert body["checks"]["database"]["reason"] == "connection_error"
        _assert_no_secrets(r_down.text)

        # Auto-recovery once PostgreSQL returns
        fake.mode = "ok"
        r_up = await client.get("/health/ready")
        assert r_up.status_code == 200
        assert r_up.json()["status"] == "ready"
        assert r_up.json()["database"] == "ok"
        assert fake.active_conns == 0
    finally:
        reset_engine_for_tests(real_engine)


@pytest.mark.asyncio
async def test_c2r02_4_5_6_redis_normal_disconnect_503_and_recovery(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis_url = "redis://eaop_ai_gw:SUPER_SECRET_REDIS_PWD@127.0.0.1:6379/1"
    monkeypatch.setenv("REDIS_URL", redis_url)
    get_settings.cache_clear()

    fake_redis = _ControllableRedis()
    limiter = GatewayRateLimiter(redis_url=redis_url)
    limiter._redis = fake_redis
    limiter._get_redis = lambda: fake_redis  # type: ignore[method-assign]
    reset_rate_limiter_for_tests(limiter)
    try:
        # 4. Redis normal
        r_ok = await client.get("/health/ready")
        assert r_ok.status_code == 200
        assert r_ok.json()["redis"] == "ok"
        assert r_ok.json()["checks"]["redis"]["required"] is True
        _assert_no_secrets(r_ok.text)

        # 5. Redis disconnected -> 503, connection reset, zero secret leak
        fake_redis.mode = "down"
        r_down = await client.get("/health/ready")
        assert r_down.status_code == 503
        assert r_down.json()["status"] == "degraded"
        assert r_down.json()["redis"] == "error"
        assert r_down.json()["checks"]["redis"]["reason"] == "connection_error"
        assert fake_redis.closed is True
        _assert_no_secrets(r_down.text)

        # 6. Redis recovered -> auto 200
        fake_redis.mode = "ok"
        fake_redis.closed = False
        r_rec = await client.get("/health/ready")
        assert r_rec.status_code == 200
        assert r_rec.json()["status"] == "ready"
        assert r_rec.json()["redis"] == "ok"
    finally:
        reset_rate_limiter_for_tests(None)
        monkeypatch.delenv("REDIS_URL", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_c2r02_7_both_db_and_redis_disconnected_returns_503(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis_url = "redis://eaop_ai_gw:SUPER_SECRET_REDIS_PWD@127.0.0.1:6379/1"
    monkeypatch.setenv("REDIS_URL", redis_url)
    get_settings.cache_clear()

    real_engine = get_engine()
    fake_db = _ControllableEngine(real_engine)
    fake_db.mode = "db_down"
    reset_engine_for_tests(fake_db)  # type: ignore[arg-type]

    fake_redis = _ControllableRedis()
    fake_redis.mode = "auth_error"
    limiter = GatewayRateLimiter(redis_url=redis_url)
    limiter._redis = fake_redis
    limiter._get_redis = lambda: fake_redis  # type: ignore[method-assign]
    reset_rate_limiter_for_tests(limiter)
    try:
        # Liveness remains 200
        assert (await client.get("/health/live")).status_code == 200

        resp = await client.get("/health/ready")
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["database"] == "error"
        assert body["redis"] == "error"
        assert body["checks"]["redis"]["reason"] == "auth_error"
        _assert_no_secrets(resp.text)
    finally:
        reset_engine_for_tests(real_engine)
        reset_rate_limiter_for_tests(None)
        monkeypatch.delenv("REDIS_URL", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_c2r02_8_pool_exhausted_returns_503_no_leak(client: AsyncClient) -> None:
    real_engine = get_engine()
    fake_db = _ControllableEngine(real_engine)
    fake_db.mode = "pool_exhausted"
    reset_engine_for_tests(fake_db)  # type: ignore[arg-type]
    try:
        resp = await client.get("/health/ready")
        assert resp.status_code == 503
        body = resp.json()
        assert body["database"] == "error"
        assert body["checks"]["database"]["reason"] == "pool_exhausted"
        _assert_no_secrets(resp.text)
        assert fake_db.active_conns == 0

        fake_db.mode = "ok"
        resp_ok = await client.get("/health/ready")
        assert resp_ok.status_code == 200
        assert fake_db.active_conns == 0
    finally:
        reset_engine_for_tests(real_engine)


@pytest.mark.asyncio
async def test_c2r02_9_concurrent_probes_zero_pool_leak(client: AsyncClient) -> None:
    real_engine = get_engine()
    fake_db = _ControllableEngine(real_engine)
    reset_engine_for_tests(fake_db)  # type: ignore[arg-type]
    try:
        responses = await asyncio.gather(*[client.get("/health/ready") for _ in range(20)])
        assert all(r.status_code == 200 for r in responses)
        assert fake_db.active_conns == 0
    finally:
        reset_engine_for_tests(real_engine)


@pytest.mark.asyncio
async def test_c2r02_10_probe_timeout_bounded_503_and_clean_release(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis_url = "redis://eaop_ai_gw:SUPER_SECRET_REDIS_PWD@127.0.0.1:6379/1"
    monkeypatch.setenv("REDIS_URL", redis_url)
    monkeypatch.setenv("HEALTH_CHECK_TIMEOUT_SECONDS", "0.15")
    get_settings.cache_clear()

    real_engine = get_engine()
    fake_db = _ControllableEngine(real_engine)
    fake_db.delay_s = 1.0
    reset_engine_for_tests(fake_db)  # type: ignore[arg-type]

    fake_redis = _ControllableRedis()
    fake_redis.delay_s = 1.0
    limiter = GatewayRateLimiter(redis_url=redis_url)
    limiter._redis = fake_redis
    limiter._get_redis = lambda: fake_redis  # type: ignore[method-assign]
    reset_rate_limiter_for_tests(limiter)
    try:
        t0 = time.perf_counter()
        resp = await client.get("/health/ready")
        elapsed = time.perf_counter() - t0
        assert resp.status_code == 503
        assert elapsed < 0.8
        body = resp.json()
        assert body["checks"]["database"]["reason"] == "timeout"
        assert body["checks"]["redis"]["reason"] == "timeout"
        assert fake_db.active_conns == 0
        assert fake_redis.closed is True
        assert (await client.get("/health/live")).status_code == 200
    finally:
        reset_engine_for_tests(real_engine)
        reset_rate_limiter_for_tests(None)
        monkeypatch.delenv("REDIS_URL", raising=False)
        monkeypatch.delenv("HEALTH_CHECK_TIMEOUT_SECONDS", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_c2r01_health_require_redis_false_allows_ready_when_redis_fails(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C2R-01 / COR-02: HEALTH_REQUIRE_REDIS=false must return 200 ready even if Redis errors."""
    from eaop_platform_core.health import evaluate_readiness_checks as shared_eval
    from app.core import health as health_mod

    assert health_mod.evaluate_readiness_checks is shared_eval

    redis_url = "redis://eaop_ai_gw:SUPER_SECRET_REDIS_PWD@127.0.0.1:6379/1"
    monkeypatch.setenv("REDIS_URL", redis_url)
    monkeypatch.setenv("HEALTH_REQUIRE_REDIS", "false")
    get_settings.cache_clear()

    fake_redis = _ControllableRedis()
    fake_redis.mode = "down"
    limiter = GatewayRateLimiter(redis_url=redis_url)
    limiter._redis = fake_redis
    limiter._get_redis = lambda: fake_redis  # type: ignore[method-assign]
    reset_rate_limiter_for_tests(limiter)
    try:
        resp = await client.get("/health/ready")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ready"
        assert body["database"] == "ok"
        assert body["redis"] == "error"
        assert body["checks"]["redis"]["required"] is False
        assert body["checks"]["redis"]["reason"] == "connection_error"
        _assert_no_secrets(resp.text)

        # Auth error should also stay 200 when HEALTH_REQUIRE_REDIS=false
        fake_redis.mode = "auth_error"
        resp_auth = await client.get("/health/ready")
        assert resp_auth.status_code == 200
        assert resp_auth.json()["checks"]["redis"]["reason"] == "auth_error"
        _assert_no_secrets(resp_auth.text)

        # DB failure still returns 503 even when HEALTH_REQUIRE_REDIS=false
        real_engine = get_engine()
        fake_db = _ControllableEngine(real_engine)
        fake_db.mode = "db_down"
        reset_engine_for_tests(fake_db)  # type: ignore[arg-type]
        try:
            resp_db = await client.get("/health/ready")
            assert resp_db.status_code == 503
            assert resp_db.json()["status"] == "degraded"
            assert resp_db.json()["database"] == "error"
        finally:
            reset_engine_for_tests(real_engine)
    finally:
        reset_rate_limiter_for_tests(None)
        monkeypatch.delenv("REDIS_URL", raising=False)
        monkeypatch.delenv("HEALTH_REQUIRE_REDIS", raising=False)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_c2r01_health_require_redis_true_without_url_returns_503(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C2R-01: HEALTH_REQUIRE_REDIS=true with empty REDIS_URL must fail readiness with 503."""
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setenv("HEALTH_REQUIRE_REDIS", "true")
    get_settings.cache_clear()
    try:
        resp = await client.get("/health/ready")
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["redis"] == "error"
        assert body["checks"]["redis"]["required"] is True
        assert body["checks"]["redis"]["reason"] == "not_configured"
    finally:
        monkeypatch.delenv("REDIS_URL", raising=False)
        monkeypatch.delenv("HEALTH_REQUIRE_REDIS", raising=False)
        get_settings.cache_clear()
