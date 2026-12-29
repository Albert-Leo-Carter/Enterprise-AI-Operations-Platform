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

        # 2b. Mock `age` and `gpg` for C3-04 static encryption pipeline tests
        _write_lf(
            self.mock_bin / "age",
            """#!/usr/bin/env bash
out=""
in_file=""
while [ $# -gt 0 ]; do
  case "$1" in
    -r) shift 2 ;;
    -o) out="$2"; shift 2 ;;
    *) in_file="$1"; shift 1 ;;
  esac
done
if [ "${MOCK_AGE_RC:-0}" != "0" ]; then
  echo "age: error: simulated encryption failure" >&2
  exit "${MOCK_AGE_RC}"
fi
printf 'AGE-ENCRYPTED:' > "$out"
cat "$in_file" >> "$out"
exit 0
""",
        )

        _write_lf(
            self.mock_bin / "gpg",
            """#!/usr/bin/env bash
out=""
in_file=""
while [ $# -gt 0 ]; do
  case "$1" in
    --batch|--yes|-e) shift 1 ;;
    --trust-model|-r) shift 2 ;;
    -o) out="$2"; shift 2 ;;
    *) in_file="$1"; shift 1 ;;
  esac
done
printf 'GPG-ENCRYPTED:' > "$out"
cat "$in_file" >> "$out"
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
  if [[ "$full_args" == *"ASSERT_SQL"* ]]; then
    echo "${MOCK_DB_ASSERT_ROW:-8|0|5|2}"
    exit 0
  fi
  if [[ "$full_args" == *"alembic_version%"* ]]; then
    echo "alembic_version"
    exit 0
  fi
  if [[ "$full_args" == *"string_agg(version_num"* ]]; then
    echo "0001_init_mock"
    exit 0
  fi
  if [[ "$full_args" == *"ON_ERROR_STOP=0"* ]]; then
    cat >/dev/null || true
    if [ -n "${MOCK_GLOBALS_STDERR:-}" ]; then
      printf '%s\n' "${MOCK_GLOBALS_STDERR}" >&2
    fi
    exit "${MOCK_GLOBALS_RC:-0}"
  fi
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

    # Production-read mode with explicit confirmation + instance=all defaults to static encryption (age)
    res_prod = mock.run_script(
        BACKUP_SCRIPT,
        [
            "--mode", "production",
            "--confirm-production-read",
            "--instance", "all",
            "--database", "all",
            "--output-dir", _to_posix(out_dir),
            "--encrypt-recipient", "age1mockpublickey000000000000000000000000000000000000000000000",
            "--gateway-key-id", "prod-mk-2026-v2",
        ],
    )
    assert res_prod.returncode == 0, res_prod.stderr
    pdir = _extract_backup_dir(res_prod.stdout)
    assert (pdir / "globals_eaop-iam-postgres.sql.age").is_file()
    assert (pdir / "globals_reconcilex-postgres.sql.age").is_file()
    assert (pdir / "eaop-iam-postgres__eaop_iam.dump.age").is_file()
    assert (pdir / "eaop-iam-postgres__eaop_ai.dump.age").is_file()
    assert (pdir / "reconcilex-postgres__reconcilex.dump.age").is_file()
    assert not (pdir / "eaop-iam-postgres__eaop_iam.dump").exists()
    pmanifest = json.loads((pdir / "manifest.json").read_text(encoding="utf-8"))
    assert pmanifest["encryption"]["enabled"] is True
    assert pmanifest["encryption"]["tool"] == "age"
    assert pmanifest["gateway_encryption_key_custody"]["gateway_encryption_key_id"] == "prod-mk-2026-v2"
    assert pmanifest["gateway_encryption_key_custody"]["custody_metadata_recorded"] is True
    assert pmanifest["gateway_encryption_key_custody"]["key_material_stored_in_backup"] is False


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

    # Remove host pg_restore shim & disable host pg_restore lookup (e.g. ubuntu-latest runners) to simulate bare host
    (mock.mock_bin / "pg_restore").unlink()
    r_vo = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--verify-only"],
        extra_env={"EAOP_DISABLE_HOST_PG_RESTORE": "1"},
    )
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


# ---------------------------------------------------------------------------
# 18. QSR-W5 C3-01 (COR-05): Exact <inst>__<db>.dump -> globals_<inst>.sql matching
# ---------------------------------------------------------------------------
def test_18_c301_exact_globals_matching_in_multi_instance_backup(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    bdir = tmp_path / "dual_inst_bak"
    bdir.mkdir()
    files = {
        "globals_eaop-c3-a.sql": b"CREATE ROLE eaop_iam_app LOGIN;\n",
        "globals_eaop-c3-b.sql": b"CREATE ROLE reconcilex_app LOGIN;\n",
        "eaop-c3-a__eaop_iam.dump": b"PGDMP\x01\x0f\x00iam_dump",
        "eaop-c3-b__reconcilex.dump": b"PGDMP\x01\x0f\x00rx_dump",
    }
    sums = ""
    for name, data in files.items():
        (bdir / name).write_bytes(data)
        sums += f"{hashlib.sha256(data).hexdigest()}  {name}\n"
    (bdir / "SHA256SUMS").write_bytes(sums.encode("utf-8"))

    r_ok = mock.run_script(
        RESTORE_SCRIPT,
        [
            "--backup-dir", _to_posix(bdir),
            "--source-db", "reconcilex",
            "--target-container", "eaop-c3-pg-dst",
            "--target-db", "reconcilex_restore_verify",
        ],
    )
    assert r_ok.returncode == 0, r_ok.stderr
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["dump_file"] == "eaop-c3-b__reconcilex.dump"
    assert report["globals_file"] == "globals_eaop-c3-b.sql"

    # Remove globals_eaop-c3-b.sql -> must fail with exit 19 instead of silently picking globals_eaop-c3-a.sql!
    (bdir / "globals_eaop-c3-b.sql").unlink()
    r_miss = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--source-db", "reconcilex", "--verify-only"],
    )
    assert r_miss.returncode == 19
    assert "globals_eaop-c3-b.sql" in r_miss.stderr


# ---------------------------------------------------------------------------
# 19. QSR-W5 C3-01 (COR-05): Globals psql stderr allows 'already exists' only, else exit 26
# ---------------------------------------------------------------------------
def test_19_c301_globals_psql_filters_already_exists_and_fails_on_real_error(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r_ok = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert r_ok.returncode == 0
    bdir = _extract_backup_dir(r_ok.stdout)

    # Benign "already exists" passes
    r_benign = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--target-container", "eaop-c3-pg-dst", "--target-db", "eaop_ai_restore_verify"],
        extra_env={"MOCK_GLOBALS_STDERR": 'ERROR:  role "eaop_ai_app" already exists', "MOCK_GLOBALS_RC": "0"},
    )
    assert r_benign.returncode == 0, r_benign.stderr

    # Real SQL error (permission denied) MUST exit 26
    r_err = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--target-container", "eaop-c3-pg-dst", "--target-db", "eaop_ai_restore_verify"],
        extra_env={"MOCK_GLOBALS_STDERR": "ERROR:  permission denied to create role", "MOCK_GLOBALS_RC": "0"},
    )
    assert r_err.returncode == 26
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "FAILED_GLOBALS_APPLY"


# ---------------------------------------------------------------------------
# 20. QSR-W5 C3-02 (COR-05): Multi-DB restore requires --source-db; --verify-only verifies all dumps
# ---------------------------------------------------------------------------
def test_20_c302_multi_db_requires_source_db_and_verify_only_checks_all(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r_bak = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "all", "--output-dir", _to_posix(out_dir)],
    )
    assert r_bak.returncode == 0
    bdir = _extract_backup_dir(r_bak.stdout)

    # Restore without --source-db MUST fail with exit 2
    r_ambig = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--target-container", "eaop-c3-pg-dst", "--target-db", "eaop_c3_verify"],
    )
    assert r_ambig.returncode == 2
    assert "--source-db is REQUIRED" in r_ambig.stderr

    # --verify-only without --source-db iterates and verifies ALL 3 dumps
    r_all = mock.run_script(RESTORE_SCRIPT, ["--backup-dir", _to_posix(bdir), "--verify-only"])
    assert r_all.returncode == 0, r_all.stderr
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["verified_dumps_count"] == 3


# ---------------------------------------------------------------------------
# 21. QSR-W5 C3-02 (COR-05): Built-in post-restore in-DB SQL assertions
# ---------------------------------------------------------------------------
def test_21_c302_post_restore_in_db_sql_assertions(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()
    r_bak = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-c3-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(out_dir)],
    )
    assert r_bak.returncode == 0
    bdir = _extract_backup_dir(r_bak.stdout)

    # Happy path records table_count, invalid_indexes=0, force_rls_tables, trigger_count, alembic_versions
    r_pass = mock.run_script(
        RESTORE_SCRIPT,
        [
            "--backup-dir", _to_posix(bdir),
            "--target-container", "eaop-c3-pg-dst",
            "--target-db", "eaop_ai_restore_verify",
            "--min-tables", "5",
            "--min-force-rls", "3",
        ],
        extra_env={"MOCK_DB_ASSERT_ROW": "12|0|8|3"},
    )
    assert r_pass.returncode == 0, r_pass.stderr
    report = json.loads((bdir / "restore_verify_report.json").read_text(encoding="utf-8"))
    assert report["db_assertions_passed"] is True
    assert report["db_assertions"]["table_count"] == 12
    assert report["db_assertions"]["invalid_indexes"] == 0
    assert report["db_assertions"]["force_rls_tables"] == 8
    assert report["db_assertions"]["trigger_count"] == 3
    assert "alembic_version=0001_init_mock" in report["db_assertions"]["alembic_versions"]

    # Invalid index > 0 MUST fail with exit 26
    r_bad_idx = mock.run_script(
        RESTORE_SCRIPT,
        ["--backup-dir", _to_posix(bdir), "--target-container", "eaop-c3-pg-dst", "--target-db", "eaop_ai_restore_verify"],
        extra_env={"MOCK_DB_ASSERT_ROW": "12|1|8|3"},
    )
    assert r_bad_idx.returncode == 26
    assert "invalid index" in r_bad_idx.stderr


# ---------------------------------------------------------------------------
# 22. QSR-W5 C3-04 (COR-06): Production encryption fail-closed, gpg support & failed-dir cleanup
# ---------------------------------------------------------------------------
def test_22_c304_encryption_fail_closed_gpg_and_failed_dir_reclaim(tmp_path: Path) -> None:
    mock = MockEnv(tmp_path)
    out_dir = tmp_path / "bak"
    out_dir.mkdir()

    # Production mode without recipient fails closed (exit 16)
    r_no_rec = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "production", "--confirm-production-read", "--instance", "eaop-iam-postgres", "--database", "eaop_iam", "--output-dir", _to_posix(out_dir)],
    )
    assert r_no_rec.returncode == 16

    # Production mode with --encrypt none without --allow-unencrypted fails closed (exit 16)
    r_no_enc = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "production", "--confirm-production-read", "--instance", "eaop-iam-postgres", "--database", "eaop_iam", "--encrypt", "none", "--output-dir", _to_posix(out_dir)],
    )
    assert r_no_enc.returncode == 16

    # GPG encryption works and removes plaintext
    r_gpg = mock.run_script(
        BACKUP_SCRIPT,
        [
            "--mode", "isolated",
            "--instance", "eaop-w5-pg-src",
            "--database", "eaop_ai",
            "--encrypt", "gpg",
            "--encrypt-recipient", "backup@eaop.internal",
            "--output-dir", _to_posix(out_dir),
        ],
    )
    assert r_gpg.returncode == 0, r_gpg.stderr
    gdir = _extract_backup_dir(r_gpg.stdout)
    assert (gdir / "eaop-w5-pg-src__eaop_ai.dump.gpg").is_file()
    assert not (gdir / "eaop-w5-pg-src__eaop_ai.dump").exists()

    # Failed backup auto-reclaims partial run directory
    fail_out = tmp_path / "fail_bak"
    fail_out.mkdir()
    r_fail = mock.run_script(
        BACKUP_SCRIPT,
        ["--mode", "isolated", "--instance", "eaop-w5-pg-src", "--database", "eaop_ai", "--output-dir", _to_posix(fail_out)],
        extra_env={"MOCK_PG_DUMP_RC": "1"},
    )
    assert r_fail.returncode == 14
    assert list(fail_out.iterdir()) == []
