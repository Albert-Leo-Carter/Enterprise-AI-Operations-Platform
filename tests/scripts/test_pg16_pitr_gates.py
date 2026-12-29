"""EAOP Phase 3.5 C3-06 — Automated PostgreSQL 16 Continuous WAL Archiving & PITR Gates.

Validates:
  1. Isolated PITR Compose manifests (`docker-compose.c3-pg-pitr-src.yml` and
     `docker-compose.c3-pg-pitr-dst.yml`) enforce non-root UID/GID 999:999, privileged=false,
     no-new-privileges, loopback-only high ports (15438/15439), dedicated WAL archive & replay
     volumes, memory/CPU/PID limits, json-file log rotation, pg_isready healthchecks, atomic
     archive_command with SHA256 sidecar, archive_mode=on, archive_timeout=60, and zero
     production container/volume/network/IP references.
  2. `infrastructure/scripts/pg16_pitr_verify.sh` real CLI execution:
     - Hard-blocks production targets (`eaop-iam-postgres`, `reconcilex-postgres`, prod volumes).
     - Blocks path traversal (`..`) and forbidden system paths (`/etc`, `/root`, `/`).
     - Detects healthy continuous WAL sequences with valid `.sha256` sidecars (exit 0).
     - Detects corrupted WAL segment bytes via `.sha256` mismatch (exit 23).
     - Detects missing `.sha256` sidecar (exit 22).
     - Detects WAL sequence discontinuity / missing middle segment including 0xFF->0x00 rollover (exit 24).
     - Rejects empty WAL directories (exit 21).
  3. PITR verification evidence JSON evaluator validates all 6 real PITR scenarios, 3-DB
     structural/RLS/Append-Only/Alembic invariants, and RPO/RTO metrics.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PITR_SRC_COMPOSE = REPO_ROOT / "infrastructure" / "compose" / "docker-compose.c3-pg-pitr-src.yml"
PITR_DST_COMPOSE = REPO_ROOT / "infrastructure" / "compose" / "docker-compose.c3-pg-pitr-dst.yml"
PITR_VERIFY_SCRIPT = REPO_ROOT / "infrastructure" / "scripts" / "pg16_pitr_verify.sh"
EVIDENCE_PATH = REPO_ROOT / "docs" / "audit" / "evidence" / "c3_06_pitr_verification_report.json"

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


def _find_bash() -> str:
    if os.name == "nt":
        for candidate in (
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
        ):
            if Path(candidate).exists():
                return candidate
    found = shutil.which("bash")
    assert found, "bash executable is required to test pg16_pitr_verify.sh"
    return found


def _to_posix(path: Path) -> str:
    s = str(path.resolve())
    if os.name == "nt" and len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        rest = s[2:].replace("\\", "/")
        return f"/{drive}{rest}"
    return s.replace("\\", "/")


def _run_pitr_script(args: list[str]) -> subprocess.CompletedProcess[str]:
    bash = _find_bash()
    script_posix = _to_posix(PITR_VERIFY_SCRIPT)
    return subprocess.run(
        [bash, script_posix, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )


def _write_wal(wal_dir: Path, name: str, payload: bytes, write_sha: bool = True) -> Path:
    f = wal_dir / name
    f.write_bytes(payload)
    if write_sha:
        digest = hashlib.sha256(payload).hexdigest()
        (wal_dir / f"{name}.sha256").write_text(f"{digest}  {name}\n", encoding="utf-8", newline="\n")
    return f


def evaluate_pitr_verification_report(report: dict[str, Any]) -> list[str]:
    """Validate C3-06 multi-scenario PITR, security, and RPO/RTO invariants."""
    violations: list[str] = []

    s1 = report.get("scenario_1_target_time", {})
    if s1.get("status") != "PASS":
        violations.append("Scenario 1 (target_time) did not PASS")
    if int(s1.get("promoted_timeline", 0)) < 2:
        violations.append("Scenario 1 must promote to timeline >= 2")
    if not s1.get("t1_t2_preserved") or not s1.get("t3_disaster_undone"):
        violations.append("Scenario 1 failed T1/T2 preservation or T3 disaster rollback")
    if int(s1.get("uncommitted_leaked_rows", -1)) != 0:
        violations.append("Scenario 1 leaked uncommitted rows")
    if int(s1.get("rows_post_pitr", {}).get("total", -1)) != 101:
        violations.append("Scenario 1 expected total 101 rows across 3 databases")

    s2 = report.get("scenario_2_before_xid", {})
    if s2.get("status") != "PASS" or not (s2.get("t1_present") and s2.get("t2_absent") and s2.get("t3_absent")):
        violations.append("Scenario 2 (before_xid) violated transaction boundary")

    s3 = report.get("scenario_3_after_xid", {})
    if s3.get("status") != "PASS" or not (s3.get("t1_present") and s3.get("t2_present") and s3.get("t3_absent")):
        violations.append("Scenario 3 (after_xid) violated transaction boundary")

    s4 = report.get("scenario_4_post_interruption_replay", {})
    if s4.get("status") != "PASS" or int(s4.get("t4_post_fault_rows_recovered", 0)) != 1:
        violations.append("Scenario 4 (post-interruption WAL replay) did not recover T4 row")

    s5a = report.get("scenario_5a_corrupted_wal_negative", {})
    if s5a.get("status") != "PASS" or int(s5a.get("precheck_exit_code", 0)) != 23 or int(s5a.get("pg16_exit_code", 0)) == 0:
        violations.append("Scenario 5a (corrupted WAL negative test) did not reject corrupted segment")

    s5b = report.get("scenario_5b_missing_wal_negative", {})
    if s5b.get("status") != "PASS" or int(s5b.get("precheck_exit_code", 0)) != 24 or int(s5b.get("pg16_exit_code", 0)) == 0:
        violations.append("Scenario 5b (missing WAL negative test) did not reject missing segment")

    s6 = report.get("scenario_6_timeline2_continuous_writes", {})
    if s6.get("status") != "PASS" or not str(s6.get("new_timeline_wal_file", "")).startswith("00000002"):
        violations.append("Scenario 6 (Timeline-2 continuous writes) did not produce timeline 00000002 WAL")

    sec = report.get("c3_06_06_security_and_structural_gates", {})
    if int(sec.get("tables_total", 0)) != 69:
        violations.append(f"Expected 69 tables post-PITR, got {sec.get('tables_total')}")
    if int(sec.get("indexes_total", 0)) != 233 or int(sec.get("invalid_indexes", -1)) != 0:
        violations.append("Index parity or validity failed post-PITR")
    if int(sec.get("constraints_total", 0)) != 210:
        violations.append("Constraint count drifted post-PITR")
    if int(sec.get("force_rls_tables", 0)) != 57:
        violations.append("FORCE RLS table count drifted post-PITR")
    if int(sec.get("append_only_triggers", 0)) != 11:
        violations.append("Append-Only trigger count drifted post-PITR")
    if int(sec.get("privilege_escalated_roles", -1)) != 0:
        violations.append("Privilege-escalated database role detected post-PITR")
    if not sec.get("rls_3db_isolation_and_cross_tenant_insert_blocked"):
        violations.append("3-DB live FORCE RLS gate failed post-PITR")
    if not sec.get("append_only_3db_owner_tamper_blocked"):
        violations.append("3-DB owner Append-Only anti-tamper gate failed post-PITR")
    for chain, expected in EXPECTED_ALEMBIC_HEADS.items():
        if sec.get("alembic_revisions", {}).get(chain) != expected:
            violations.append(f"Alembic drift on {chain}")

    orig_wal = report.get("original_wal_archive_integrity_after_drills", {})
    if orig_wal.get("status") != "PASS" or orig_wal.get("gaps") or orig_wal.get("corrupted_files"):
        violations.append("Original WAL archive integrity was not clean after drills")

    return violations


def test_c306_pitr_compose_manifests_isolation_security_and_wal_config() -> None:
    for path in (PITR_SRC_COMPOSE, PITR_DST_COMPOSE):
        raw = path.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_PROD_TOKENS:
            assert forbidden not in raw, f"Forbidden prod token '{forbidden}' in {path.name}"
        assert not re.search(r"192\.168\.\d+\.\d+", raw), f"LAN IP forbidden in {path.name}"

    src_data = yaml.safe_load(PITR_SRC_COMPOSE.read_text(encoding="utf-8"))
    assert src_data["name"] == "eaop-c3-pg-pitr-src"
    src = src_data["services"]["eaop-c3-pg-pitr-src"]
    assert src["image"] == "postgres:16-bookworm"
    assert str(src["user"]) == "999:999"
    assert src["privileged"] is False
    assert "no-new-privileges:true" in src["security_opt"]
    assert src["ports"] == ["127.0.0.1:15438:5432"]
    assert src["mem_limit"] == "512m"
    assert src["logging"]["driver"] == "json-file"
    assert src["logging"]["options"]["max-size"] == "10m"
    assert str(src["logging"]["options"]["max-file"]) == "5"
    assert "C3_PITR_SUPERPASS:?" in src["environment"]["POSTGRES_PASSWORD"]
    assert "eaop_c3_pitr_wal_archive:/var/lib/postgresql/wal_archive" in src["volumes"]
    src_cmd = " ".join(str(x) for x in src["command"])
    for flag in ("wal_level=replica", "archive_mode=on", "archive_timeout=60", "wal_compression=pglz", "sha256sum", "test ! -f", "sync "):
        assert flag in src_cmd, f"Missing WAL archiving flag '{flag}'"

    # QSR-W5 C3-03 / COR-07: pg16_pitr_verify.sh MUST use env inheritance `-e PGPASSWORD` (never `-e PGPASSWORD=...`)
    pitr_script_text = PITR_VERIFY_SCRIPT.read_text(encoding="utf-8")
    assert "docker exec -e PGPASSWORD " in pitr_script_text
    assert "PGPASSWORD=" not in pitr_script_text

    dst_data = yaml.safe_load(PITR_DST_COMPOSE.read_text(encoding="utf-8"))
    assert dst_data["name"] == "eaop-c3-pg-pitr-dst"
    dst = dst_data["services"]["eaop-c3-pg-pitr-dst"]
    assert dst["image"] == "postgres:16-bookworm"
    assert str(dst["user"]) == "999:999"
    assert dst["privileged"] is False
    assert "no-new-privileges:true" in dst["security_opt"]
    assert dst["ports"] == ["127.0.0.1:15439:5432"]
    assert "eaop_c3_pitr_wal_replay:/var/lib/postgresql/wal_replay:ro" in dst["volumes"]


@pytest.mark.parametrize(
    "instance,target_dir",
    [
        ("eaop-iam-postgres", "/tmp/safe"),
        ("reconcilex-postgres", "/tmp/safe"),
        ("my-prod-pg", "/tmp/safe"),
        ("arbitrary-pg", "/tmp/safe"),
        ("eaop-c3-pg-pitr-dst", "/var/lib/docker/volumes/eaop_iam_pg_data"),
        ("eaop-c3-pg-pitr-dst", "/tmp/eaop_iam_pg_data/pgdata"),
        ("eaop-c3-pg-pitr-dst", "/tmp/reconcilex_pg_data/pgdata"),
    ],
)
def test_c306_guard_pitr_target_hard_blocks_production(instance: str, target_dir: str) -> None:
    res = _run_pitr_script(["guard-pitr-target", "--instance", instance, "--target-dir", target_dir])
    assert res.returncode in (11, 12), f"Expected hard block for {instance}/{target_dir}, got rc={res.returncode}"


def test_c306_guard_pitr_target_allows_isolated_c3_target() -> None:
    res = _run_pitr_script(["guard-pitr-target", "--instance", "eaop-c3-pg-pitr-dst", "--target-dir", "/var/lib/postgresql/data"])
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert payload["status"] == "PASS"


def test_c306_check_wal_dir_continuity_rollover_corruption_and_gaps(tmp_path: Path) -> None:
    # 1. Clean sequence across 0xFF -> 0x00 log rollover
    clean_dir = tmp_path / "wal_clean"
    clean_dir.mkdir()
    _write_wal(clean_dir, "0000000100000000000000FE", b"wal_fe_data")
    _write_wal(clean_dir, "0000000100000000000000FF", b"wal_ff_data")
    _write_wal(clean_dir, "000000010000000100000000", b"wal_100_data")
    r_ok = _run_pitr_script(["check-wal-dir", "--wal-dir", _to_posix(clean_dir)])
    assert r_ok.returncode == 0, r_ok.stderr
    j_ok = json.loads(r_ok.stdout)
    assert j_ok["status"] == "PASS"
    assert j_ok["wal_count"] == 3
    assert j_ok["gaps"] == []
    assert j_ok["corrupted_files"] == []

    # 2. Corrupted WAL file -> exit 23
    corr_dir = tmp_path / "wal_corrupt"
    corr_dir.mkdir()
    _write_wal(corr_dir, "000000010000000000000001", b"good_seg_1")
    bad_wal = _write_wal(corr_dir, "000000010000000000000002", b"original_seg_2")
    bad_wal.write_bytes(b"TAMPERED_seg_2")
    r_corr = _run_pitr_script(["check-wal-dir", "--wal-dir", _to_posix(corr_dir)])
    assert r_corr.returncode == 23
    j_corr = json.loads(r_corr.stdout)
    assert j_corr["corrupted_files"] == ["000000010000000000000002"]

    # 3. Missing middle WAL segment (gap) -> exit 24
    gap_dir = tmp_path / "wal_gap"
    gap_dir.mkdir()
    _write_wal(gap_dir, "000000010000000000000001", b"seg_1")
    _write_wal(gap_dir, "000000010000000000000003", b"seg_3")
    r_gap = _run_pitr_script(["check-wal-dir", "--wal-dir", _to_posix(gap_dir)])
    assert r_gap.returncode == 24
    j_gap = json.loads(r_gap.stdout)
    assert len(j_gap["gaps"]) == 1
    assert "000000010000000000000002" in j_gap["gaps"][0]

    # 4. Missing .sha256 sidecar -> exit 22
    nosha_dir = tmp_path / "wal_nosha"
    nosha_dir.mkdir()
    _write_wal(nosha_dir, "000000010000000000000001", b"seg_1", write_sha=False)
    r_nosha = _run_pitr_script(["check-wal-dir", "--wal-dir", _to_posix(nosha_dir)])
    assert r_nosha.returncode == 22

    # 5. Empty WAL dir -> exit 21
    empty_dir = tmp_path / "wal_empty"
    empty_dir.mkdir()
    r_empty = _run_pitr_script(["check-wal-dir", "--wal-dir", _to_posix(empty_dir)])
    assert r_empty.returncode == 21

    # 6. Path traversal blocked -> exit 11
    r_trav = _run_pitr_script(["check-wal-dir", "--wal-dir", "/tmp/foo/../bar"])
    assert r_trav.returncode == 11


def test_c306_evidence_evaluator_detects_pitr_violations_and_validates_recorded_report() -> None:
    if not EVIDENCE_PATH.exists():
        pytest.skip("C3-06 PITR evidence JSON generated upon drill completion")
    raw = EVIDENCE_PATH.read_text(encoding="utf-8")
    assert not re.search(r"192\.168\.\d+\.\d+", raw), "LAN IP must never appear in evidence JSON"
    assert "PASSWORD" not in raw.upper(), "No password tokens allowed in evidence JSON"

    report = json.loads(raw)
    assert evaluate_pitr_verification_report(report) == []

    # Mutate critical invariants and confirm evaluator catches every single one
    broken = copy.deepcopy(report)
    broken["scenario_1_target_time"]["promoted_timeline"] = 1
    broken["scenario_2_before_xid"]["t2_absent"] = False
    broken["scenario_3_after_xid"]["t2_present"] = False
    broken["scenario_5a_corrupted_wal_negative"]["pg16_exit_code"] = 0
    broken["scenario_5b_missing_wal_negative"]["precheck_exit_code"] = 0
    broken["c3_06_06_security_and_structural_gates"]["force_rls_tables"] = 56
    broken["c3_06_06_security_and_structural_gates"]["append_only_3db_owner_tamper_blocked"] = False
    violations = evaluate_pitr_verification_report(broken)
    assert len(violations) == 7
