"""EAOP Phase 3.5 C3-08 — Final Module Acceptance, MultiFernet Key Escrow & Cross-Evidence Gates.

Validates:
  1. All 7 C3 isolated Docker Compose manifests enforce strict isolation, unique loopback-only
     ports, zero production references, zero LAN IPs, no-new-privileges, privileged=false,
     resource limits, json-file (10m x 5) log rotation, and healthchecks.
  2. Cross-evidence structural & security parity across C3-04, C3-05, C3-06, and C3-07 JSON
     reports (69 tables, 233 indexes, 0 invalid indexes, 210 constraints, 57 FORCE RLS tables,
     11 Append-Only triggers, 4 Alembic heads, 0 escalated roles, 0 leaked rows, commercial LLM
     explicitly NOT_TESTED).
  3. Real `ai/model-gateway` MultiFernet `KeyVault` historical-key backup/restore, multi-key
     rotation (`[k2, k1]`), `rotate_ciphertext()` re-encryption, and missing-key `GatewayError`
     failure mode (C3-08-04 calibration #7).
  4. All 5 mandatory C3-08 delivery documents and 3 core C3 Bash scripts exist, contain zero
     LAN IPs / private keys / hardcoded secrets, and explicitly preserve mandatory technical
     calibrations.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from cryptography.fernet import Fernet

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_DIR = REPO_ROOT / "infrastructure" / "compose"
SCRIPTS_DIR = REPO_ROOT / "infrastructure" / "scripts"
EVIDENCE_DIR = REPO_ROOT / "docs" / "audit" / "evidence"

ALL_C3_COMPOSE_FILES = (
    "docker-compose.c3-pg-test.yml",
    "docker-compose.c3-pg-restore.yml",
    "docker-compose.c3-pg-phys-restore.yml",
    "docker-compose.c3-pg-crash.yml",
    "docker-compose.c3-pg-pitr-src.yml",
    "docker-compose.c3-pg-pitr-dst.yml",
    "docker-compose.c3-m3-m4-regression.yml",
)

NON_ROOT_EXPLICIT_PG_COMPOSE = (
    "docker-compose.c3-pg-restore.yml",
    "docker-compose.c3-pg-phys-restore.yml",
    "docker-compose.c3-pg-crash.yml",
    "docker-compose.c3-pg-pitr-src.yml",
    "docker-compose.c3-pg-pitr-dst.yml",
)

REQUIRED_C3_SCRIPTS = (
    SCRIPTS_DIR / "pg16_backup.sh",
    SCRIPTS_DIR / "pg16_restore_verify.sh",
    SCRIPTS_DIR / "pg16_pitr_verify.sh",
)

REQUIRED_C308_DOCS = (
    REPO_ROOT / "docs" / "audit" / "EAOP-PHASE35-C3-FINAL-ACCEPTANCE.md",
    REPO_ROOT / "docs" / "architecture" / "EAOP-PG16-MODULE-INTEGRATION-CONTRACT.md",
    REPO_ROOT / "docs" / "ops" / "EAOP-PG16-PRODUCTION-READINESS.md",
    REPO_ROOT / "docs" / "ops" / "EAOP-PG16-DISASTER-RECOVERY-SOP.md",
    REPO_ROOT / "docs" / "audit" / "EAOP-PHASE35-C3-HANDOFF.md",
)

FORBIDDEN_PROD_TOKENS = (
    "eaop-iam-postgres",
    "reconcilex-postgres",
    "eaop-iam-redis",
    "reconcilex-redis",
    "eaop-iam-api",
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

LAN_IP_RE = re.compile(r"\b192\.168\.\d+\.\d+\b")
PRIVATE_KEY_HEADER_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")


def _load_model_gateway_crypto() -> tuple[Any, Any, Any, Any]:
    """Import the real Model Gateway `KeyVault` and error classes cleanly."""
    mg_root = str(REPO_ROOT / "ai" / "model-gateway")
    inserted = False
    if mg_root not in sys.path:
        sys.path.insert(0, mg_root)
        inserted = True
    try:
        crypto_mod = importlib.import_module("app.security.crypto")
        errors_mod = importlib.import_module("app.core.errors")
        return (
            crypto_mod.KeyVault,
            errors_mod.GatewayError,
            crypto_mod.mask_api_key,
            crypto_mod.redact_secrets_in_text,
        )
    finally:
        if inserted and mg_root in sys.path:
            sys.path.remove(mg_root)


def test_c308_all_seven_compose_files_isolation_unique_ports_and_security() -> None:
    """Verify every C3 Compose manifest enforces strict isolation and security baselines."""
    seen_host_ports: dict[str, str] = {}
    seen_networks: dict[str, str] = {}
    seen_volumes: dict[str, str] = {}

    for filename in ALL_C3_COMPOSE_FILES:
        path = COMPOSE_DIR / filename
        assert path.exists(), f"Missing C3 Compose file: {filename}"
        raw = path.read_text(encoding="utf-8")
        assert not LAN_IP_RE.search(raw), f"LAN IP leaked in {filename}"
        assert not PRIVATE_KEY_HEADER_RE.search(raw), f"Private key leaked in {filename}"

        non_image_lines = "\n".join(
            line for line in raw.splitlines() if not line.strip().startswith("image:")
        )
        for token in FORBIDDEN_PROD_TOKENS:
            assert token not in non_image_lines, f"Forbidden prod reference '{token}' in {filename}"

        data = yaml.safe_load(raw)
        assert isinstance(data, dict)
        assert str(data.get("name", "")).startswith("eaop-c3-"), f"Bad compose project name in {filename}"
        services = data.get("services") or {}
        assert services, f"Empty services in {filename}"

        for net_name in (data.get("networks") or {}).keys():
            assert net_name.startswith("eaop_c3_"), f"Non-isolated network '{net_name}' in {filename}"
            assert net_name not in seen_networks, f"Duplicate network '{net_name}' in {filename} and {seen_networks[net_name]}"
            seen_networks[net_name] = filename

        for vol_name in (data.get("volumes") or {}).keys():
            assert vol_name.startswith("eaop_c3_"), f"Non-isolated volume '{vol_name}' in {filename}"
            assert vol_name not in seen_volumes, f"Duplicate volume '{vol_name}' in {filename} and {seen_volumes[vol_name]}"
            seen_volumes[vol_name] = filename

        for svc_name, svc in services.items():
            assert svc.get("container_name") == svc_name
            assert svc.get("privileged") is False, f"{filename}:{svc_name} must set privileged: false"
            assert "no-new-privileges:true" in (svc.get("security_opt") or []), (
                f"{filename}:{svc_name} missing no-new-privileges:true"
            )
            assert svc.get("logging", {}).get("driver") == "json-file"
            assert svc.get("logging", {}).get("options", {}).get("max-size") == "10m"
            assert str(svc.get("logging", {}).get("options", {}).get("max-file")) == "5"
            assert "healthcheck" in svc, f"{filename}:{svc_name} missing healthcheck"
            assert svc.get("mem_limit"), f"{filename}:{svc_name} missing mem_limit"
            assert svc.get("cpus"), f"{filename}:{svc_name} missing cpus"
            assert svc.get("pids_limit"), f"{filename}:{svc_name} missing pids_limit"

            if filename in NON_ROOT_EXPLICIT_PG_COMPOSE:
                assert svc.get("user") == "999:999", f"{filename}:{svc_name} must explicitly set non-root user 999:999"

            for port_map in svc.get("ports", []):
                port_str = str(port_map)
                assert port_str.startswith("127.0.0.1:"), f"Non-loopback port '{port_str}' in {filename}:{svc_name}"
                host_port = port_str.split(":")[1]
                assert int(host_port) >= 15000, f"Low host port {host_port} in {filename}:{svc_name}"
                assert host_port not in seen_host_ports, (
                    f"Host port collision {host_port} between {filename} and {seen_host_ports[host_port]}"
                )
                seen_host_ports[host_port] = filename

    assert len(seen_host_ports) == 10, f"Expected 10 unique isolated C3 loopback ports, found {seen_host_ports}"


def test_c308_cross_evidence_structural_and_security_parity() -> None:
    """Confirm structural, Alembic, FORCE RLS, and Append-Only parity across C3-04..C3-07."""
    files = {
        "c3_04": EVIDENCE_DIR / "c3_04_baseline_diff.json",
        "c3_05": EVIDENCE_DIR / "c3_05_crash_consistency_report.json",
        "c3_06": EVIDENCE_DIR / "c3_06_pitr_verification_report.json",
        "c3_07": EVIDENCE_DIR / "c3_07_m3_m4_regression_report.json",
    }
    loaded: dict[str, dict[str, Any]] = {}
    for key, path in files.items():
        assert path.exists(), f"Missing evidence artifact: {path.name}"
        raw = path.read_text(encoding="utf-8")
        assert not LAN_IP_RE.search(raw), f"LAN IP leaked in {path.name}"
        assert not PRIVATE_KEY_HEADER_RE.search(raw), f"Private key leaked in {path.name}"
        loaded[key] = json.loads(raw)

    # C3-04 logical & physical totals
    for mode_key in ("logical_restore_vs_c303", "physical_restore_vs_c303"):
        sec = loaded["c3_04"][mode_key]
        assert sec["matched"] is True
        assert sec["data_completeness_pct"] == 100.0
        dbs = sec["databases"]
        assert sum(d["table_count"] for d in dbs.values()) == 69
        assert sum(d["index_count"] for d in dbs.values()) == 233
        assert sum(d["constraint_count"] for d in dbs.values()) == 210
        assert sum(d["force_rls_tables"] for d in dbs.values()) == 57
        assert sum(d["append_only_trigger_count"] for d in dbs.values()) == 11
        assert dbs["eaop_iam"]["alembic_revisions"] == {"alembic_version": "0001_init_eaop_iam"}
        assert dbs["eaop_ai"]["alembic_revisions"] == {
            "alembic_version": "0001_init_model_gateway",
            "alembic_version_agent": "0002_init_agent_engine",
        }
        assert dbs["reconcilex"]["alembic_revisions"] == {"alembic_version": "0005_add_iam_identity_mapping"}

    # C3-05 crash consistency parity
    c5_sec = loaded["c3_05"]["security_and_structural_post_crash"]
    assert loaded["c3_05"]["acid_consistency"]["committed_data_durability_pct"] == 100.0
    assert loaded["c3_05"]["acid_consistency"]["uncommitted_leaked_rows"] == 0
    assert c5_sec["tables_total"] == 69
    assert c5_sec["indexes_total"] == 233
    assert c5_sec["invalid_indexes"] == 0
    assert c5_sec["force_rls_tables"] == 57
    assert c5_sec["append_only_triggers"] == 11
    assert c5_sec["rls_live_isolation_verified"] is True
    assert c5_sec["append_only_owner_tamper_blocked"] is True

    # C3-06 PITR parity
    c6_sec = loaded["c3_06"]["c3_06_06_security_and_structural_gates"]
    assert c6_sec["status"] == "PASS"
    assert c6_sec["tables_total"] == 69
    assert c6_sec["indexes_total"] == 233
    assert c6_sec["invalid_indexes"] == 0
    assert c6_sec["constraints_total"] == 210
    assert c6_sec["force_rls_tables"] == 57
    assert c6_sec["append_only_triggers"] == 11
    assert c6_sec["privilege_escalated_roles"] == 0
    assert c6_sec["uncommitted_leaked_rows"] == 0
    assert loaded["c3_06"]["original_wal_archive_integrity_after_drills"]["status"] == "PASS"

    # C3-07 M3/M4 regression parity & honesty checks
    c7 = loaded["c3_07"]
    assert c7["provider_mode"] == "MOCK_PROVIDER"
    assert c7["commercial_llm_upstream"] == "NOT_TESTED"
    assert c7["c3_07_03_alembic_and_roles"]["privilege_escalated_roles"] == 0
    assert c7["c3_07_04_m3_model_gateway"]["status"] == "PASS"
    assert c7["c3_07_05_m4_agent_engine"]["status"] == "PASS"
    assert c7["c3_07_06_rls_and_security"]["status"] == "PASS"
    assert c7["c3_07_07_resilience_and_rollback"]["status"] == "PASS"


def test_c308_multifernet_historical_key_backup_restore_and_rotation_contract() -> None:
    """Verify historical MultiFernet ciphertext survives restore, key rotation, and fails closed without old key."""
    KeyVault, GatewayError, mask_api_key, redact_secrets_in_text = _load_model_gateway_crypto()

    key_v1 = Fernet.generate_key().decode("ascii")
    key_v2 = Fernet.generate_key().decode("ascii")
    historical_dummy_secret = "sk-eaop-c308-synthetic-historical-dummy-9876"

    # 1. Pre-backup encryption under historical master key k1
    source_vault = KeyVault(keys=[key_v1], active_key_id="mk-v1")
    stored_ciphertext_v1 = source_vault.encrypt(historical_dummy_secret)
    assert historical_dummy_secret not in stored_ciphertext_v1
    assert mask_api_key(historical_dummy_secret) == "sk-****9876"
    assert historical_dummy_secret not in redact_secrets_in_text(f"upstream error key={historical_dummy_secret}")

    # 2. Restored DB with preserved original key [k1] decrypts historical row identically
    restored_same_key_vault = KeyVault(keys=[key_v1], active_key_id="mk-v1")
    assert restored_same_key_vault.decrypt(stored_ciphertext_v1) == historical_dummy_secret

    # 3. Restored DB under rotated MultiFernet key ring [k2, k1] decrypts historical k1 row & rotates to k2
    rotated_ring_vault = KeyVault(keys=[key_v2, key_v1], active_key_id="mk-v2")
    assert rotated_ring_vault.decrypt(stored_ciphertext_v1) == historical_dummy_secret
    rotated_ciphertext_v2 = rotated_ring_vault.rotate_ciphertext(stored_ciphertext_v1)
    assert rotated_ciphertext_v2 != stored_ciphertext_v1
    assert historical_dummy_secret not in rotated_ciphertext_v2

    # 4. After key rotation completes and k1 is retired ([k2] only), rotated row decrypts cleanly
    post_retirement_vault = KeyVault(keys=[key_v2], active_key_id="mk-v2")
    assert post_retirement_vault.decrypt(rotated_ciphertext_v2) == historical_dummy_secret

    # 5. Negative: restoring unrotated k1 ciphertext WITHOUT escrowed historical key k1 fails closed (HTTP 500)
    with pytest.raises(GatewayError) as exc_info:
        post_retirement_vault.decrypt(stored_ciphertext_v1)
    assert exc_info.value.status_code == 500
    assert historical_dummy_secret not in str(exc_info.value)


def test_c308_required_scripts_and_final_deliverable_docs_exist_and_are_sanitized() -> None:
    """Verify all C3 core scripts and 5 final C3-08 docs exist, stay sanitized, and preserve calibrations."""
    for script_path in REQUIRED_C3_SCRIPTS:
        assert script_path.exists(), f"Missing core C3 script: {script_path}"
        raw = script_path.read_text(encoding="utf-8")
        assert not LAN_IP_RE.search(raw), f"LAN IP leaked in {script_path.name}"
        assert not PRIVATE_KEY_HEADER_RE.search(raw), f"Private key leaked in {script_path.name}"

    for doc_path in REQUIRED_C308_DOCS:
        assert doc_path.exists(), f"Missing required C3-08 deliverable: {doc_path.relative_to(REPO_ROOT)}"
        raw = doc_path.read_text(encoding="utf-8")
        assert len(raw.strip()) >= 1500, f"Deliverable document appears incomplete: {doc_path.name}"
        assert not LAN_IP_RE.search(raw), f"LAN IP leaked in {doc_path.name}"
        assert not PRIVATE_KEY_HEADER_RE.search(raw), f"Private key leaked in {doc_path.name}"

    # Mandatory calibration assertions on Final Acceptance & Production Readiness docs
    final_acc = (REPO_ROOT / "docs" / "audit" / "EAOP-PHASE35-C3-FINAL-ACCEPTANCE.md").read_text(encoding="utf-8")
    for required_marker in (
        "NOT TESTED",
        "MOCK_PROVIDER",
        "MultiFernet",
        "archive_timeout",
        "eaop-iam-postgres",
        "reconcilex-postgres",
        "C3-01",
        "C3-07",
        "C3-08",
    ):
        assert required_marker in final_acc, f"Final acceptance missing mandatory marker: {required_marker}"

    prod_ready = (REPO_ROOT / "docs" / "ops" / "EAOP-PG16-PRODUCTION-READINESS.md").read_text(encoding="utf-8")
    for required_marker in ("MultiFernet", "pg_archivecleanup", "75%", "80%", "NOT TESTED"):
        assert required_marker in prod_ready, f"Production readiness missing mandatory marker: {required_marker}"
