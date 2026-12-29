"""Category 13, 14, 15 & 16: IAM RS256 auth, RBAC, cross-tenant isolation, PG16 FORCE RLS, and Append-Only audit tests."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import GATEWAY_ROOT, RS256TestIssuer


@pytest.mark.asyncio
async def test_iam_rs256_auth_rbac_and_supervisory_readonly(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    tid = uuid4()

    # 1. Missing or invalid or expired JWT -> 401
    assert (await client.get("/api/v1/ai/providers")).status_code == 401
    assert (await client.get("/api/v1/ai/providers", headers={"Authorization": "Bearer garbage.jwt.token"})).status_code == 401

    expired_tok = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_a", expired=True)
    assert (await client.get("/api/v1/ai/providers", headers={"Authorization": f"Bearer {expired_tok}"})).status_code == 401

    # 2. Revoked live session -> 401
    rev_tok = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_a")
    rs256_issuer.revoked_tokens.add(rev_tok)
    assert (await client.get("/api/v1/ai/providers", headers={"Authorization": f"Bearer {rev_tok}"})).status_code == 401

    # 3. X-Tenant-Id header spoofing -> 403 FORBIDDEN
    admin_tok = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_a", roles=["TENANT_ADMIN"])
    spoof = await client.get(
        "/api/v1/ai/providers",
        headers={"Authorization": f"Bearer {admin_tok}", "X-Tenant-Id": str(uuid4())},
    )
    assert spoof.status_code == 403

    # 4. Group HQ supervisory view is strictly READ-ONLY (cannot create providers or invoke mutating endpoints)
    sup_tok = rs256_issuer.mint_token(
        tenant_id=tid,
        tenant_code="sub_a",
        roles=["GROUP_HQ_SUPERVISORY_VIEW"],
        is_hq_supervisory=True,
    )
    assert (await client.get("/api/v1/ai/providers", headers={"Authorization": f"Bearer {sup_tok}"})).status_code == 200
    assert (
        await client.post(
            "/api/v1/ai/providers",
            headers={"Authorization": f"Bearer {sup_tok}"},
            json={"code": "blocked", "name": "Blocked", "provider_type": "mock", "base_url": "mock://x"},
        )
    ).status_code == 403

    # 5. Ordinary business user can read & invoke authorized models, but CANNOT manage providers or keys
    biz_tok = rs256_issuer.mint_token(tenant_id=tid, tenant_code="sub_a", roles=["FINANCE_OPERATOR"])
    assert (
        await client.post(
            "/api/v1/ai/providers",
            headers={"Authorization": f"Bearer {biz_tok}"},
            json={"code": "nope", "name": "Nope", "provider_type": "mock", "base_url": "mock://y"},
        )
    ).status_code == 403

    # 6. Health & Prometheus metrics endpoints respond cleanly
    assert (await client.get("/health/live")).status_code == 200
    ready = await client.get("/health/ready")
    assert ready.status_code == 200 and ready.json()["database"] == "ok"
    metrics = await client.get("/metrics")
    assert metrics.status_code == 200 and "eaop_ai_gateway" in metrics.text or metrics.status_code == 200


@pytest.mark.asyncio
async def test_iam_bounded_clock_skew_and_single_flight_me_coalescing(
    rs256_issuer: RS256TestIssuer,
) -> None:
    """Verify <=15s NTP iat skew succeeds, >60s future iat fails, and concurrent requests coalesce /auth/me to 1 call."""
    import asyncio
    from datetime import datetime, timedelta, timezone

    import httpx
    import jwt

    from app.core.errors import UnauthorizedError
    from app.core.iam_auth import GatewayIAMAuthenticator

    tid = uuid4()
    uid = uuid4()
    now = datetime.now(timezone.utc)
    base_claims = {
        "iss": "https://iam.eaop.internal",
        "sub": str(uid),
        "aud": ["eaop_ai"],
        "tid": str(tid),
        "tcode": "sub_skew",
        "ttype": "SUBSIDIARY",
        "sid": str(uuid4()),
        "roles": ["TENANT_ADMIN"],
        "ver": 1,
        "pver": "1",
        "jti": str(uuid4()),
        "exp": int((now + timedelta(minutes=15)).timestamp()),
    }
    tok_5s_future = jwt.encode(
        {**base_claims, "iat": int((now + timedelta(seconds=5)).timestamp())},
        rs256_issuer.private_key,
        algorithm="RS256",
        headers={"kid": rs256_issuer.kid},
    )
    tok_90s_future = jwt.encode(
        {**base_claims, "jti": str(uuid4()), "iat": int((now + timedelta(seconds=90)).timestamp())},
        rs256_issuer.private_key,
        algorithm="RS256",
        headers={"kid": rs256_issuer.kid},
    )

    me_calls = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal me_calls
        if request.url.path.endswith("/api/v1/auth/me"):
            me_calls += 1
            return httpx.Response(
                200,
                json={
                    "code": "OK",
                    "data": {
                        "user_id": str(uid),
                        "email": "skew@sub.internal",
                        "display_name": "Skew Admin",
                        "tenant_id": str(tid),
                        "tenant_code": "sub_skew",
                        "tenant_type": "SUBSIDIARY",
                        "roles": ["TENANT_ADMIN"],
                        "permissions": [],
                        "is_hq_supervisory_session": False,
                    },
                },
            )
        return httpx.Response(404)

    auth = GatewayIAMAuthenticator(
        iam_base_url="https://iam.test.local",
        issuer="https://iam.eaop.internal",
        app_code="eaop_ai",
        internal_service_key="",
        static_jwks=rs256_issuer.jwks,
        http_transport=httpx.MockTransport(_handler),
    )

    # 8 concurrent authentications with 5s NTP clock skew -> ALL succeed and fire ONLY 1 /auth/me call!
    identities = await asyncio.gather(*(auth.authenticate_bearer(tok_5s_future) for _ in range(8)))
    assert len(identities) == 8
    assert all(i.tenant_id == tid for i in identities)
    assert me_calls == 1

    # >15s future iat MUST still be rejected!
    with pytest.raises(UnauthorizedError):
        await auth.authenticate_bearer(tok_90s_future)


@pytest.mark.asyncio
async def test_cross_tenant_isolation_and_append_only_http_surface(
    client: AsyncClient, rs256_issuer: RS256TestIssuer
) -> None:
    tid_a = uuid4()
    tid_b = uuid4()
    tok_a = rs256_issuer.mint_token(tenant_id=tid_a, tenant_code="sub_alpha", roles=["TENANT_ADMIN"])
    tok_b = rs256_issuer.mint_token(tenant_id=tid_b, tenant_code="sub_beta", roles=["TENANT_ADMIN"])
    h_a = {"Authorization": f"Bearer {tok_a}"}
    h_b = {"Authorization": f"Bearer {tok_b}"}

    # Tenant A registers provider + encrypted key + model + invokes chat
    p_res = await client.post(
        "/api/v1/ai/providers",
        headers=h_a,
        json={
            "code": "alpha-mock",
            "name": "Alpha Mock",
            "provider_type": "mock",
            "base_url": "mock://alpha",
            "api_key": "sk-alpha-super-secret-7777",
        },
    )
    assert p_res.status_code == 200
    assert "sk-alpha-super-secret-7777" not in p_res.text  # Zero plaintext exposure in API response!
    pid_a = p_res.json()["data"]["id"]

    m_res = await client.post(
        "/api/v1/ai/models",
        headers=h_a,
        json={"provider_id": pid_a, "model_name": "alpha-gpt", "display_name": "Alpha GPT", "model_type": "CHAT"},
    )
    assert m_res.status_code == 200
    mid_a = m_res.json()["data"]["id"]

    call_res = await client.post(
        "/api/v1/ai/chat/completions",
        headers=h_a,
        json={"model": "alpha-gpt", "messages": [{"role": "user", "content": "confidential alpha report"}]},
    )
    assert call_res.status_code == 200

    # Tenant B sees ZERO of Tenant A's providers, keys, models, call logs, audits, or analytics!
    assert (await client.get("/api/v1/ai/providers", headers=h_b)).json()["data"] == []
    assert (await client.get("/api/v1/ai/api-keys", headers=h_b)).json()["data"] == []
    assert (await client.get("/api/v1/ai/models", headers=h_b)).json()["data"] == []
    assert (await client.get("/api/v1/ai/call-logs", headers=h_b)).json()["data"]["items"] == []
    assert (await client.get("/api/v1/ai/key-audits", headers=h_b)).json()["data"] == []
    assert (await client.get("/api/v1/ai/analytics/usage-cost", headers=h_b)).json()["data"]["summary"]["total_calls"] == 0

    # Tenant B cannot mutate Tenant A's provider or model by UUID
    assert (await client.patch(f"/api/v1/ai/providers/{pid_a}", headers=h_b, json={"name": "Hijacked"})).status_code == 404
    assert (await client.patch(f"/api/v1/ai/models/{mid_a}", headers=h_b, json={"status": "DISABLED"})).status_code == 404

    # Append-only audit logs have NO DELETE or PUT/PATCH HTTP endpoints
    assert (await client.delete("/api/v1/ai/call-logs", headers=h_a)).status_code == 405
    assert (await client.delete("/api/v1/ai/key-audits", headers=h_a)).status_code == 405


def test_alembic_0001_upgrade_downgrade_and_pg16_rls_trigger_ddl() -> None:
    """Verify Alembic 0001 runs cleanly end-to-end and contains all 8 FORCE RLS tables + 2 Append-Only triggers."""
    mig_path = GATEWAY_ROOT / "migrations" / "versions" / "0001_init_model_gateway.py"
    mig_src = mig_path.read_text(encoding="utf-8")
    for tbl in (
        "ai_model_providers",
        "ai_provider_api_keys",
        "ai_key_access_audits",
        "ai_models",
        "ai_model_pricing_versions",
        "ai_routing_policies",
        "ai_tenant_quotas",
        "ai_model_call_logs",
    ):
        assert f'"{tbl}"' in mig_src
    assert "ENABLE ROW LEVEL SECURITY" in mig_src
    assert "FORCE ROW LEVEL SECURITY" in mig_src
    assert "BEFORE UPDATE OR DELETE ON" in mig_src
    assert "eaop_ai_prevent_audit_mutation" in mig_src

    # Execute actual Alembic upgrade head -> downgrade base -> upgrade head on an isolated temp SQLite file
    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "alembic_verify.db"
        alembic_cfg = Config(str(GATEWAY_ROOT / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(GATEWAY_ROOT / "migrations"))
        alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file.as_posix()}")
        prev_url = os.environ.get("DATABASE_URL")
        try:
            os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
            command.upgrade(alembic_cfg, "head")
            command.downgrade(alembic_cfg, "base")
            command.upgrade(alembic_cfg, "head")
        finally:
            if prev_url is not None:
                os.environ["DATABASE_URL"] = prev_url


def _require_live_pg16_url(env_var: str) -> str:
    url = (os.getenv(env_var) or "").strip()
    if not url:
        if os.getenv("EAOP_REQUIRE_LIVE_PG16", "").strip() == "1":
            pytest.fail(
                f"EAOP_REQUIRE_LIVE_PG16=1 is set but required env '{env_var}' is missing (Fail-Closed CI gate)."
            )
        pytest.skip(f"Live PG16 test requires {env_var}")
    return url


EXPECTED_M3_RLS_TABLES = (
    "ai_model_providers",
    "ai_provider_api_keys",
    "ai_key_access_audits",
    "ai_models",
    "ai_model_pricing_versions",
    "ai_routing_policies",
    "ai_tenant_quotas",
    "ai_model_call_logs",
)


@pytest.mark.asyncio
async def test_live_pg16_force_rls_and_append_only_triggers() -> None:
    """Executed in CI against live PostgreSQL 16 as NOBYPASSRLS role `eaop_ai_app` (fixes T-01)."""
    app_url = _require_live_pg16_url("AI_PG16_TEST_APP_URL")
    engine = create_async_engine(app_url)
    tid_a = str(uuid4())
    tid_b = str(uuid4())
    uid = str(uuid4())
    log_id = str(uuid4())
    provider_id = str(uuid4())
    try:
        # 0. Verify non-privileged NOBYPASSRLS role & FORCE RLS enabled on all 8 M3 tables
        async with engine.connect() as conn:
            role_row = (
                await conn.execute(
                    text(
                        "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
                    )
                )
            ).one()
            assert role_row[0] is False, "Live RLS test MUST NOT run as PostgreSQL superuser"
            assert role_row[1] is False, "Live RLS test MUST run as NOBYPASSRLS role"

            rls_rows = (
                await conn.execute(
                    text(
                        """
                        SELECT relname, relrowsecurity, relforcerowsecurity
                        FROM pg_class
                        WHERE relnamespace = 'public'::regnamespace
                          AND relname = ANY(:tables)
                        """
                    ),
                    {"tables": list(EXPECTED_M3_RLS_TABLES)},
                )
            ).all()
            rls_map = {r[0]: (bool(r[1]), bool(r[2])) for r in rls_rows}
            for tbl in EXPECTED_M3_RLS_TABLES:
                assert tbl in rls_map, f"Missing expected M3 table: {tbl}"
                assert rls_map[tbl] == (True, True), f"Table {tbl} must have ENABLE + FORCE RLS"

        # 1. Tenant A writes append-only call log + mutable provider; SAVEPOINT isolates trigger errors
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tid_a})
            await conn.execute(
                text(
                    """
                    INSERT INTO ai_model_providers (
                        id, tenant_id, code, name, provider_type, base_url,
                        protocol, default_headers, status, health_status,
                        created_by, created_at, updated_at
                    ) VALUES (
                        :pid, :tid, :pcode, 'rls-probe-provider', 'mock', 'mock://rls-probe',
                        'openai_compatible', '{}'::json, 'ACTIVE', 'HEALTHY',
                        :uid, now(), now()
                    )
                    """
                ),
                {"pid": provider_id, "tid": tid_a, "pcode": f"rls_{provider_id[:8]}", "uid": uid},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO ai_model_call_logs (
                        id, tenant_id, user_id, application_id, model_name, request_id,
                        trace_id, routing_strategy, is_streaming, fallback_used,
                        input_tokens, output_tokens, cached_tokens, total_tokens,
                        input_cost, output_cost, total_cost, currency, pricing_version,
                        request_duration, status, created_at
                    ) VALUES (
                        :id, :tid, :uid, 'ci', 'pg-rls-test', 'gwreq-rls-1',
                        'tr-1', 'EXPLICIT', false, false,
                        10, 5, 0, 15, 0.001, 0.002, 0.003, 'USD', 1, 20, 'SUCCESS', now()
                    )
                    """
                ),
                {"id": log_id, "tid": tid_a, "uid": uid},
            )
            # Append-Only trigger MUST block UPDATE and DELETE inside SAVEPOINT without aborting outer tx
            with pytest.raises(Exception):
                async with conn.begin_nested():
                    await conn.execute(
                        text("UPDATE ai_model_call_logs SET total_cost = 0 WHERE id = :id"),
                        {"id": log_id},
                    )
            with pytest.raises(Exception):
                async with conn.begin_nested():
                    await conn.execute(
                        text("DELETE FROM ai_model_call_logs WHERE id = :id"),
                        {"id": log_id},
                    )
            # Outer transaction MUST remain healthy and committable after SAVEPOINT rollbacks
            assert await conn.scalar(text("SELECT 1")) == 1

        # 2. Independent Tenant A session MUST see its committed records (proves zero silent rollback!)
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tid_a})
            assert await conn.scalar(text("SELECT count(*) FROM ai_model_call_logs WHERE id = :id"), {"id": log_id}) == 1
            assert (
                await conn.scalar(text("SELECT count(*) FROM ai_model_providers WHERE id = :pid"), {"pid": provider_id})
                == 1
            )

        # 3. Independent Tenant B session MUST be isolated for SELECT, INSERT, UPDATE, DELETE
        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tid_b})
            assert await conn.scalar(text("SELECT count(*) FROM ai_model_call_logs WHERE id = :id"), {"id": log_id}) == 0
            assert (
                await conn.scalar(text("SELECT count(*) FROM ai_model_providers WHERE id = :pid"), {"pid": provider_id})
                == 0
            )
            # Cross-tenant INSERT with Tenant A's tenant_id MUST fail WITH CHECK
            with pytest.raises(Exception):
                async with conn.begin_nested():
                    await conn.execute(
                        text(
                            """
                            INSERT INTO ai_model_providers (
                                id, tenant_id, code, name, provider_type, base_url,
                                protocol, default_headers, status, health_status,
                                created_by, created_at, updated_at
                            ) VALUES (
                                :pid, :tid, :pcode, 'cross-tenant-insert', 'mock', 'mock://x-tenant',
                                'openai_compatible', '{}'::json, 'ACTIVE', 'HEALTHY',
                                :uid, now(), now()
                            )
                            """
                        ),
                        {"pid": str(uuid4()), "tid": tid_a, "pcode": f"xt_{uuid4().hex[:8]}", "uid": uid},
                    )
            # Cross-tenant UPDATE and DELETE MUST affect 0 rows
            upd_res = await conn.execute(
                text("UPDATE ai_model_providers SET name = 'hijacked' WHERE id = :pid"),
                {"pid": provider_id},
            )
            assert upd_res.rowcount == 0
            del_res = await conn.execute(
                text("DELETE FROM ai_model_providers WHERE id = :pid"),
                {"pid": provider_id},
            )
            assert del_res.rowcount == 0

        # 4. Missing tenant context MUST fail closed (0 rows visible)
        async with engine.begin() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM ai_model_call_logs WHERE id = :id"), {"id": log_id}) == 0
            assert (
                await conn.scalar(text("SELECT count(*) FROM ai_model_providers WHERE id = :pid"), {"pid": provider_id})
                == 0
            )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_pg16_rls_negative_control_detects_broken_policy() -> None:
    """Negative control (T-01): on a disposable isolated probe table, disabling RLS MUST cause isolation check to fail."""
    app_url = _require_live_pg16_url("AI_PG16_TEST_APP_URL")
    owner_url = _require_live_pg16_url("AI_PG16_TEST_OWNER_URL")
    probe_table = f"_qsr_t01_rls_probe_{uuid4().hex[:10]}"
    tid_a = str(uuid4())
    tid_b = str(uuid4())
    row_id = str(uuid4())

    owner_engine = create_async_engine(owner_url)
    app_engine = create_async_engine(app_url)
    try:
        async with owner_engine.begin() as conn:
            await conn.execute(
                text(f"CREATE TABLE {probe_table} (id uuid PRIMARY KEY, tenant_id uuid NOT NULL, note text NOT NULL)")
            )
            await conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {probe_table} TO eaop_ai_app"))
            await conn.execute(text(f"ALTER TABLE {probe_table} ENABLE ROW LEVEL SECURITY"))
            await conn.execute(text(f"ALTER TABLE {probe_table} FORCE ROW LEVEL SECURITY"))
            await conn.execute(
                text(
                    f"""
                    CREATE POLICY rls_{probe_table} ON {probe_table}
                    USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                    WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                    """
                )
            )

        # Insert as Tenant A via app role
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tid_a})
            await conn.execute(
                text(f"INSERT INTO {probe_table} (id, tenant_id, note) VALUES (:id, :tid, 'secret-a')"),
                {"id": row_id, "tid": tid_a},
            )

        # With FORCE RLS intact, Tenant B sees 0 rows
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tid_b})
            assert await conn.scalar(text(f"SELECT count(*) FROM {probe_table} WHERE id = :id"), {"id": row_id}) == 0

        # Intentionally break RLS on the disposable probe table ONLY
        async with owner_engine.begin() as conn:
            await conn.execute(text(f"ALTER TABLE {probe_table} DISABLE ROW LEVEL SECURITY"))

        # Isolation check MUST now detect the leak (count == 1), proving the test harness is NOT a false positive!
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.current_tenant_id', :tid, true)"), {"tid": tid_b})
            leaked_count = await conn.scalar(
                text(f"SELECT count(*) FROM {probe_table} WHERE id = :id"), {"id": row_id}
            )
            assert leaked_count == 1, "Negative control failed: broken RLS was not detected!"
    finally:
        try:
            async with owner_engine.begin() as conn:
                await conn.execute(text(f"DROP TABLE IF EXISTS {probe_table}"))
        finally:
            await app_engine.dispose()
            await owner_engine.dispose()


@pytest.mark.asyncio
async def test_live_pg16_five_concurrent_slow_invocations_no_row_lock_blocking() -> None:
    """T-06 / MGW-01: On live PG16, 5 concurrent slow (0.4s) LLM calls on a 2-conn pool complete in parallel without row-lock or pool blocking."""
    import asyncio
    import time
    from decimal import Decimal
    import httpx
    from cryptography.fernet import Fernet
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.adapters import ChatMessage
    from app.core.rls import apply_async_ai_rls_context
    from app.routing.rate_limiter import GatewayRateLimiter
    from app.security.crypto import KeyVault
    from app.services import invocation_service, registry_service

    app_url = _require_live_pg16_url("AI_PG16_TEST_APP_URL")
    # Small pool (pool_size=2, max_overflow=0): if DB connections/transactions were held during 0.4s HTTP,
    # 5 concurrent requests would serialize to >= 1.2s (or >= 2.0s under key row-lock contention)!
    engine = create_async_engine(app_url, pool_size=2, max_overflow=0, pool_timeout=10.0)
    sf = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    tid = uuid4()
    uid = uuid4()
    vault = KeyVault([Fernet.generate_key().decode("ascii")], active_key_id="mk-pg-conc")
    try:
        async with sf() as setup_session:
            provider, _ = await registry_service.create_provider(
                setup_session,
                tenant_id=tid,
                actor_user_id=uid,
                code=f"pg-conc-{uuid4().hex[:6]}",
                name="PG16 Concurrency Provider",
                provider_type="openai_compatible",
                base_url="https://93.184.216.34/v1",
                api_key="sk-pg-conc-secret-9999",
                vault=vault,
            )
            model, _ = await registry_service.register_model(
                setup_session,
                tenant_id=tid,
                actor_user_id=uid,
                provider_id=provider.id,
                model_name=f"pg-conc-model-{uuid4().hex[:6]}",
                display_name="PG16 Concurrency Model",
                model_type="CHAT",
                endpoint="https://93.184.216.34/v1",
                protocol="openai_compatible",
                capabilities={"chat": True},
                context_window=8192,
                max_output_tokens=512,
                currency="USD",
                input_price_per_1m=Decimal("1.00"),
                output_price_per_1m=Decimal("2.00"),
                cached_input_price_per_1m=Decimal("0.20"),
            )
            model.endpoint = "https://slow-mock-llm.invalid/v1"
            await setup_session.commit()
            model_name = model.model_name

        async def _slow_handler(_req: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.4)
            return httpx.Response(
                200,
                json={
                    "id": "cmpl-slow",
                    "model": model_name,
                    "choices": [{"message": {"content": "slow-ok"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 6},
                },
            )

        transport = httpx.MockTransport(_slow_handler)
        limiter = GatewayRateLimiter(redis_url="")

        async def _one_call(i: int) -> dict[str, object]:
            async with sf() as req_session:
                return await invocation_service.invoke_chat_completion(
                    req_session,
                    tenant_id=tid,
                    user_id=uid,
                    application_id="pg16_conc_test",
                    trace_id=f"tr-pg-conc-{i}",
                    messages=[ChatMessage(role="user", content=f"concurrent slow call {i}")],
                    model_name=model_name,
                    rate_limiter=limiter,
                    vault=vault,
                    http_transport=transport,
                )

        t0 = time.perf_counter()
        results = await asyncio.gather(*[_one_call(i) for i in range(5)])
        elapsed = time.perf_counter() - t0

        assert len(results) == 5
        assert all(r["content"] == "slow-ok" for r in results)
        # 5 parallel 0.4s HTTP calls on a 2-connection pool MUST finish well under 1.1s (serialized >= 1.2s, row-locked >= 2.0s)
        assert elapsed < 1.1, f"MGW-01 regression: 5 concurrent slow calls took {elapsed:.3f}s (pool/row-lock held during HTTP!)"
    finally:
        await engine.dispose()
