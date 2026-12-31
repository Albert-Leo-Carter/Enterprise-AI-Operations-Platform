"""EAOP QSR-W5 — Automated Regression Gates for C2R-02, RX-03, INT-01, CON-01, and W3 Ops Packaging."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_w5_c2r02_and_rx03_reconcilex_c2r_compose_hardening() -> None:
    compose_path = REPO_ROOT / "infrastructure" / "docker" / "c2-remediation" / "compose" / "docker-compose.reconcilex.c2r.yml"
    raw = compose_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)

    # RX-03 (COR-04): No wildcard forwarded-allow-ips; must use TRUSTED_PROXY_IPS CIDR default
    api_cmd = " ".join(str(x) for x in data["services"]["api"]["command"])
    assert "--forwarded-allow-ips '*'" not in api_cmd
    assert "TRUSTED_PROXY_IPS:-172.16.0.0/12,10.0.0.0/8,127.0.0.1" in api_cmd

    # C2R-02 (COR-03): celery-beat probe excludes self/parent PID, splits NUL argv, catches OSError
    beat_hc = " ".join(str(x) for x in data["services"]["celery-beat"]["healthcheck"]["test"])
    assert "os.getpid()" in beat_hc
    assert "os.getppid()" in beat_hc
    assert "except OSError" in beat_hc
    assert "split(bytes([0]))" in beat_hc
    assert "b'beat' in argv" in beat_hc


def test_w5_int01_converged_redis_legacy_cleanup_and_rollback_allowlist() -> None:
    # Legacy redundant files must be removed
    for removed in (
        REPO_ROOT / "infrastructure" / "docker" / "phase3-reliability" / "docker-compose.phase3.hardened.yml",
        REPO_ROOT / "infrastructure" / "scripts" / "rollback_phase3.sh",
        REPO_ROOT / "infrastructure" / "docker" / "redis-reliability" / "redis.conf",
        REPO_ROOT / "infrastructure" / "docker" / "redis-reliability" / "users.acl.template",
    ):
        assert not removed.exists(), f"Legacy redundant file should be removed: {removed}"

    # Authoritative Redis configs combine C2R Unix Socket + C1 persistence/hygiene
    for conf_name in ("redis-iam.c2r.conf", "redis-reconcilex.c2r.conf"):
        conf = (REPO_ROOT / "infrastructure" / "docker" / "c2-remediation" / "redis" / conf_name).read_text(encoding="utf-8")
        for directive in ("unixsocket /run/redis/redis.sock", "unixsocketperm 600", "maxmemory-policy noeviction", "stop-writes-on-bgsave-error yes", "acllog-max-len 256"):
            assert directive in conf, f"Missing converged directive '{directive}' in {conf_name}"

    # ACL template includes resetchannels on all service users + eaop_healthcheck
    acl = (REPO_ROOT / "infrastructure" / "docker" / "c2-remediation" / "redis" / "users.iam.acl.template").read_text(encoding="utf-8")
    for user in ("eaop_healthcheck", "eaop_iam_app", "eaop_ai_gw", "eaop_ai_agent"):
        line = next(l for l in acl.splitlines() if l.startswith(f"user {user} "))
        assert "resetchannels" in line, f"Missing resetchannels for Redis ACL user {user}"

    # C1 test compose references authoritative C2R config and zero-exposure healthcheck
    c1_compose = (REPO_ROOT / "infrastructure" / "docker" / "redis-reliability" / "docker-compose.test.yml").read_text(encoding="utf-8")
    assert "../c2-remediation/redis/redis-iam.c2r.conf" in c1_compose
    assert "../c2-remediation/redis/eaop_redis_healthcheck.sh" in c1_compose
    assert "REDISCLI_AUTH" not in c1_compose

    # rollback_c2_remediation.sh enforces IMAGE_VAR allowlist via case
    rb = (REPO_ROOT / "infrastructure" / "docker" / "c2-remediation" / "scripts" / "rollback_c2_remediation.sh").read_text(encoding="utf-8")
    assert 'case "$IMAGE_VAR" in' in rb
    assert "RECONCILEX_BACKEND_IMAGE" in rb
    assert "allowlist rejected" in rb


def test_w5_con01_console_nginx_regex_and_security_headers() -> None:
    nginx_conf = (REPO_ROOT / "apps" / "eaop-console" / "nginx.conf").read_text(encoding="utf-8")
    sec_headers = (REPO_ROOT / "apps" / "eaop-console" / "security_headers.conf").read_text(encoding="utf-8")
    dockerfile = (REPO_ROOT / "apps" / "eaop-console" / "Dockerfile").read_text(encoding="utf-8")

    # Unified CON-01 regex blocks with or without trailing slash across all Console API prefixes
    m = re.search(
        r"location\s+~\s+(\^/\(\?:\(\?:[^\s{]+\)-api/\)\?\(\?:metrics\|internal\|api/v1/internal\)\(\?:/\|\$\))\s*\{\s*return\s+403;\s*\}",
        nginx_conf,
    )
    assert m is not None, "Expected unified CON-01 403 regex location block in apps/eaop-console/nginx.conf"
    actual_regex = m.group(1)
    for prefix in ("iam", "ai", "agent", "orch", "rag", "obs", "wf", "data", "taskflow", "datasync"):
        assert prefix in actual_regex, f"CON-01 regex missing '{prefix}-api' prefix: {actual_regex}"
    pat = re.compile(actual_regex)
    for blocked in (
        "/metrics",
        "/metrics/",
        "/internal",
        "/internal/",
        "/internal/probe",
        "/api/v1/internal",
        "/iam-api/metrics",
        "/iam-api/internal",
        "/iam-api/api/v1/internal",
        "/iam-api/api/v1/internal/authz",
        "/ai-api/internal",
        "/agent-api/internal",
        "/orch-api/internal",
        "/orch-api/api/v1/internal",
        "/rag-api/metrics",
        "/rag-api/internal",
        "/obs-api/internal",
        "/obs-api/metrics",
        "/wf-api/internal",
        "/wf-api/metrics",
        "/wf-api/api/v1/internal",
        "/data-api/internal",
        "/data-api/metrics",
        "/data-api/api/v1/internal",
        "/taskflow-api/metrics",
        "/taskflow-api/metrics/",
        "/taskflow-api/internal",
        "/taskflow-api/internal/",
        "/taskflow-api/api/v1/internal",
        "/taskflow-api/api/v1/internal/probe",
        "/datasync-api/metrics",
        "/datasync-api/metrics/",
        "/datasync-api/internal",
        "/datasync-api/internal/",
        "/datasync-api/api/v1/internal",
        "/datasync-api/api/v1/internal/probe",
    ):
        assert pat.search(blocked), f"CON-01 regex must block {blocked}"
    for allowed in (
        "/healthz",
        "/iam-api/health/ready",
        "/ai-api/sse-probe",
        "/agent-api/api/v1/agents",
        "/orch-api/api/v1/workflows",
        "/rag-api/api/v1/knowledge-bases",
        "/obs-api/api/v1/overview",
        "/wf-api/health/ready",
        "/wf-api/api/v1/workflows/instances",
        "/wf-api/api/v1/approvals/requests",
        "/data-api/health/ready",
        "/data-api/api/v1/data/integrations/connectors",
        "/data-api/api/v1/data/metadata/assets",
        "/data-api/api/v1/data/governance/audit-events",
        "/data-api/api/v1/data/quality/runs",
        "/data-api/api/v1/data/lineage/nodes",
        "/taskflow-api/health/ready",
        "/taskflow-api/api/v1/taskflow/jobs",
        "/taskflow-api/api/v1/taskflow/runs",
        "/taskflow-api/api/v1/taskflow/dlq",
        "/datasync-api/health/ready",
        "/datasync-api/api/v1/datasync/connectors",
        "/datasync-api/api/v1/datasync/pipelines",
        "/datasync-api/api/v1/datasync/sync-runs",
    ):
        assert not pat.search(allowed), f"CON-01 regex must NOT block {allowed}"

    # security_headers.conf included in server, /healthz, and /assets/
    assert nginx_conf.count("include /etc/nginx/security_headers.conf;") >= 3
    assert "Content-Security-Policy" in sec_headers
    assert "X-Frame-Options" in sec_headers
    assert "COPY security_headers.conf /etc/nginx/security_headers.conf" in dockerfile


def test_w5_w3_ops_reconcilex_packaging_and_prod_env_template() -> None:
    df = (REPO_ROOT / "apps" / "reconcilex" / "backend" / "Dockerfile.hybrid").read_text(encoding="utf-8")
    assert "/app/vendor/iam_sdk" in df
    assert "/app/vendor/platform_core" in df
    assert "COPY --from=platform_core" in df
    assert "PYTHONPATH=/app:/app/vendor/iam_sdk:/app/vendor/platform_core" in df

    build_sh = (REPO_ROOT / "infrastructure" / "docker" / "c2-remediation" / "scripts" / "build_release_reconcilex.sh").read_text(encoding="utf-8")
    assert "--build-context \"platform_core=${PLATFORM_CORE_DIR}\"" in build_sh
    assert "import eaop_platform_core, eaop_iam_sdk" in build_sh

    env_tpl = (REPO_ROOT / "infrastructure" / "docker" / "c2-remediation" / "templates" / "reconcilex.prod.env.example").read_text(encoding="utf-8")
    for key in (
        "CORS_ALLOW_ORIGINS=",
        "TRUSTED_PROXY_IPS=",
        "ALLOWED_CONNECTOR_HOSTS=",
        "IAM_FAIL_CLOSED_ON_REDIS_ERROR=true",
        "host_key_fingerprint_sha256",
    ):
        assert key in env_tpl, f"Missing W3 production env key/checklist item: {key}"
    assert "CORS_ALLOW_ORIGINS=*" not in env_tpl
    assert not re.search(r"192\.168\.\d+\.\d+", env_tpl)
