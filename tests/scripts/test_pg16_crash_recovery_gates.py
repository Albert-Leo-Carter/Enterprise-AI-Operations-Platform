"""EAOP Phase 3.5 C3-05 — Automated PostgreSQL 16 Crash Recovery Security, Durability & Evidence Gates.

Validates:
  1. Isolated PG16 crash drill Compose manifest (`docker-compose.c3-pg-crash.yml`) enforces
     non-root UID/GID 999:999, restart: unless-stopped, privileged=false, no-new-privileges,
     loopback-only high port (127.0.0.1:15437:5432), isolated network & volume, memory/CPU/PID
     limits, json-file log rotation (10m x 5), pg_isready healthcheck, required ephemeral password
     injection, ACID crash-durability flags (fsync=on, synchronous_commit=on, full_page_writes=on),
     and zero production container/volume/network/IP references.
  2. Crash consistency gate evaluator accurately passes 100% ACID / RLS / Append-Only / index /
     Docker auto-recovery evidence and catches any tampering, data loss, uncommitted leak,
     invalid index, dropped RLS/trigger, stale lock, or missed auto-restart.
  3. Recorded C3-05 crash consistency JSON evidence passes every gate with zero sensitive tokens.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CRASH_COMPOSE = REPO_ROOT / "infrastructure" / "compose" / "docker-compose.c3-pg-crash.yml"
EVIDENCE_PATH = REPO_ROOT / "docs" / "audit" / "evidence" / "c3_05_crash_consistency_report.json"

FORBIDDEN_PROD_TOKENS = (
    "eaop-iam-postgres",
    "reconcilex-postgres",
    "eaop_iam_pg_data",
    "reconcilex_pg_data",
    "eaop_iam_net",
    "reconcilex_backend_net",
    "reconcilex_frontend_net",
    "/var/run/docker.sock",
    ":5432:",
    ":5433:",
)

EXPECTED_ALEMBIC_HEADS = {
    "eaop_iam": "0001_init_eaop_iam",
    "eaop_ai_model_gateway": "0001_init_model_gateway",
    "eaop_ai_agent_engine": "0002_init_agent_engine",
    "reconcilex": "0005_add_iam_identity_mapping",
}


def evaluate_crash_recovery_report(report: dict[str, Any]) -> list[str]:
    """Validate C3-05 crash recovery consistency, security, and RTO invariants."""
    violations: list[str] = []

    acid = report.get("acid_consistency", {})
    if acid.get("phase1_committed_sha256_pre") != acid.get("phase1_committed_sha256_post"):
        violations.append("Phase-1 committed markers SHA256 mismatch across crash recovery")
    if not acid.get("phase1_committed_sha256_matched"):
        violations.append("phase1_committed_sha256_matched must be True")
    if acid.get("phase2_committed_markers_preserved") != acid.get("phase2_committed_markers_expected"):
        violations.append("Phase-2 committed markers lost across Docker auto-restart")
    if float(acid.get("committed_data_durability_pct", 0.0)) != 100.0:
        violations.append("committed_data_durability_pct must equal 100.0")
    if int(acid.get("uncommitted_leaked_rows", -1)) != 0:
        violations.append("Uncommitted INSERT rows leaked after crash recovery")
    if int(acid.get("uncommitted_dirty_updates", -1)) != 0:
        violations.append("Uncommitted UPDATE mutations leaked after crash recovery")
    if float(acid.get("uncommitted_rollback_pct", 0.0)) != 100.0:
        violations.append("uncommitted_rollback_pct must equal 100.0")

    rows = report.get("row_counts_post_crash", {})
    if int(rows.get("total", -1)) != int(rows.get("expected_total", -2)):
        violations.append(
            f"Row count mismatch: total={rows.get('total')} != expected={rows.get('expected_total')}"
        )

    alembic = report.get("alembic_revisions_post_crash", {})
    for chain, expected_rev in EXPECTED_ALEMBIC_HEADS.items():
        if alembic.get(chain) != expected_rev:
            violations.append(f"Alembic drift on {chain}: got {alembic.get(chain)!r}, expected {expected_rev!r}")

    sec = report.get("security_and_structural_post_crash", {})
    if int(sec.get("tables_total", 0)) != 69:
        violations.append(f"Expected 69 tables post-crash, got {sec.get('tables_total')}")
    if int(sec.get("indexes_total", 0)) != 233:
        violations.append(f"Expected 233 indexes post-crash, got {sec.get('indexes_total')}")
    if int(sec.get("invalid_indexes", -1)) != 0:
        violations.append(f"Invalid/unready indexes detected post-crash: {sec.get('invalid_indexes')}")
    if int(sec.get("force_rls_tables", 0)) != 57:
        violations.append(f"Expected 57 FORCE RLS tables post-crash, got {sec.get('force_rls_tables')}")
    if int(sec.get("append_only_triggers", 0)) != 11:
        violations.append(f"Expected 11 Append-Only triggers post-crash, got {sec.get('append_only_triggers')}")
    if not sec.get("rls_live_isolation_verified"):
        violations.append("Post-crash live FORCE RLS isolation verification failed")
    if not sec.get("append_only_owner_tamper_blocked"):
        violations.append("Post-crash Append-Only owner anti-tamper gate failed")
    if int(sec.get("stale_ungranted_locks", -1)) != 0:
        violations.append(f"Stale ungranted locks remained post-crash: {sec.get('stale_ungranted_locks')}")
    if int(sec.get("stale_idle_in_transaction", -1)) != 0:
        violations.append(
            f"Stale idle-in-transaction sessions remained post-crash: {sec.get('stale_idle_in_transaction')}"
        )
    if not sec.get("post_crash_fresh_write_verified"):
        violations.append("Post-crash fresh write probe did not pass")

    rto = report.get("rto_metrics_ms", {})
    if int(rto.get("restart_count_after_scenario_c", 0)) < 1:
        violations.append("Docker unless-stopped auto-restart count did not increment")
    for metric_key in (
        "scenario_a_sigkill_restart_to_pg_ready_ms",
        "scenario_a_sigkill_restart_to_healthy_ms",
        "scenario_b_backend_sigkill_inplace_recovery_ms",
        "scenario_c_docker_auto_restart_ms",
        "scenario_c_auto_restart_to_pg_ready_ms",
        "scenario_c_auto_restart_to_healthy_ms",
    ):
        val = int(rto.get(metric_key, 0))
        if val <= 0 or val > 60_000:
            violations.append(f"RTO metric {metric_key}={val}ms outside acceptable (0, 60000] ms window")

    return violations


def test_c305_crash_compose_isolation_security_and_durability_hardening() -> None:
    raw = CRASH_COMPOSE.read_text(encoding="utf-8")
    for forbidden in FORBIDDEN_PROD_TOKENS:
        assert forbidden not in raw, f"Forbidden production reference '{forbidden}' found in {CRASH_COMPOSE.name}"
    assert not re.search(r"192\.168\.\d+\.\d+", raw), "LAN IP must never appear in crash Compose file"

    data = yaml.safe_load(raw)
    assert data["name"] == "eaop-c3-pg-crash"
    svc = data["services"]["eaop-c3-pg-crash"]
    assert svc["image"] == "postgres:16-bookworm"
    assert svc["container_name"] == "eaop-c3-pg-crash"
    assert str(svc["user"]) == "999:999"
    assert svc["restart"] == "unless-stopped"
    assert svc["privileged"] is False
    assert "no-new-privileges:true" in svc["security_opt"]
    assert svc["ports"] == ["127.0.0.1:15437:5432"]
    assert svc["networks"] == ["eaop_c3_crash_net"]
    assert svc["volumes"] == ["eaop_c3_crash_data:/var/lib/postgresql/data"]
    assert svc["mem_limit"] == "512m"
    assert svc["memswap_limit"] == "512m"
    assert float(svc["cpus"]) <= 2.0
    assert int(svc["pids_limit"]) <= 512
    assert svc["logging"]["driver"] == "json-file"
    assert svc["logging"]["options"]["max-size"] == "10m"
    assert str(svc["logging"]["options"]["max-file"]) == "5"
    assert "pg_isready" in " ".join(svc["healthcheck"]["test"])
    assert "C3_CRASH_SUPERPASS:?" in svc["environment"]["POSTGRES_PASSWORD"]

    cmd_joined = " ".join(str(x) for x in svc["command"])
    for flag in (
        "fsync=on",
        "synchronous_commit=on",
        "full_page_writes=on",
        "wal_level=replica",
        "archive_mode=off",
        "log_checkpoints=on",
    ):
        assert flag in cmd_joined, f"Missing PG16 crash durability parameter '{flag}'"

    assert "eaop_c3_crash_net" in data["networks"]
    assert "eaop_c3_crash_data" in data["volumes"]


def test_c305_crash_consistency_evaluator_detects_acid_security_and_rto_violations() -> None:
    baseline = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    assert evaluate_crash_recovery_report(baseline) == []

    broken = copy.deepcopy(baseline)
    broken["acid_consistency"]["phase1_committed_sha256_post"] = "0" * 64
    broken["acid_consistency"]["uncommitted_leaked_rows"] = 1
    broken["security_and_structural_post_crash"]["invalid_indexes"] = 2
    broken["security_and_structural_post_crash"]["force_rls_tables"] = 56
    broken["security_and_structural_post_crash"]["append_only_owner_tamper_blocked"] = False
    broken["security_and_structural_post_crash"]["stale_ungranted_locks"] = 1
    broken["rto_metrics_ms"]["restart_count_after_scenario_c"] = 0
    broken["alembic_revisions_post_crash"]["reconcilex"] = "0004_stale"

    violations = evaluate_crash_recovery_report(broken)
    assert len(violations) == 8


def test_c305_recorded_evidence_report_passes_all_acid_security_and_rto_gates() -> None:
    assert EVIDENCE_PATH.exists(), "C3-05 crash consistency evidence JSON must exist"
    raw = EVIDENCE_PATH.read_text(encoding="utf-8")
    assert not re.search(r"192\.168\.\d+\.\d+", raw), "LAN IP must never appear in evidence JSON"
    assert "PASSWORD" not in raw.upper(), "No password tokens allowed in evidence JSON"

    report = json.loads(raw)
    assert report["target_container"] == "eaop-c3-pg-crash"
    assert len(report["crash_scenarios_executed"]) == 3
    assert report["row_counts_post_crash"]["total"] == 112
    assert evaluate_crash_recovery_report(report) == []
