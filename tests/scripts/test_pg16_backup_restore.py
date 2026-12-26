"""EAOP Phase 3.5 C3-02 — Automated Test Suite for pg16_backup.sh and pg16_restore_verify.sh.

Executes the REAL bash scripts against isolated, deterministic mock CLI shims (`docker`, `df`, `stat`, `pg_restore`).
ZERO connections to live PostgreSQL instances, ZERO real backups, ZERO Docker container mutations.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKUP_SCRIPT = REPO_ROOT / "infrastructure" / "scripts" / "pg16_backup.sh"
RESTORE_SCRIPT = REPO_ROOT / "infrastructure" / "scripts" / "pg16_restore_verify.sh"


def _find_bash() -> str:
    for candidate in (
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        shutil.which("bash"),
    ):
        if candidate and Path(candidate).exists():
            return str(candidate)
    raise RuntimeError("No usable POSIX bash executable found for script tests")


BASH_BIN = _find_bash()


def _to_posix(path: Path) -> str:
    s = str(path).replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        return f"/{drive}{s[2:]}"
    return s


def _write_lf(path: Path, text: str) -> None:
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass


class MockEnv:
    """Isolated mock bin directory injecting deterministic shims for docker, df, stat, and pg_restore."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path
        self.mock_bin = tmp_path / "mock_bin"
        self.mock_bin.mkdir(parents=True, exist_ok=True)
        self.calls_log = tmp_path / "mock_docker_calls.log"
        self.calls_log.write_text("", encoding="utf-8")
        self.env_overrides: dict[str, str] = {
            "MOCK_CALLS_LOG": _to_posix(self.calls_log),
            "MOCK_FREE_MB": "9500",
            "MOCK_STAT_DIR_MODE": "700",
            "MOCK_STAT_FILE_MODE": "600",
            "MOCK_PG_READY_RC": "0",
            "MOCK_PG_DUMPALL_RC": "0",
            "MOCK_PG_DUMP_RC": "0",
            "MOCK_PG_RESTORE_LIST_RC": "0",
            "MOCK_PG_RESTORE_APPLY_RC": "0",
            "MOCK_PG_VERSION_NUM": "160016",
        }
        self._install_shims()

    def _install_shims(self) -> None:
        # 1. Mock `df` returning controlled free MB
        _write_lf(
            self.mock_bin / "df",
            """#!/usr/bin/env bash
echo "Filesystem 1048576-blocks Used Available Capacity Mounted on"
echo "/dev/mock 35000 25500 ${MOCK_FREE_MB:-9500} 72% /"
exit 0
""",
        )

        # 2. Mock `stat` returning deterministic POSIX permission modes across Linux and Windows NTFS
        _write_lf(
            self.mock_bin / "stat",
            """#!/usr/bin/env bash
target="${@: -1}"
if [ -d "$target" ]; then
  echo "${MOCK_STAT_DIR_MODE:-700}"
else
  echo "${MOCK_STAT_FILE_MODE:-600}"
fi
exit 0
""",
        )

        # 3. Mock `pg_restore` supporting --list for --verify-only mode
        _write_lf(
            self.mock_bin / "pg_restore",
            """#!/usr/bin/env bash
if [ "${MOCK_PG_RESTORE_LIST_RC:-0}" != "0" ]; then
  echo "pg_restore: error: input file appears to be corrupted" >&2
  exit "${MOCK_PG_RESTORE_LIST_RC}"
fi
cat <<TOC
; Archive created at 2026-12-26 02:00:00 UTC
;     Dumped from database version: ${MOCK_DUMP_PG_VER:-16.16 (Debian 16.16-1.pgdg12+1)}
1; 1259 16385 TABLE public iam_users eaop_iam_owner
2; 1259 16386 TABLE public ai_model_providers eaop_ai_owner
3; 1259 16387 TABLE public alembic_version eaop_ai_owner
TOC
exit 0
""",
        )

        # 4. Mock `docker` logging every call and simulating PG16 pg_isready/pg_dumpall/pg_dump/psql/pg_restore
        _write_lf(
            self.mock_bin / "docker",
            """#!/usr/bin/env bash
printf '%s\n' "$*" >> "${MOCK_CALLS_LOG}"
subcmd="${1:-}"
if [ "$subcmd" = "run" ]; then
  full_args="$*"
  if [[ "$full_args" == *"pg_restore"* ]] && [[ "$full_args" == *"--list"* ]]; then
    cat >/dev/null
    if [ "${MOCK_PG_RESTORE_LIST_RC:-0}" != "0" ]; then
      echo "pg_restore: error: simulated offline list failure" >&2
      exit "${MOCK_PG_RESTORE_LIST_RC}"
    fi
    cat <<TOC
; Archive created at 2026-12-26 02:00:00 UTC
;     Dumped from database version: ${MOCK_DUMP_PG_VER:-16.16 (Debian 16.16-1.pgdg12+1)}
1; 1259 16385 TABLE public iam_users eaop_iam_owner
2; 1259 16386 TABLE public ai_model_providers eaop_ai_owner
TOC
    exit 0
  fi
  exit 0
fi
if [ "$subcmd" != "exec" ]; then
  exit 0
fi

full_args="$*"
if [[ "$full_args" == *"pg_isready"* ]]; then
  if [ "${MOCK_PG_READY_RC:-0}" != "0" ]; then
    echo "pg_isready: no response" >&2
    exit "${MOCK_PG_READY_RC}"
  fi
  echo "/var/run/postgresql:5432 - accepting connections"
  exit 0
fi

if [[ "$full_args" == *"pg_dumpall"* ]]; then
  if [ "${MOCK_PG_DUMPALL_RC:-0}" != "0" ]; then
    echo "pg_dumpall: error: role export failed" >&2
    exit "${MOCK_PG_DUMPALL_RC}"
  fi
  cat <<'SQL'
-- PostgreSQL database cluster dump (mock)
CREATE ROLE eaop_iam_owner NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS LOGIN;
CREATE ROLE eaop_iam_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS LOGIN;
CREATE ROLE eaop_ai_owner NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT LOGIN;
CREATE ROLE eaop_ai_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT LOGIN;
CREATE ROLE reconcilex_owner NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS LOGIN;
CREATE ROLE reconcilex_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS LOGIN;
SQL
  exit 0
fi

if [[ "$full_args" == *"pg_dump "* ]]; then
  if [ "${MOCK_PG_DUMP_RC:-0}" != "0" ]; then
    echo "pg_dump: error: simulated dump failure" >&2
    exit "${MOCK_PG_DUMP_RC}"
  fi
  printf 'PGDMP\\x01\\x0f\\x00synthetic-custom-dump-payload-%s\\n' "${TARGET_DB:-db}"
  exit 0
fi

if [[ "$full_args" == *"SHOW server_version_num"* ]]; then
  echo "${MOCK_PG_VERSION_NUM:-160016}"
  exit 0
fi

if [[ "$full_args" == *"SHOW server_version;"* ]]; then
  echo "${MOCK_PG_SERVER_VERSION:-16.16 (Debian 16.16-1.pgdg12+1)}"
  exit 0
fi

if [[ "$full_args" == *"pg_restore --list"* ]]; then
  cat >/dev/null
  if [ "${MOCK_PG_RESTORE_LIST_RC:-0}" != "0" ]; then
    echo "pg_restore: error: simulated list failure" >&2
    exit "${MOCK_PG_RESTORE_LIST_RC}"
  fi
  cat <<'TOC'
; Archive created at 2026-12-26 02:00:00 UTC
1; 1259 16385 TABLE public agent_runs eaop_ai_owner
2; 1259 16386 TABLE public agent_checkpoints eaop_ai_owner
3; 1259 16387 TABLE public alembic_version_agent eaop_ai_owner
TOC
  exit 0
fi

if [[ "$full_args" == *"pg_restore "* ]]; then
  cat >/dev/null
  if [ "${MOCK_PG_RESTORE_APPLY_RC:-0}" != "0" ]; then
    echo "pg_restore: error: simulated restore failure" >&2
    exit "${MOCK_PG_RESTORE_APPLY_RC}"
  fi
  exit 0
fi

if [[ "$full_args" == *"psql "* ]]; then
  cat >/dev/null || true
  exit 0
fi

exit 0
""",
        )

    def run_script(self, script: Path, args: list[str], extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.update(self.env_overrides)
        if extra_env:
            env.update(extra_env)
        # Prepend mock_bin in POSIX PATH inside bash so our shims shadow real binaries
        mock_posix = _to_posix(self.mock_bin)
        script_posix = _to_posix(script)
        cmd = [BASH_BIN, "-c", f'export PATH="{mock_posix}:$PATH"; exec bash "{script_posix}" "$@"', "--", *args]
        return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=30)

    def docker_calls(self) -> list[str]:
        text = self.calls_log.read_text(encoding="utf-8").strip()
        return text.splitlines() if text else []


def _extract_backup_dir(stdout: str) -> Path:
    for line in stdout.splitlines():
        if line.startswith("BACKUP_DIR="):
            raw = line.split("=", 1)[1].strip()
            if len(raw) >= 3 and raw[0] == "/" and raw[2] == "/":
                return Path(f"{raw[1].upper()}:{raw[2:]}")
            return Path(raw)
    raise AssertionError(f"BACKUP_DIR not found in stdout:\n{stdout}")


# ---------------------------------------------------------------------------
# 1. Normal backup (isolated full + single-DB + prod-read allowlist + historical backup protection)
# ---------------------------------------------------------------------------
def test_01_normal_backup_full_single_and_historical_protection(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "backups"
    out_dir.mkdir()
    # Pre-existing manual historical backup WITHOUT .eaop_managed_backup marker
    legacy_dir = out_dir / "phase25_pre_hybrid_20261222_150200"
    legacy_dir.mkdir()
    (legacy_dir / "eaop_iam.dump").write_bytes(b"PGDMP_LEGACY")

    # Isolated full 3-DB backup
    res = mock.run_script(
        BACKUP_SCRIPT,
        [
            "--mode", "isolated",
            "--instance", "eaop-c3-pg-src",
            "--database", "all",
            "--output-dir", _to_posix(out_dir),
            "--retention-days", "1",
            "--prune-expired",
        ],
    )
    assert res.returncode == 0, res.stderr
    bdir = _extract_backup_dir(res.stdout)
    assert (bdir / ".eaop_managed_backup").is_file()
    assert (bdir / "SHA256SUMS").is_file()
    assert (bdir / "backup.log").is_file()
    assert (bdir / "globals_eaop-c3-pg-src.sql").is_file()
    for db in ("eaop_iam", "eaop_ai", "reconcilex"):
        dump = bdir / f"eaop-c3-pg-src__{db}.dump"
        assert dump.is_file() and dump.read_bytes().startswith(b"PGDMP")

    manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "SUCCESS" and manifest["exit_code"] == 0
    assert manifest["role_passwords_included"] is False
    # Historical manual backup MUST remain untouched!
    assert (legacy_dir / "eaop_iam.dump").is_file()

    # Production-read mode with explicit confirmation + instance=all dumps both instances & all 3 DBs
    res_prod = mock.run_script(
        BACKUP_SCRIPT,
        [
            "--mode", "production",
            "--confirm-production-read",
            "--instance", "all",
            "--database", "all",
            "--output-dir", _to_posix(out_dir),
        ],
    )
    assert res_prod.returncode == 0, res_prod.stderr
    pdir = _extract_backup_dir(res_prod.stdout)
    assert (pdir / "globals_eaop-iam-postgres.sql").is_file()
    assert (pdir / "globals_reconcilex-postgres.sql").is_file()
    assert (pdir / "eaop-iam-postgres__eaop_iam.dump").is_file()
    assert (pdir / "eaop-iam-postgres__eaop_ai.dump").is_file()
    assert (pdir / "reconcilex-postgres__reconcilex.dump").is_file()


# ---------------------------------------------------------------------------
# 2. Missing backup directory / SHA256SUMS / dump file
# ---------------------------------------------------------------------------
def test_02_restore_missing_backup_files_rejected(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    missing = tmp_path / "does_not_exist"
    r1 = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(missing), "--verify-only"])
    assert r1.returncode == 19

    empty_dir = tmp_path / "empty_bak"
    empty_dir.mkdir()
    r2 = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(empty_dir), "--verify-only"])
    assert r2.returncode == 19

    (empty_dir / "SHA256SUMS").write_text("", encoding="utf-8")
    r3 = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(empty_dir), "--verify-only"])
    assert r3.returncode == 19


# ---------------------------------------------------------------------------
# 3. SHA256 mismatch detection
# ---------------------------------------------------------------------------
def test_03_restore_sha256_mismatch_rejected(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    res = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert res.returncode == 0
    bdir = _extract_backup_dir(res.stdout)

    # Corrupt 1 byte in dump file
    dump = bdir / "eaop-c3-pg-src__eaop_ai.dump"
    dump.write_bytes(dump.read_bytes() + b"TAMPERED")

    r = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(bdir), "--verify-only"])
    assert r.returncode == 20
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "FAILED_SHA256" and report["sha256_verified"] is False


# ---------------------------------------------------------------------------
# 4. Insufficient disk space guard
# ---------------------------------------------------------------------------
def test_04_backup_insufficient_disk_space_aborts(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    res = mock.run_script(
        BACKUP_SCRIPT,
        [
            "--mode", "isolated",
            "--instance", "eaop-c3-pg-src",
            "--database", "eaop_ai",
            "--output-dir", _to_posix(out_dir),
            "--min-free-mb", "2048",
        ],
        extra_env={"MOCK_FREE_MB": "512"},
    )
    assert res.returncode == 10
    assert "Insufficient disk space" in res.stderr
    assert mock.docker_calls() == []


# ---------------------------------------------------------------------------
# 5. Database connection / readiness failure
# ---------------------------------------------------------------------------
def test_05_db_connection_failure_in_backup_and_restore(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()

    # Backup fails fast with EXIT 13 when pg_isready fails
    r_bak = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
        extra_env={"MOCK_PG_READY_RC": "2"},
    )
    assert r_bak.returncode == 13

    # Create valid backup first, then fail pg_isready during restore
    r_ok = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert r_ok.returncode == 0
    bdir = _extract_backup_dir(r_ok.stdout)

    r_res = mock.run_script(
        RESTORE_SCRIPT,
        [
            "--backup-dir", _to_posix(bdir),
            "--target-container", "eaop-c3-pg-dst",
            "--target-db", "eaop_ai_restore_verify",
        ],
        extra_env={"MOCK_PG_READY_RC": "2"},
    )
    assert r_res.returncode == 13


# ---------------------------------------------------------------------------
# 6. pg_dump & pg_dumpall failure handling
# ---------------------------------------------------------------------------
def test_06_pg_dump_and_pg_dumpall_failure_return_nonzero(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()

    r_dump = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
        extra_env={"MOCK_PG_DUMP_RC": "1"},
    )
    assert r_dump.returncode == 14

    r_glob = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
        extra_env={"MOCK_PG_DUMPALL_RC": "1"},
    )
    assert r_glob.returncode == 14


# ---------------------------------------------------------------------------
# 7. pg_restore failure, invalid format, PG major mismatch, AND full happy-path isolated restore
# ---------------------------------------------------------------------------
def test_07_pg_restore_failures_version_check_and_isolated_success(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r_ok = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert r_ok.returncode == 0
    bdir = _extract_backup_dir(r_ok.stdout)

    # 7a. verify-only happy path
    r_vo = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(bdir), "--verify-only"])
    assert r_vo.returncode == 0, r_vo.stderr
    assert "RESTORE_VERIFY_ONLY=PASS" in r_vo.stdout

    # 7b. pg_restore --list failure
    r_list_fail = mock.run_script(
        RESTORE_SCRIPT, ["--backup-dir", _to_posix(bdir), "--verify-only"], extra_env={"MOCK_PG_RESTORE_LIST_RC": "1"}
    )
    assert r_list_fail.returncode == 21

    # 7c. PG major version incompatibility (target PG 15 vs expected 16)
    r_ver = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--target-container", "eaop-c3-pg-dst", "--target-db", "eaop_ai_restore_verify"],
        extra_env={"MOCK_PG_VERSION_NUM": "150004"},
    )
    assert r_ver.returncode == 22

    # 7d. pg_restore apply failure
    r_apply_fail = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--target-container", "eaop-c3-pg-dst", "--target-db", "eaop_ai_restore_verify"],
        extra_env={"MOCK_PG_RESTORE_APPLY_RC": "1"},
    )
    assert r_apply_fail.returncode == 26

    # 7e. Full isolated restore happy path
    r_pass = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--target-container", "eaop-c3-pg-dst", "--target-db", "eaop_ai_restore_verify"],
    )
    assert r_pass.returncode == 0, r_pass.stderr
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "RESTORE_VERIFIED"
    assert report["sha256_verified"] is True
    assert report["format_verified"] is True
    assert report["globals_verified"] is True
    assert report["pg_major_version"] == "16"
    assert report["toc_entries"] >= 1
    # C3-04 regression guard: pg_restore in PG16 does NOT support --no-sync
    restore_calls = [c for c in mock.docker_calls() if "pg_restore " in c and "--list" not in c]
    assert restore_calls and all("--no-sync" not in c for c in restore_calls)

    # 7f. Invalid non-PGDMP format (even with valid SHA256) rejected with EXIT 21
    bad_dir = tmp_path / "bad_fmt"
    bad_dir.mkdir()
    g_bytes = b"CREATE ROLE eaop_ai_app NOSUPERUSER NOBYPASSRLS LOGIN;\n"
    d_bytes = b"NOT_A_PG_DUMP_FILE"
    (bad_dir / "globals_eaop-c3-pg-src.sql").write_bytes(g_bytes)
    (bad_dir / "eaop-c3-pg-src__eaop_ai.dump").write_bytes(d_bytes)
    sums = (
        f"{hashlib.sha256(g_bytes).hexdigest()}  globals_eaop-c3-pg-src.sql\n"
        f"{hashlib.sha256(d_bytes).hexdigest()}  eaop-c3-pg-src__eaop_ai.dump\n"
    )
    (bad_dir / "SHA256SUMS").write_bytes(sums.encode("utf-8"))
    r_fmt = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(bad_dir), "--verify-only"])
    assert r_fmt.returncode == 21


# ---------------------------------------------------------------------------
# 8. Invalid database names rejected
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "mode,extra,instance,db",
    [
        ("isolated", [], "eaop-c3-pg-src", "postgres"),
        ("isolated", [], "eaop-c3-pg-src", "template1"),
        ("isolated", [], "eaop-c3-pg-src", "evil;drop"),
        ("production", ["--confirm-production-read"], "eaop-iam-postgres", "reconcilex"),
        ("production", ["--confirm-production-read"], "reconcilex-postgres", "eaop_iam"),
    ],
)
def test_08_invalid_database_names_rejected(
    tmp_path: Path, mode: str, extra: list[str], instance: str, db: str
) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", mode, *extra, "--instance", instance, "--database", db, "--output-dir", _to_posix(out_dir)],
    )
    assert r.returncode == 12
    assert mock.docker_calls() == []


# ---------------------------------------------------------------------------
# 9. Unauthorized instances rejected (and prod mode without --confirm-production-read)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "args",
    [
        ["--mode", "isolated", "--instance", "eaop-iam-postgres", "--database", "eaop_iam"],
        ["--mode", "isolated", "--instance", "reconcilex-postgres", "--database", "reconcilex"],
        ["--mode", "isolated", "--instance", "random-db-container", "--database", "eaop_ai"],
        ["--mode", "production", "--instance", "eaop-iam-postgres", "--database", "eaop_iam"],  # missing confirm!
        ["--mode", "production", "--confirm-production-read", "--instance", "mysql-other", "--database", "all"],
    ],
)
def test_09_unauthorized_instances_blocked(tmp_path: Path, args: list[str]) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r = mock.run_script(BACKUP_SCRIPT, [*args, "--output-dir", _to_posix(out_dir)])
    assert r.returncode == 11
    assert mock.docker_calls() == []


# ---------------------------------------------------------------------------
# 10. Dry-run performs validation with ZERO side effects
# ---------------------------------------------------------------------------
def test_10_backup_dry_run_no_side_effects(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "all", "--output-dir", _to_posix(out_dir), "--dry-run"],
    )
    assert r.returncode == 0, r.stderr
    assert "DRY_RUN=PASS" in r.stdout
    assert list(out_dir.iterdir()) == []
    assert mock.docker_calls() == []


# ---------------------------------------------------------------------------
# 11. Repeated execution creates distinct backup directories without overwriting
# ---------------------------------------------------------------------------
def test_11_repeated_backup_execution_preserves_both_runs(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    args = ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)]
    r1 = mock.run_script(BACKUP_SCRIPT, args)
    r2 = mock.run_script(BACKUP_SCRIPT, args)
    assert r1.returncode == 0 and r2.returncode == 0
    d1, d2 = _extract_backup_dir(r1.stdout), _extract_backup_dir(r2.stdout)
    assert d1 != d2
    assert (d1 / "SHA256SUMS").is_file() and (d2 / "SHA256SUMS").is_file()


# ---------------------------------------------------------------------------
# 12. Insecure backup directory / file permissions rejected
# ---------------------------------------------------------------------------
def test_12_insecure_permissions_rejected(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()

    # Backup root dir with 777 rejected (EXIT 24)
    r_dir = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
        extra_env={"MOCK_STAT_DIR_MODE": "777"},
    )
    assert r_dir.returncode == 24

    # Create valid backup, then simulate world-readable 644 dump on restore verify (EXIT 24)
    r_ok = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert r_ok.returncode == 0
    bdir = _extract_backup_dir(r_ok.stdout)

    r_perm = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--verify-only"],
        extra_env={"MOCK_STAT_FILE_MODE": "644"},
    )
    assert r_perm.returncode == 24


# ---------------------------------------------------------------------------
# 13. Path traversal & protected system paths rejected
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_path", ["/tmp/foo/../bar", "/etc/eaop_bak", "/var/lib/docker/bak", "/root/bak", "/"])
def test_13_path_traversal_and_system_dirs_blocked(tmp_path: Path, bad_path: str) -> None:
    mock = MockEnv(tmp_path)
    r1 = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", bad_path],
    )
    assert r1.returncode == 25
    r2 = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", bad_path, "--verify-only"])
    assert r2.returncode == 25
    assert mock.docker_calls() == []


# ---------------------------------------------------------------------------
# 14. HARD PRODUCTION TARGET INTERCEPTION (Zero chance of mutating production DBs!)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "target_container,target_db",
    [
        ("eaop-iam-postgres", "eaop_iam"),
        ("eaop-iam-postgres", "eaop_ai"),
        ("eaop-iam-postgres", "eaop_c3_temp"),
        ("reconcilex-postgres", "reconcilex"),
        ("reconcilex-postgres", "reconcilex_restore_verify"),
        ("eaop-c3-pg-dst", "eaop_iam"),
        ("eaop-c3-pg-dst", "eaop_ai"),
        ("eaop-c3-pg-dst", "reconcilex"),
        ("eaop-c3-pg-dst", "postgres"),
        ("arbitrary-prod-pg", "eaop_c3_verify"),
    ],
)
def test_14_restore_hard_blocks_all_production_targets(
    tmp_path: Path, target_container: str, target_db: str
) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r = mock.run_script(
        RESTORE_SCRIPT,
        [
            "--backup-dir", _to_posix(out_dir),
            "--target-container", target_container,
            "--target-db", target_db,
        ],
    )
    assert r.returncode == 23
    assert "STRICTLY REFUSED" in r.stderr or "must be an isolated" in r.stderr or "must use isolated naming" in r.stderr
    # Crucial proof: ZERO docker invocations happened!
    assert mock.docker_calls() == []


# ---------------------------------------------------------------------------
# 15. C3-03-07 Regression: manifest.json records PG version & total artifact bytes
# ---------------------------------------------------------------------------
def test_15_backup_manifest_records_pg_version_and_artifact_bytes(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_iam", "--output-dir", _to_posix(out_dir)],
    )
    assert r.returncode == 0, r.stderr
    bdir = _extract_backup_dir(r.stdout)
    manifest = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
    assert "eaop-c3-pg-src=16.16" in manifest["pg_versions"]
    assert isinstance(manifest["total_artifact_bytes"], int) and manifest["total_artifact_bytes"] > 0


# ---------------------------------------------------------------------------
# 16. C3-03-07 Regression: offline Docker image fallback when host lacks pg_restore CLI
# ---------------------------------------------------------------------------
def test_16_verify_only_offline_docker_fallback_without_host_pg_restore(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r_ok = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert r_ok.returncode == 0
    bdir = _extract_backup_dir(r_ok.stdout)

    # Remove host pg_restore shim to simulate CentOS host without bare PostgreSQL client packages
    (mock.mock_bin / "pg_restore").unlink()
    r_vo = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(bdir), "--verify-only"])
    assert r_vo.returncode == 0, r_vo.stderr
    assert "RESTORE_VERIFY_ONLY=PASS" in r_vo.stdout
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["pg_major_version"] == "16"
    # Verify offline docker run used -i, --network none, and --tmpfs (stdin attached, zero DB contact, zero orphan volumes)
    run_calls = [c for c in mock.docker_calls() if c.startswith("run ")]
    assert any(" -i " in f" {c} " and "--network none" in c and "--tmpfs /var/lib/postgresql/data" in c for c in run_calls)


# ---------------------------------------------------------------------------
# 17. C3-03-07 Regression: --verify-only enforces dump PG major version compatibility
# ---------------------------------------------------------------------------
def test_17_verify_only_rejects_dump_pg_major_version_mismatch(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r_ok = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert r_ok.returncode == 0
    bdir = _extract_backup_dir(r_ok.stdout)

    r_bad = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--verify-only", "--expected-pg-major", "16"],
        extra_env={"MOCK_DUMP_PG_VER": "15.8 (Debian 15.8-1)"},
    )
    assert r_bad.returncode == 22
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "FAILED_VERSION" and report["pg_major_version"] == "15"
