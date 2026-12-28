"""Unit tests for eaop_platform_core shared security & reliability primitives (QSR W1)."""

from __future__ import annotations

import socket
import pytest

from eaop_platform_core.health import evaluate_readiness_checks
from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text, sanitize_url_no_userinfo
from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url, validate_sftp_host


def _fake_resolver_factory(ip_list: list[str]):
    def _resolve(host: str, port: int, type: int = 0):
        out = []
        for ip in ip_list:
            fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
            out.append((fam, socket.SOCK_STREAM, 6, "", (ip, port)))
        return out

    return _resolve


def test_ssrf_blocks_localhost_trailing_dot_and_metadata() -> None:
    for bad in (
        "http://localhost:8090/api",
        "http://localhost./api",
        "http://metadata.google.internal./computeMetadata/v1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:5432/",
        "http://[::ffff:127.0.0.1]:8080/",
        "http://eaop-iam-api.internal:8090/",
        "ftp://example.com/file",
    ):
        with pytest.raises(SSRFBlockedError):
            validate_endpoint_url(bad, resolver=_fake_resolver_factory(["93.184.216.34"]))


def test_ssrf_blocks_dns_resolving_to_private_or_loopback() -> None:
    with pytest.raises(SSRFBlockedError):
        validate_endpoint_url(
            "https://evil-rebind.example.com/v1",
            resolver=_fake_resolver_factory(["10.0.0.5"]),
        )
    with pytest.raises(SSRFBlockedError):
        validate_endpoint_url(
            "https://docker-service-name:8090/v1",
            resolver=_fake_resolver_factory(["172.18.0.4"]),
        )
    with pytest.raises(SSRFBlockedError):
        validate_endpoint_url(
            "https://ipv6-mapped.example.com/v1",
            resolver=_fake_resolver_factory(["::ffff:169.254.169.254"]),
        )


def test_ssrf_allows_public_ip_and_explicit_allowlist() -> None:
    url, ips = validate_endpoint_url(
        "https://api.openai.com/v1/",
        resolver=_fake_resolver_factory(["104.18.7.192"]),
    )
    assert url == "https://api.openai.com/v1"
    assert ips == ("104.18.7.192",)

    url2, ips2 = validate_endpoint_url(
        "http://eaop-iam-api:8090/",
        allowed_hosts=("eaop-iam-api",),
        resolver=_fake_resolver_factory(["172.18.0.2"]),
    )
    assert url2 == "http://eaop-iam-api:8090"
    assert ips2 == ()


def test_ssrf_sftp_host_dns_validation() -> None:
    with pytest.raises(SSRFBlockedError):
        validate_sftp_host("internal-sftp.example.com", 22, resolver=_fake_resolver_factory(["192.168.1.10"]))
    host, ips = validate_sftp_host("sftp.partner.example.com", 22, resolver=_fake_resolver_factory(["93.184.216.34"]))
    assert host == "sftp.partner.example.com"
    assert ips == ("93.184.216.34",)


def test_redaction_masks_pii_secrets_and_url_userinfo() -> None:
    assert sanitize_url_no_userinfo("postgresql://user:s3cr3t@db:5432/eaop?sslmode=require") == "postgresql://db:5432/eaop"
    txt = "Authorization: Bearer abcdef1234567890 token sk-1234567890abcdef1234 phone 13812345678 email a@b.com"
    red = redact_sensitive_text(txt)
    assert "abcdef1234567890" not in red
    assert "sk-1234567890abcdef1234" not in red
    assert "13812345678" not in red
    assert "a@b.com" not in red

    payload = {
        "order_id": "ORD-001",
        "customer_phone": "13900001111",
        "银行卡号": "6222021234567890123",
        "nested": {"note": "contact test@corp.example.com"},
    }
    masked = mask_pii_dict(payload)
    assert masked["order_id"] == "ORD-001"
    assert masked["customer_phone"] == "[REDACTED]"
    assert masked["银行卡号"] == "[REDACTED]"
    assert "test@corp.example.com" not in masked["nested"]["note"]


def test_readiness_health_require_redis_false_returns_200() -> None:
    code, payload = evaluate_readiness_checks(
        service_name="eaop-test",
        db_check={"status": "ok", "latency_ms": 1.2, "reason": None},
        redis_check={"status": "error", "latency_ms": 50.0, "required": False, "reason": "connection_error"},
        redis_required=False,
    )
    assert code == 200
    assert payload["status"] == "ready"
    assert payload["checks"]["redis"]["status"] == "error"

    code2, payload2 = evaluate_readiness_checks(
        service_name="eaop-test",
        db_check={"status": "ok", "latency_ms": 1.2, "reason": None},
        redis_check={"status": "error", "latency_ms": 50.0, "required": True, "reason": "connection_error"},
        redis_required=True,
    )
    assert code2 == 503
    assert payload2["status"] == "degraded"
