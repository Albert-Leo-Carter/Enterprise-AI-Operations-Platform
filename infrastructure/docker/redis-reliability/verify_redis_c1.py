#!/usr/bin/env python3
"""EAOP Phase 3.5 C1 — Isolated Redis 7 Reliability & ACL Verification Suite.

Runs ONLY against the isolated test container (`eaop-redis-c1-test` on 127.0.0.1:6391).
NEVER touches `eaop-iam-redis` or any production container/volume.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import uuid4

import redis.asyncio as aioredis
from redis.exceptions import NoPermissionError

REPO_ROOT = Path(__file__).resolve().parents[3]


def _activate_service_pkg(service_dir: str) -> None:
    """Switch active `app` package on sys.path between ai/model-gateway and ai/agent-engine."""
    gw_path = str(REPO_ROOT / "ai" / "model-gateway")
    agent_path = str(REPO_ROOT / "ai" / "agent-engine")
    for p in (gw_path, agent_path):
        while p in sys.path:
            sys.path.remove(p)
    for mod in [m for m in list(sys.modules) if m == "app" or m.startswith("app.")]:
        del sys.modules[mod]
    sys.path.insert(0, str(REPO_ROOT / "ai" / service_dir))


def _build_url(host: str, port: int, db: int, password: str, username: str | None = None) -> str:
    pw_enc = quote(password, safe="")
    if username:
        return f"redis://{quote(username, safe='')}:{pw_enc}@{host}:{port}/{db}"
    return f"redis://:{pw_enc}@{host}:{port}/{db}"


def _restart_isolated_container(container_name: str) -> float:
    if container_name != "eaop-redis-c1-test":
        raise RuntimeError(f"Safety refusal: refusing to restart non-test container '{container_name}'")
    t0 = time.perf_counter()
    ssh_target = os.environ.get("C1_SSH_RESTART_TARGET", "").strip()
    if ssh_target:
        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
        ssh_key = os.environ.get("C1_SSH_KEY", "").strip()
        if ssh_key:
            cmd.extend(["-i", ssh_key])
        cmd.extend([ssh_target, f"docker restart {container_name}"])
    else:
        cmd = ["docker", "restart", container_name]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"docker restart {container_name} failed: {res.stderr.strip()}")
    return time.perf_counter() - t0


async def _wait_for_ping(url: str, timeout_s: float = 15.0) -> float:
    t0 = time.perf_counter()
    deadline = t0 + timeout_s
    while time.perf_counter() < deadline:
        client = aioredis.from_url(url, decode_responses=True, socket_connect_timeout=1.0, socket_timeout=1.0)
        try:
            if await client.ping():
                return time.perf_counter() - t0
        except Exception:
            await asyncio.sleep(0.25)
        finally:
            await client.aclose()
    raise TimeoutError("Isolated Redis 7 test container did not become ready in time")


async def run_all_checks() -> dict[str, Any]:
    host = os.environ.get("C1_REDIS_HOST", "127.0.0.1")
    port = int(os.environ.get("C1_REDIS_PORT", "6391"))
    container = os.environ.get("C1_REDIS_CONTAINER", "eaop-redis-c1-test")
    allow_restart = os.environ.get("C1_ENABLE_CONTAINER_RESTART", "1") == "1"

    admin_pw = os.environ["C1_ADMIN_PASSWORD"]
    iam_pw = os.environ["C1_IAM_PASSWORD"]
    gw_pw = os.environ["C1_GW_PASSWORD"]
    agent_pw = os.environ["C1_AGENT_PASSWORD"]

    admin_url = _build_url(host, port, 0, admin_pw)
    iam_url = _build_url(host, port, 0, iam_pw, "eaop_iam_app")
    gw_url = _build_url(host, port, 1, gw_pw, "eaop_ai_gw")
    agent_url = _build_url(host, port, 2, agent_pw, "eaop_ai_agent")

    results: dict[str, Any] = {"checks": {}, "passed": 0, "failed": 0}

    def record(name: str, ok: bool, detail: dict[str, Any]) -> None:
        results["checks"][name] = {"status": "PASS" if ok else "FAIL", **detail}
        if ok:
            results["passed"] += 1
        else:
            results["failed"] += 1
            raise AssertionError(f"C1 check '{name}' FAILED: {detail}")

    admin = aioredis.from_url(admin_url, decode_responses=True)
    iam = aioredis.from_url(iam_url, decode_responses=True)
    gw = aioredis.from_url(gw_url, decode_responses=True)
    agent = aioredis.from_url(agent_url, decode_responses=True)

    try:
        # 1. Config & ACL File Persistence Check
        cfg_acl = await admin.config_get("aclfile")
        cfg_mm = await admin.config_get("maxmemory")
        cfg_pol = await admin.config_get("maxmemory-policy")
        cfg_aof = await admin.config_get("appendonly")
        cfg_fsync = await admin.config_get("appendfsync")
        acl_users = [line.split()[1] for line in await admin.execute_command("ACL", "LIST")]
        ok1 = (
            cfg_acl.get("aclfile") == "/usr/local/etc/redis/users.acl"
            and int(cfg_mm.get("maxmemory", "0")) == 268435456
            and cfg_pol.get("maxmemory-policy") == "noeviction"
            and cfg_aof.get("appendonly") == "yes"
            and cfg_fsync.get("appendfsync") == "everysec"
            and {"default", "eaop_iam_app", "eaop_ai_gw", "eaop_ai_agent"}.issubset(set(acl_users))
        )
        record(
            "01_acl_file_and_hardened_config",
            ok1,
            {
                "aclfile": cfg_acl.get("aclfile"),
                "maxmemory": int(cfg_mm.get("maxmemory", "0")),
                "maxmemory_policy": cfg_pol.get("maxmemory-policy"),
                "appendonly": cfg_aof.get("appendonly"),
                "appendfsync": cfg_fsync.get("appendfsync"),
                "acl_users": sorted(acl_users),
            },
        )

        # 2. DB 0 / DB 1 / DB 2 & Key Prefix Isolation
        tag = uuid4().hex[:8]
        iam_key = f"eaop:iam:revoked:jti:c1-{tag}"
        gw_key = f"eaop:ai:gateway:rpm:c1-{tag}"
        agent_key = f"eaop:ai:agent:fence:c1-{tag}"

        await iam.setex(iam_key, 300, "1")
        await gw.zadd(gw_key, {"req-1": time.time() * 1000.0})
        await gw.pexpire(gw_key, 65000)
        await agent.set(agent_key, "1", ex=300)

        # Verify each key landed in its dedicated logical DB
        assert await admin.exists(iam_key) == 1
        admin_db1 = aioredis.from_url(_build_url(host, port, 1, admin_pw), decode_responses=True)
        admin_db2 = aioredis.from_url(_build_url(host, port, 2, admin_pw), decode_responses=True)
        try:
            db0_has_gw = await admin.exists(gw_key)
            db1_has_gw = await admin_db1.exists(gw_key)
            db1_has_agent = await admin_db1.exists(agent_key)
            db2_has_agent = await admin_db2.exists(agent_key)
            db2_has_iam = await admin_db2.exists(iam_key)
            record(
                "02_db0_db1_db2_segregation",
                db0_has_gw == 0 and db1_has_gw == 1 and db1_has_agent == 0 and db2_has_agent == 1 and db2_has_iam == 0,
                {
                    "db0_iam": 1,
                    "db1_gw": db1_has_gw,
                    "db2_agent": db2_has_agent,
                    "cross_db_leaks": db0_has_gw + db1_has_agent + db2_has_iam,
                },
            )
        finally:
            await admin_db1.aclose()
            await admin_db2.aclose()

        # 3. Bidirectional ACL Key-Prefix Isolation (`eaop_ai_gw` <-> `eaop_ai_agent` <-> `eaop_iam_app`)
        denied_matrix: dict[str, str] = {}
        cross_probes = [
            ("gw_read_agent_key", gw, ("GET", agent_key)),
            ("gw_write_agent_key", gw, ("SET", f"eaop:ai:agent:forged:{tag}", "x")),
            ("gw_read_iam_key", gw, ("GET", iam_key)),
            ("gw_unprefixed_key", gw, ("SET", f"unprefixed:{tag}", "x")),
            ("agent_read_gw_key", agent, ("GET", gw_key)),
            ("agent_write_gw_key", agent, ("SET", f"eaop:ai:gateway:forged:{tag}", "x")),
            ("agent_read_iam_key", agent, ("GET", iam_key)),
            ("agent_unprefixed_key", agent, ("SET", f"unprefixed:{tag}", "x")),
            ("iam_read_gw_key", iam, ("GET", gw_key)),
            ("iam_read_agent_key", iam, ("GET", agent_key)),
        ]
        for label, client, cmd in cross_probes:
            try:
                await client.execute_command(*cmd)
                denied_matrix[label] = "UNEXPECTED_ALLOW"
            except NoPermissionError:
                denied_matrix[label] = "NOPERM"
        record(
            "03_prefix_and_user_isolation",
            all(v == "NOPERM" for v in denied_matrix.values()),
            {"probes": denied_matrix},
        )

        # 4. Dangerous Command Refusal (FLUSHDB, FLUSHALL, KEYS, CONFIG, ACL, DEBUG, SAVE, EVAL on gw)
        danger_matrix: dict[str, str] = {}
        danger_probes = [
            ("gw_FLUSHDB", gw, ("FLUSHDB",)),
            ("gw_FLUSHALL", gw, ("FLUSHALL",)),
            ("gw_KEYS", gw, ("KEYS", "*")),
            ("gw_SCAN", gw, ("SCAN", 0)),
            ("gw_CONFIG_GET", gw, ("CONFIG", "GET", "maxmemory")),
            ("gw_ACL_LIST", gw, ("ACL", "LIST")),
            ("gw_EVAL", gw, ("EVAL", "return 1", 0)),
            ("agent_FLUSHDB", agent, ("FLUSHDB",)),
            ("agent_FLUSHALL", agent, ("FLUSHALL",)),
            ("agent_KEYS", agent, ("KEYS", "*")),
            ("agent_SCAN", agent, ("SCAN", 0)),
            ("agent_CONFIG_GET", agent, ("CONFIG", "GET", "maxmemory")),
            ("agent_ACL_LIST", agent, ("ACL", "LIST")),
            ("agent_BGSAVE", agent, ("BGSAVE",)),
            ("iam_FLUSHDB", iam, ("FLUSHDB",)),
            ("iam_FLUSHALL", iam, ("FLUSHALL",)),
            ("iam_CONFIG_GET", iam, ("CONFIG", "GET", "maxmemory")),
        ]
        for label, client, cmd in danger_probes:
            try:
                await client.execute_command(*cmd)
                danger_matrix[label] = "UNEXPECTED_ALLOW"
            except NoPermissionError:
                danger_matrix[label] = "NOPERM"
        record(
            "04_dangerous_commands_denied",
            all(v == "NOPERM" for v in danger_matrix.values()),
            {"probes": danger_matrix},
        )

        # 5. Real Container Restart -> ACL Reload & AOF Key Persistence
        if allow_restart:
            restart_s = _restart_isolated_container(container)
            ready_s = await _wait_for_ping(admin_url)
            # Re-open fresh clients after restart and assert ACL + keys automatically persisted!
            for c in (admin, iam, gw, agent):
                await c.aclose()
            admin = aioredis.from_url(admin_url, decode_responses=True)
            iam = aioredis.from_url(iam_url, decode_responses=True)
            gw = aioredis.from_url(gw_url, decode_responses=True)
            agent = aioredis.from_url(agent_url, decode_responses=True)

            iam_val = await iam.get(iam_key)
            gw_card = await gw.zcard(gw_key)
            agent_val = await agent.get(agent_key)
            post_acl_users = sorted(line.split()[1] for line in await admin.execute_command("ACL", "LIST"))
            record(
                "05_restart_acl_and_aof_recovery",
                iam_val == "1"
                and gw_card == 1
                and agent_val == "1"
                and {"default", "eaop_iam_app", "eaop_ai_gw", "eaop_ai_agent"}.issubset(set(post_acl_users)),
                {
                    "restart_seconds": round(restart_s, 3),
                    "ready_seconds": round(ready_s, 3),
                    "iam_persisted": iam_val == "1",
                    "gw_zset_persisted": gw_card == 1,
                    "agent_fence_persisted": agent_val == "1",
                    "acl_users_after_restart": post_acl_users,
                },
            )
        else:
            results["checks"]["05_restart_acl_and_aof_recovery"] = {"status": "SKIPPED_LOCAL_TUNNEL"}

        # 6. M3 GatewayRateLimiter: Sliding Window, Disconnect/Reconnect & Post-Restart Recovery
        _activate_service_pkg("model-gateway")
        from app.core.errors import RateLimitExceededError as GwRateLimitErr
        from app.routing.rate_limiter import GatewayRateLimiter, QuotaCheckSpec

        limiter = GatewayRateLimiter(redis_url=gw_url, key_prefix="eaop:ai:gateway:")
        scope = f"c1-gw-{tag}"
        spec = [QuotaCheckSpec(scope_label=scope, scope_key=scope, rpm_limit=2, tpm_limit=1000, max_concurrency=1)]
        h1 = await limiter.check_health()
        k1 = await limiter.acquire(spec, request_id="c1-r1", estimated_tokens=200)
        assert limiter.last_backend == "redis"

        # Concurrency limit enforced via live Redis
        conc_blocked = False
        try:
            await limiter.acquire(spec, request_id="c1-r2", estimated_tokens=100)
        except GwRateLimitErr:
            conc_blocked = True
        await limiter.release(k1)

        # Force disconnect via CLIENT KILL (simulating network blip) -> automatic reconnect!
        await admin.execute_command("CLIENT", "KILL", "USER", "eaop_ai_gw")
        k2 = await limiter.acquire(spec, request_id="c1-r2", estimated_tokens=200)
        await limiter.reconcile_actual_tokens(spec, request_id="c1-r2", estimated_tokens=200, actual_tokens=350)
        await limiter.release(k2)
        h2 = await limiter.check_health()

        # Third request within 60s MUST be blocked by RPM limit = 2 even after reconnect
        rpm_blocked = False
        try:
            await limiter.acquire(spec, request_id="c1-r3", estimated_tokens=50)
        except GwRateLimitErr:
            rpm_blocked = True

        # Cleanup scoped M3 test keys
        await gw.delete(
            limiter.make_key("rpm", scope),
            limiter.make_key("tpm", scope),
            limiter.make_key("conc", scope),
        )
        await limiter.reset_connection()
        record(
            "06_m3_rate_limiter_reconnect_and_window",
            h1["status"] == "ok" and h2["status"] == "ok" and conc_blocked and rpm_blocked,
            {
                "health_before": h1["status"],
                "health_after_client_kill": h2["status"],
                "concurrency_blocked": conc_blocked,
                "rpm_blocked_after_reconnect": rpm_blocked,
                "last_backend": limiter.last_backend,
            },
        )

        # 7. M4 RunCoordinator: Lua Safe Release, Stale Counter Protection, TTL Expiry, Fencing Monotonicity & Concurrency Race
        _activate_service_pkg("agent-engine")

        from app.core.errors import ConflictError as AgentConflictErr
        from app.runtime.coordinator import RunCoordinator

        coord = RunCoordinator(redis_url=agent_url, key_prefix="eaop:ai:agent:")
        tid, aid, rid = uuid4(), uuid4(), uuid4()
        ch1 = await coord.check_health()
        lease1 = await coord.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=rid, worker_id="c1-w1", ttl_seconds=10, max_agent_concurrency=2
        )
        ttl_val = await agent.ttl(lease1.lock_key)

        # Stale worker with forged token MUST fail release AND MUST NOT decrement concurrency counter!
        stale = type(lease1)(
            run_id=lease1.run_id,
            lock_key=lease1.lock_key,
            owner_token="c1-stale:forged",
            fencing_token=lease1.fencing_token,
            ttl_seconds=10,
            concurrency_keys=lease1.concurrency_keys,
        )
        stale_released = await coord.release_run_lease(stale)
        conc_after_stale = int(await agent.get(lease1.concurrency_keys[0]) or "0")
        owner_still_holds = (await agent.get(lease1.lock_key)) == lease1.owner_token

        # Legitimate owner release returns True and zeroes concurrency counter
        owner_released = await coord.release_run_lease(lease1)
        conc_after_owner = int(await agent.get(lease1.concurrency_keys[0]) or "0")

        record(
            "07_m4_lua_safe_release_and_stale_counter_guard",
            ch1["status"] == "ok"
            and 1 <= ttl_val <= 10
            and stale_released is False
            and owner_still_holds is True
            and conc_after_stale == 1
            and owner_released is True
            and conc_after_owner == 0,
            {
                "initial_ttl": ttl_val,
                "stale_released": stale_released,
                "owner_still_holds": owner_still_holds,
                "conc_after_stale": conc_after_stale,
                "owner_released": owner_released,
                "conc_after_owner": conc_after_owner,
            },
        )

        # 8. TTL Auto-Expiry & Monotonic Fencing Token (including restart + floor enforcement)
        lease2 = await coord.acquire_run_lease(tenant_id=tid, agent_id=aid, run_id=rid, worker_id="c1-w2", ttl_seconds=10)
        assert lease2.fencing_token == 2
        await agent.pexpire(lease2.lock_key, 200)
        await asyncio.sleep(0.35)
        expired_gone = (await agent.get(lease2.lock_key)) is None

        # Force CLIENT KILL disconnect before acquiring lease3
        await admin.execute_command("CLIENT", "KILL", "USER", "eaop_ai_agent")
        lease3 = await coord.acquire_run_lease(tenant_id=tid, agent_id=aid, run_id=rid, worker_id="c1-w3", ttl_seconds=10)
        assert lease3.fencing_token == 3
        await coord.release_run_lease(lease3)

        # Simulate cold restart / lost Redis fence key while PG16 knows fencing_token=10
        fence_key = coord.make_key("fence", str(rid))
        await agent.delete(fence_key)
        lease4 = await coord.acquire_run_lease(
            tenant_id=tid, agent_id=aid, run_id=rid, worker_id="c1-w4", ttl_seconds=10, min_fencing_token=10
        )
        await coord.release_run_lease(lease4)

        record(
            "08_ttl_expiry_reconnect_and_fencing_monotonicity",
            expired_gone and lease2.fencing_token == 2 and lease3.fencing_token == 3 and lease4.fencing_token == 11,
            {
                "ttl_auto_expired": expired_gone,
                "fencing_sequence": [lease1.fencing_token, lease2.fencing_token, lease3.fencing_token, lease4.fencing_token],
                "cold_floor_enforced": lease4.fencing_token == 11,
            },
        )

        # 9. Concurrent Multi-Worker Race Protection (12 simultaneous workers competing for 1 run_id)
        race_rid = uuid4()
        winners = []
        conflicts = 0

        async def _contend(idx: int) -> None:
            nonlocal conflicts
            try:
                ls = await coord.acquire_run_lease(
                    tenant_id=tid, agent_id=aid, run_id=race_rid, worker_id=f"race-w-{idx}", ttl_seconds=15
                )
                winners.append(ls)
            except AgentConflictErr:
                conflicts += 1

        await asyncio.gather(*(_contend(i) for i in range(12)))
        for ls in winners:
            await coord.release_run_lease(ls)

        record(
            "09_concurrent_worker_race_protection",
            len(winners) == 1 and conflicts == 11,
            {"contenders": 12, "winners": len(winners), "conflicts": conflicts},
        )

        # 10. Real Container Restart While Live M3 & M4 Clients Hold Open Pools -> Seamless Business Recovery
        if allow_restart:
            # Re-open live M3 limiter & keep M4 coord live before container restart
            _activate_service_pkg("model-gateway")
            from app.routing.rate_limiter import GatewayRateLimiter as GwLimiter2, QuotaCheckSpec as GwSpec2

            live_limiter = GwLimiter2(redis_url=gw_url, key_prefix="eaop:ai:gateway:")
            restart_scope = f"c1-restart-{tag}"
            restart_spec = [
                GwSpec2(
                    scope_label=restart_scope,
                    scope_key=restart_scope,
                    rpm_limit=2,
                    tpm_limit=1000,
                    max_concurrency=2,
                )
            ]
            pre_k = await live_limiter.acquire(restart_spec, request_id="pre-1", estimated_tokens=100)
            await live_limiter.release(pre_k)

            pre_rid = uuid4()
            pre_lease = await coord.acquire_run_lease(
                tenant_id=tid, agent_id=aid, run_id=pre_rid, worker_id="pre-restart", ttl_seconds=20
            )
            await coord.release_run_lease(pre_lease)
            assert pre_lease.fencing_token == 1

            # Trigger REAL Redis 7 container restart while live_limiter and coord hold open pools!
            restart_s2 = _restart_isolated_container(container)
            ready_s2 = await _wait_for_ping(admin_url)

            # SAME live_limiter and coord instances must automatically recover and preserve AOF state!
            post_k = await live_limiter.acquire(restart_spec, request_id="post-2", estimated_tokens=100)
            await live_limiter.release(post_k)
            post_rpm_enforced = False
            try:
                await live_limiter.acquire(restart_spec, request_id="post-3", estimated_tokens=100)
            except Exception as exc:
                if "RPM limit exceeded" in str(exc):
                    post_rpm_enforced = True

            post_lease = await coord.acquire_run_lease(
                tenant_id=tid, agent_id=aid, run_id=pre_rid, worker_id="post-restart", ttl_seconds=20
            )
            await coord.release_run_lease(post_lease)

            # Re-open cleanup clients after 2nd restart
            for c in (admin, iam, gw, agent):
                await c.aclose()
            admin = aioredis.from_url(admin_url, decode_responses=True)
            iam = aioredis.from_url(iam_url, decode_responses=True)
            gw = aioredis.from_url(gw_url, decode_responses=True)
            agent = aioredis.from_url(agent_url, decode_responses=True)

            await gw.delete(
                live_limiter.make_key("rpm", restart_scope),
                live_limiter.make_key("tpm", restart_scope),
                live_limiter.make_key("conc", restart_scope),
            )
            await agent.delete(
                coord.make_key("lock", str(pre_rid)),
                coord.make_key("fence", str(pre_rid)),
            )
            await live_limiter.reset_connection()

            record(
                "10_live_m3_m4_post_restart_recovery",
                live_limiter.last_backend == "redis"
                and post_rpm_enforced
                and coord.last_backend == "redis"
                and post_lease.fencing_token == 2,
                {
                    "restart_seconds": round(restart_s2, 3),
                    "ready_seconds": round(ready_s2, 3),
                    "m3_backend_after_restart": live_limiter.last_backend,
                    "m3_aof_window_rpm_enforced": post_rpm_enforced,
                    "m4_backend_after_restart": coord.last_backend,
                    "m4_fencing_after_restart": post_lease.fencing_token,
                },
            )
        else:
            results["checks"]["10_live_m3_m4_post_restart_recovery"] = {"status": "SKIPPED_LOCAL_TUNNEL"}

        # Final cleanup of scoped C1 keys (NEVER FLUSHDB / FLUSHALL!)
        await iam.delete(iam_key)
        await gw.delete(gw_key)
        await agent.delete(
            agent_key,
            coord.make_key("lock", str(rid)),
            coord.make_key("fence", str(rid)),
            coord.make_key("lock", str(race_rid)),
            coord.make_key("fence", str(race_rid)),
            coord.make_key("conc:tenant", str(tid)),
            coord.make_key("conc:agent", f"{tid}:{aid}"),
        )
        await coord.reset_connection()
    finally:
        for c in (admin, iam, gw, agent):
            await c.aclose()

    return results


def main() -> int:
    report = asyncio.run(run_all_checks())
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
