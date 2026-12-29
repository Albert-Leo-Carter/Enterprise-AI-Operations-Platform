"""SSRF protection, SFTP host key fingerprint verification, and MultiFernet credential encryption."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, MultiFernet

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import BadRequestError, DataErrorCode

attach_monorepo_packages()

from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url, validate_sftp_host  # noqa: E402

_SHA256_FP_RE = re.compile(r"^SHA256:[A-Za-z0-9+/=]{32,64}$")
_MD5_FP_RE = re.compile(r"^(?:MD5:)?(?:[0-9a-fA-F]{2}:){15}[0-9a-fA-F]{2}$")
_ALLOWED_DB_DRIVERS = frozenset({"postgresql", "mysql", "oracle", "mssql", "clickhouse", "duckdb"})

_EPHEMERAL_FERNET_KEY: bytes | None = None


def _get_multi_fernet() -> MultiFernet:
    global _EPHEMERAL_FERNET_KEY
    raw_keys = (get_settings().CREDENTIALS_ENCRYPTION_KEYS or "").strip()
    if raw_keys:
        fernets = [Fernet(k.strip().encode("utf-8")) for k in raw_keys.split(",") if k.strip()]
        if fernets:
            return MultiFernet(fernets)
    if _EPHEMERAL_FERNET_KEY is None:
        _EPHEMERAL_FERNET_KEY = Fernet.generate_key()
    return MultiFernet([Fernet(_EPHEMERAL_FERNET_KEY)])


def encrypt_credentials(credentials: dict[str, Any] | None) -> str | None:
    if not credentials:
        return None
    raw = json.dumps(credentials, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return _get_multi_fernet().encrypt(raw).decode("utf-8")


def decrypt_credentials(ciphertext: str | None) -> dict[str, Any]:
    if not ciphertext:
        return {}
    raw = _get_multi_fernet().decrypt(ciphertext.encode("utf-8"))
    return json.loads(raw.decode("utf-8"))


def validate_sftp_host_key_fingerprint(fingerprint: str | None) -> str:
    """Enforce strict SFTP host key fingerprint pinning to prevent MITM attacks."""
    fp = (fingerprint or "").strip()
    if not fp:
        raise BadRequestError(
            "SFTP connector requires pinned sftp_host_key_fingerprint (SHA256:... or MD5:...)",
            code=DataErrorCode.SFTP_HOST_KEY_INVALID,
        )
    if not (_SHA256_FP_RE.match(fp) or _MD5_FP_RE.match(fp)):
        raise BadRequestError(
            "Invalid SFTP host key fingerprint format; expected 'SHA256:<base64>' or 'MD5:<16-byte-hex>'",
            code=DataErrorCode.SFTP_HOST_KEY_INVALID,
        )
    return fp


def verify_sftp_fingerprint_match(expected_fingerprint: str, presented_fingerprint: str) -> None:
    """Verify server-presented SFTP host key fingerprint matches the pinned value."""
    exp = validate_sftp_host_key_fingerprint(expected_fingerprint)
    got = (presented_fingerprint or "").strip()
    if exp != got:
        raise BadRequestError(
            "SFTP host key fingerprint mismatch (possible MITM attack)",
            code=DataErrorCode.SFTP_HOST_KEY_INVALID,
        )


def validate_connector_endpoint(
    *,
    connector_type: str,
    endpoint_url: str,
    sftp_host_key_fingerprint: str | None = None,
    db_driver: str | None = None,
) -> tuple[str, str | None, str | None]:
    """Validate connector endpoint against EAOP SSRF policy and protocol contracts."""
    settings = get_settings()
    allowed_hosts = settings.parsed_connector_allowed_hosts()
    resolve_dns = bool(settings.CONNECTOR_SSRF_RESOLVE_DNS)
    ctype = (connector_type or "").strip().upper()

    if ctype == "HTTP":
        try:
            clean_url, _ = validate_endpoint_url(
                endpoint_url,
                allowed_hosts=allowed_hosts,
                allow_mock=False,
                resolve_dns=resolve_dns,
            )
        except SSRFBlockedError as exc:
            raise BadRequestError(str(exc), code=DataErrorCode.SSRF_BLOCKED) from exc
        return clean_url, None, None

    if ctype == "SFTP":
        fp = validate_sftp_host_key_fingerprint(sftp_host_key_fingerprint)
        clean = (endpoint_url or "").strip()
        parsed = urlparse(clean if "://" in clean else f"sftp://{clean}")
        if parsed.scheme != "sftp" or not parsed.hostname:
            raise BadRequestError("SFTP endpoint must be a valid sftp://host[:port]/path or host[:port]")
        port = parsed.port or 22
        try:
            validate_sftp_host(
                parsed.hostname,
                port=port,
                allowed_hosts=allowed_hosts,
                resolve_dns=resolve_dns,
            )
        except SSRFBlockedError as exc:
            raise BadRequestError(str(exc), code=DataErrorCode.SSRF_BLOCKED) from exc
        return clean, fp, None

    if ctype == "DB":
        drv = (db_driver or "").strip().lower()
        if drv not in _ALLOWED_DB_DRIVERS:
            raise BadRequestError(f"Unsupported db_driver '{drv}'; allowed: {sorted(_ALLOWED_DB_DRIVERS)}")
        clean = (endpoint_url or "").strip()
        parsed = urlparse(clean if "://" in clean else f"{drv}://{clean}")
        if not parsed.hostname:
            raise BadRequestError("DB connector endpoint must include a valid hostname")
        port = parsed.port or 5432
        try:
            validate_sftp_host(
                parsed.hostname,
                port=port,
                allowed_hosts=allowed_hosts,
                resolve_dns=resolve_dns,
            )
        except SSRFBlockedError as exc:
            raise BadRequestError(str(exc), code=DataErrorCode.SSRF_BLOCKED) from exc
        return clean, None, drv

    raise BadRequestError(f"Unsupported connector_type '{connector_type}'; must be SFTP, HTTP, or DB")
