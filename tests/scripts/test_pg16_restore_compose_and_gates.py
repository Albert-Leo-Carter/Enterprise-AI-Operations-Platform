"""EAOP Phase 3.5 C3-04 — Automated Security, Isolation & Baseline-Diff Verification Tests.

Validates:
  1. Isolated PG16 restore Compose manifests (`docker-compose.c3-pg-restore.yml` and
     `docker-compose.c3-pg-phys-restore.yml`) enforce non-root UID 999:999, no-new-privileges,
     privileged=false, loopback-only high ports (15435/15436), independent networks/volumes,
     memory/CPU limits, json-file log rotation, healthchecks, and zero production mounts/credentials.
  2. Baseline diff comparison logic accurately detects 100% structural/row/RLS/trigger/Alembic parity
     and immediately catches any missing table, row mismatch, dropped FORCE RLS policy, missing
     Append-Only trigger, or drifted Alembic revision.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
LOGICAL_COMPOSE = REPO_ROOT / "infrastructure" / "compose" / "docker-compose.c3-pg-restore.yml"
PHYSICAL_COMPOSE = REPO_ROOT / "infrastructure" / "compose" / "docker-compose.c3-pg-phys-restore.yml"
BASELINE_DIFF_PATH = REPO_ROOT / "docs" / "audit" / "evidence" / "c3_04_baseline_diff.json"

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


def compare_pg_baselines(source: dict[str, Any], restored: dict[str, Any]) -> dict[str, Any]:
    """Compare source C3-03 baseline against a C3-04 restored baseline across all 3 databases."""
    discrepancies: list[str] = []
    db_reports: dict[str, dict[str, Any]] = {}
    src_dbs = source.get("databases", {})
    dst_dbs = restored.get("databases", {})

    total_src_rows = 0
    total_dst_rows = 0

    for db_name in ("eaop_iam", "eaop_ai", "reconcilex"):
        s = src_dbs.get(db_name)
        d = dst_dbs.get(db_name)
        if not s or not d:
            discrepancies.append(f"Missing database baseline for '{db_name}'")
            continue

        total_src_rows += int(s["total_rows"])
        total_dst_rows += int(d["total_rows"])

        checks = {
            "schemas": s["schemas"] == d["schemas"],
            "table_count": s["table_count"] == d["table_count"],
            "total_rows": s["total_rows"] == d["total_rows"],
            "table_row_counts": s["table_row_counts"] == d["table_row_counts"],
            "index_count": s["index_count"] == d["index_count"],
            "constraint_count": s["constraint_count"] == d["constraint_count"],
            "rls_enabled_tables": s["rls_enabled_tables"] == d["rls_enabled_tables"],
            "force_rls_tables": s["force_rls_tables"] == d["force_rls_tables"],
            "rls_policy_count": s["rls_policy_count"] == d["rls_policy_count"],
            "rls_policies": s["rls_policies"] == d["rls_policies"],
            "append_only_trigger_count": s["append_only_trigger_count"] == d["append_only_trigger_count"],
            "alembic_revisions": s["alembic_revisions"] == d["alembic_revisions"],
        }
        for key, ok in checks.items():
            if not ok:
                discrepancies.append(f"{db_name}.{key}: source={s[key]!r} != restored={d[key]!r}")

        db_reports[db_name] = {
            "all_matched": all(checks.values()),
            "checks": checks,
            "source_rows": s["total_rows"],
            "restored_rows": d["total_rows"],
        }

    completeness_pct = round((total_dst_rows / total_src_rows) * 100.0, 2) if total_src_rows else 0.0
    return {
        "matched": len(discrepancies) == 0,
        "discrepancies": discrepancies,
        "total_source_rows": total_src_rows,
        "total_restored_rows": total_dst_rows,
        "data_completeness_pct": completeness_pct,
        "databases": db_reports,
    }


@pytest.mark.parametrize(
    "compose_path,expected_container,expected_port,expected_net,expected_vol",
    [
        (LOGICAL_COMPOSE, "eaop-c3-pg-restore", "127.0.0.1:15435:5432", "eaop_c3_restore_net", "eaop_c3_restore_data"),
        (PHYSICAL_COMPOSE, "eaop-c3-pg-phys-restore", "127.0.0.1:15436:5432", "eaop_c3_phys_restore_net", "eaop_c3_phys_restore_data"),
    ],
)
def test_c304_compose_isolation_and_security_hardening(
    compose_path: Path,
    expected_container: str,
    expected_port: str,
    expected_net: str,
    expected_vol: str,
) -> None:
    raw = compose_path.read_text(encoding="utf-8")
    for forbidden in FORBIDDEN_PROD_TOKENS:
        assert forbidden not in raw, f"Forbidden production reference '{forbidden}' found in {compose_path.name}"
    assert not re.search(r"192\.168\.\d+\.\d+", raw), "LAN IP must never appear in Compose file"

    data = yaml.safe_load(raw)
    assert data["name"] == expected_container
    svc = data["services"][expected_container]
    assert svc["image"] == "postgres:16-bookworm"
    assert svc["container_name"] == expected_container
    assert str(svc["user"]) == "999:999"
    assert svc["privileged"] is False
    assert "no-new-privileges:true" in svc["security_opt"]
    assert svc["ports"] == [expected_port]
    assert svc["networks"] == [expected_net]
    assert svc["volumes"] == [f"{expected_vol}:/var/lib/postgresql/data"]
    assert svc["mem_limit"] == "512m"
    assert float(svc["cpus"]) <= 2.0
    assert svc["logging"]["driver"] == "json-file"
    assert svc["logging"]["options"]["max-size"] == "10m"
    assert str(svc["logging"]["options"]["max-file"]) == "5"
    assert "pg_isready" in " ".join(svc["healthcheck"]["test"])
    assert expected_net in data["networks"]
    assert expected_vol in data["volumes"]


def test_c304_baseline_comparator_detects_parity_and_drift() -> None:
    sample_db = {
        "schemas": ["public"],
        "table_count": 18,
        "total_rows": 42,
        "table_row_counts": {"iam_users": 4, "iam_tenants": 4},
        "index_count": 69,
        "constraint_count": 56,
        "rls_enabled_tables": 11,
        "force_rls_tables": 11,
        "rls_policy_count": 11,
        "rls_policies": [{"table": "iam_audit_logs", "policy": "iam_tenant_isolation_policy"}],
        "append_only_trigger_count": 2,
        "alembic_revisions": {"alembic_version": "0001_init_eaop_iam"},
    }
    src = {"databases": {"eaop_iam": sample_db, "eaop_ai": sample_db, "reconcilex": sample_db}}
    identical = json.loads(json.dumps(src))
    ok_res = compare_pg_baselines(src, identical)
    assert ok_res["matched"] is True
    assert ok_res["data_completeness_pct"] == 100.0
    assert ok_res["discrepancies"] == []

    # Mutate row count, RLS count, trigger count, and Alembic revision — comparator MUST fail!
    drifted = json.loads(json.dumps(src))
    drifted["databases"]["eaop_ai"]["total_rows"] = 41
    drifted["databases"]["eaop_ai"]["force_rls_tables"] = 10
    drifted["databases"]["reconcilex"]["append_only_trigger_count"] = 4
    drifted["databases"]["eaop_iam"]["alembic_revisions"]["alembic_version"] = "0000_stale"
    bad_res = compare_pg_baselines(src, drifted)
    assert bad_res["matched"] is False
    assert len(bad_res["discrepancies"]) == 4
    assert bad_res["data_completeness_pct"] < 100.0


def test_c304_recorded_evidence_baseline_diff_is_100pct_clean() -> None:
    if not BASELINE_DIFF_PATH.exists():
        pytest.skip("Evidence JSON generated during C3-04-08 archival")
    evidence = json.loads(BASELINE_DIFF_PATH.read_text(encoding="utf-8"))
    for mode_key in ("logical_restore_vs_c303", "physical_restore_vs_c303"):
        block = evidence[mode_key]
        assert block["matched"] is True, f"{mode_key} had discrepancies: {block['discrepancies']}"
        assert block["total_source_rows"] == 94
        assert block["total_restored_rows"] == 94
        assert block["data_completeness_pct"] == 100.0
        assert block["discrepancies"] == []
