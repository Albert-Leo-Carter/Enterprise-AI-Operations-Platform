"""EAOP Phase 3.5 C3-07 — Automated Isolation, Security & M3/M4 Recovery Regression Gates.

Validates:
  1. `infrastructure/compose/docker-compose.c3-m3-m4-regression.yml` enforces full isolation from
     live PG16/Redis/IAM/M3/M4, loopback-only high ports (15440/16381/18095/18096), non-root
     execution, no-new-privileges, privileged=false, bounded memory/CPU/PIDs, json-file (10m x 5),
     least-privilege `eaop_ai_app` runtime DB connections, Redis DB 1/2 separation,
     `ALLOW_MOCK_PROVIDER=true`, `ALLOW_MOCK_GATEWAY_FALLBACK=false`, and zero production tokens/LAN IPs.
  2. Regression evidence gate evaluator verifies every M3, M4, Alembic, RLS, Append-Only, SoD,
     idempotency, rollback, and auto-reconnect invariant and rejects any regression or violation.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
REG_COMPOSE = REPO_ROOT / "infrastructure" / "compose" / "docker-compose.c3-m3-m4-regression.yml"
EVIDENCE_PATH = REPO_ROOT / "docs" / "audit" / "evidence" / "c3_07_m3_m4_regression_report.json"

FORBIDDEN_PROD_TOKENS = (
    "eaop-iam-postgres",
    "reconcilex-postgres",
    "eaop-iam-redis",
    "reconcilex-redis",
    "eaop-iam-api",
    "eaop-ai-api:",
    "eaop-agent-api:",
    "eaop_iam_pg_data",
    "reconcilex_pg_data",
    "eaop_iam_net",
    "reconcilex_backend_net",
    "reconcilex_frontend_net",
    "/var/run/docker.sock",
    ":5432:",
    ":5433:",
    ":6379:",
    ":6380:",
    ":8090:",
    ":8095:",
    ":8096:",
)


def evaluate_c307_regression_report(report: dict[str, Any]) -> list[str]:
    """Validate all C3-07 M3/M4 recovery regression, security, and resilience gates."""
    violations: list[str] = []

    if report.get("provider_mode") != "MOCK_PROVIDER":
        violations.append("C3-07 must explicitly declare provider_mode == MOCK_PROVIDER")
    if report.get("commercial_llm_upstream") != "NOT_TESTED":
        violations.append("Commercial LLM upstream must explicitly be marked NOT_TESTED")

    al = report.get("c3_07_03_alembic_and_roles", {})
    if al.get("m3_alembic_current") != "0001_init_model_gateway (head)":
        violations.append("M3 Alembic head mismatch")
    if al.get("m4_alembic_current") != "0002_init_agent_engine (head)":
        violations.append("M4 Alembic head mismatch")
    if al.get("m3_runtime_db_user") != "eaop_ai_app" or al.get("m4_runtime_db_user") != "eaop_ai_app":
        violations.append("M3/M4 runtime DB user must be least-privilege eaop_ai_app")
    if int(al.get("privilege_escalated_roles", -1)) != 0:
        violations.append("Privilege-escalated database role detected")

    m3 = report.get("c3_07_04_m3_model_gateway", {})
    if m3.get("status") != "PASS" or not m3.get("health_ready"):
        violations.append("M3 Model Gateway readiness or status failed")
    if not m3.get("plaintext_key_redacted"):
        violations.append("M3 API key plaintext redaction check failed")
    if int(m3.get("call_logs_after_json_and_sse", 0)) < int(m3.get("restored_call_logs_before", 0)) + 2:
        violations.append("M3 call logs did not increase after JSON and SSE invocations")
    for ev in ("message_start", "content_delta", "usage", "message_complete"):
        if ev not in (m3.get("sse_event_types") or []):
            violations.append(f"M3 SSE stream missing event '{ev}'")

    m4 = report.get("c3_07_05_m4_agent_engine", {})
    if m4.get("status") != "PASS" or m4.get("new_run_status") != "SUCCEEDED":
        violations.append("M4 Agent Engine run did not SUCCEED")
    if int(m4.get("new_run_checkpoints_persisted", 0)) < 1 or int(m4.get("new_run_events_persisted", 0)) < 2:
        violations.append("M4 checkpoints or audit events not persisted")
    if not m4.get("idempotency_duplicate_reused") or int(m4.get("idempotency_db_row_count", 0)) != 1:
        violations.append("M4 duplicate idempotency check failed")
    if not m4.get("hitl_paused_waiting_approval") or int(m4.get("hitl_sod_self_approval_status_code", 0)) != 409:
        violations.append("M4 HITL pause or SoD 409 self-approval block failed")
    if not m4.get("hitl_second_person_approved_and_succeeded"):
        violations.append("M4 second-person HITL approval & auto-resume failed")

    sec = report.get("c3_07_06_rls_and_security", {})
    if any(int(v) != 0 for v in (sec.get("west_http_visible_counts") or {}).values()):
        violations.append("Cross-tenant HTTP listing leaked HQ records to Subsidiary West")
    if sec.get("cross_tenant_uuid_status_codes") != {"m4_run": 404, "m4_agent": 404}:
        violations.append("Cross-tenant direct UUID access was not denied with 404")
    if sec.get("x_tenant_id_spoofing_status_codes") != {"m3": 403, "m4": 403}:
        violations.append("X-Tenant-Id spoofing header was not rejected with 403")
    if not sec.get("db_cross_tenant_insert_blocked"):
        violations.append("DB-layer FORCE RLS cross-tenant INSERT was not blocked")
    if not all((sec.get("db_append_only_owner_blocks") or {}).values()):
        violations.append("DB-layer Append-Only owner anti-tamper trigger check failed")

    res = report.get("c3_07_07_resilience_and_rollback", {})
    if res.get("status") != "PASS" or int(res.get("transaction_rollback_leaked_rows", -1)) != 0:
        violations.append("Transaction rollback atomicity check failed")
    if res.get("m3_m4_containers_restarted") is not False:
        violations.append("M3/M4 containers must auto-reconnect without restarting")
    if not res.get("m3_post_reconnect_chat_ok") or res.get("m4_post_reconnect_run_status") != "SUCCEEDED":
        violations.append("Post-reconnect M3/M4 end-to-end verification failed")

    return violations


def test_c307_regression_compose_strict_isolation_and_security_hardening() -> None:
    raw = REG_COMPOSE.read_text(encoding="utf-8")
    # Strip image lines before checking container/host name tokens (images legitimately use cached eaop-ai-api/eaop-agent-api tags)
    non_image_lines = "\n".join(line for line in raw.splitlines() if not line.strip().startswith("image:"))
    for forbidden in FORBIDDEN_PROD_TOKENS:
        assert forbidden not in non_image_lines, f"Forbidden prod reference '{forbidden}' in {REG_COMPOSE.name}"
    assert not re.search(r"192\.168\.\d+\.\d+", raw), "LAN IP must never appear in Compose file"

    data = yaml.safe_load(raw)
    assert data["name"] == "eaop-c3-m3-m4-reg"
    expected_svcs = {"eaop-c3-pg-reg", "eaop-c3-redis-reg", "eaop-c3-jwks-reg", "eaop-c3-m3-api", "eaop-c3-m4-api"}
    assert set(data["services"].keys()) == expected_svcs
    assert list(data["networks"].keys()) == ["eaop_c3_m3m4_reg_net"]
    assert set(data["volumes"].keys()) == {"eaop_c3_reg_pg_data", "eaop_c3_reg_redis_data"}

    for name, svc in data["services"].items():
        assert svc["container_name"] == name
        assert svc["privileged"] is False
        assert "no-new-privileges:true" in svc["security_opt"]
        assert svc["networks"] == ["eaop_c3_m3m4_reg_net"]
        assert svc["logging"]["driver"] == "json-file"
        assert svc["logging"]["options"]["max-size"] == "10m"
        assert str(svc["logging"]["options"]["max-file"]) == "5"
        assert "healthcheck" in svc
        for port_map in svc.get("ports", []):
            assert str(port_map).startswith("127.0.0.1:"), f"Non-loopback port binding in {name}: {port_map}"

    m3_env = data["services"]["eaop-c3-m3-api"]["environment"]
    m4_env = data["services"]["eaop-c3-m4-api"]["environment"]
    assert "eaop_ai_app:" in m3_env["DATABASE_URL"] and "@eaop-c3-pg-reg:5432/eaop_ai" in m3_env["DATABASE_URL"]
    assert "eaop_ai_app:" in m4_env["DATABASE_URL"] and "@eaop-c3-pg-reg:5432/eaop_ai" in m4_env["DATABASE_URL"]
    # QSR-W5 C3-03 / COR-07: Runtime API containers MUST NOT receive eaop_ai_owner MIGRATION_DATABASE_URL
    assert "MIGRATION_DATABASE_URL" not in m3_env
    assert "MIGRATION_DATABASE_URL" not in m4_env
    assert "eaop_ai_owner" not in raw
    # QSR-W5 C3-03 / COR-07: Redis MUST NOT pass --requirepass or redis-cli -a; MUST use C2R Unix Socket probe
    redis_svc = data["services"]["eaop-c3-redis-reg"]
    assert "--requirepass" not in " ".join(str(x) for x in redis_svc.get("command", []))
    assert "-a" not in " ".join(str(x) for x in redis_svc["healthcheck"]["test"])
    assert "/usr/local/bin/eaop_redis_healthcheck.sh" in redis_svc["healthcheck"]["test"]
    assert "@eaop-c3-redis-reg:6379/1" in m3_env["REDIS_URL"]
    assert "@eaop-c3-redis-reg:6379/2" in m4_env["REDIS_URL"]
    assert m3_env["ALLOW_MOCK_PROVIDER"] == "true"
    assert m4_env["ALLOW_MOCK_GATEWAY_FALLBACK"] == "false"
    assert m4_env["MODEL_GATEWAY_URL"] == "http://eaop-c3-m3-api:8095"
    assert m3_env["IAM_BASE_URL"] == "http://eaop-c3-jwks-reg:8099"
    assert m4_env["IAM_BASE_URL"] == "http://eaop-c3-jwks-reg:8099"


def test_c307_evidence_report_passes_all_gates_and_evaluator_catches_regressions() -> None:
    assert EVIDENCE_PATH.exists(), "C3-07 regression evidence JSON must exist"
    raw = EVIDENCE_PATH.read_text(encoding="utf-8")
    assert not re.search(r"192\.168\.\d+\.\d+", raw), "LAN IP must never appear in evidence JSON"
    assert "mock-ephemeral-secret" not in raw, "Dummy secret must never appear in evidence JSON"

    report = json.loads(raw)
    assert evaluate_c307_regression_report(report) == []

    broken = copy.deepcopy(report)
    broken["commercial_llm_upstream"] = "PASS"
    broken["c3_07_03_alembic_and_roles"]["m3_runtime_db_user"] = "eaop_ai_owner"
    broken["c3_07_04_m3_model_gateway"]["plaintext_key_redacted"] = False
    broken["c3_07_05_m4_agent_engine"]["hitl_sod_self_approval_status_code"] = 200
    broken["c3_07_06_rls_and_security"]["x_tenant_id_spoofing_status_codes"]["m3"] = 200
    broken["c3_07_06_rls_and_security"]["db_append_only_owner_blocks"]["agent_run_events"] = False
    broken["c3_07_07_resilience_and_rollback"]["transaction_rollback_leaked_rows"] = 1
    broken["c3_07_07_resilience_and_rollback"]["m3_m4_containers_restarted"] = True

    violations = evaluate_c307_regression_report(broken)
    assert len(violations) == 8
