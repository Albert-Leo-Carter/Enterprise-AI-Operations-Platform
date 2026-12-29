"""Security guards for external connectors: SSRF protection & SFTP path sanitization."""

from __future__ import annotations

from collections.abc import Callable
import posixpath
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.exceptions import ReconcileXError
from app.core.platform_bridge import (
    SSRFBlockedError,
    shared_validate_endpoint_url,
    shared_validate_sftp_host,
)

_ALLOWED_HTTP_SCHEMES_PROD = frozenset({"https"})
_ALLOWED_HTTP_SCHEMES_DEV = frozenset({"https", "http"})


def validate_connector_http_url_with_ips(
    url: str,
    *,
    allow_private: bool | None = None,
    resolver: Callable[..., list[tuple]] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Validate HTTP API connector endpoint URL via shared eaop_platform_core.ssrf (RX-02 / RX-06)."""
    settings = get_settings()
    allow_priv = (
        settings.ALLOW_PRIVATE_CONNECTOR_ENDPOINTS
        if allow_private is None
        else allow_private
    )
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    allowed_schemes = _ALLOWED_HTTP_SCHEMES_DEV if allow_priv else _ALLOWED_HTTP_SCHEMES_PROD
    if parsed.scheme.lower() not in allowed_schemes:
        raise ReconcileXError(
            "CONNECTOR_URL_FORBIDDEN_422",
            f"Connector endpoint scheme '{parsed.scheme}' is not allowed (HTTPS required in production)",
            status_code=422,
        )
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ReconcileXError("CONNECTOR_URL_INVALID_422", "Connector URL must specify a hostname", status_code=422)

    if allow_priv:
        return cleaned, ()

    try:
        validated_url, resolved_ips = shared_validate_endpoint_url(
            cleaned,
            allowed_hosts=settings.allowed_connector_hosts,
            allow_mock=False,
            resolve_dns=True,
            resolver=resolver,
        )
    except SSRFBlockedError as exc:
        msg = str(exc)
        code = "CONNECTOR_DNS_FAILED_422" if "DNS resolution failed" in msg else "SSRF_BLOCKED_422"
        raise ReconcileXError(code, msg, status_code=422) from exc
    return validated_url, resolved_ips


def validate_connector_http_url(
    url: str,
    *,
    allow_private: bool | None = None,
    resolver: Callable[..., list[tuple]] | None = None,
) -> str:
    """Validate an HTTP API connector endpoint URL and block SSRF targets."""
    validated_url, _ = validate_connector_http_url_with_ips(
        url, allow_private=allow_private, resolver=resolver
    )
    return validated_url


def validate_sftp_host_with_ips(
    host: str,
    *,
    port: int = 22,
    allow_private: bool | None = None,
    resolver: Callable[..., list[tuple]] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Validate SFTP hostname via shared eaop_platform_core.ssrf including DNS resolution (RX-02)."""
    settings = get_settings()
    allow_priv = (
        settings.ALLOW_PRIVATE_CONNECTOR_ENDPOINTS
        if allow_private is None
        else allow_private
    )
    cleaned = (host or "").strip()
    if not cleaned or any(ch in cleaned for ch in (" ", "/", "\\", "@", ":", "\x00", "\r", "\n")):
        raise ReconcileXError("SFTP_HOST_INVALID_422", "Invalid SFTP hostname", status_code=422)

    if allow_priv:
        return cleaned, ()

    try:
        norm_host, resolved_ips = shared_validate_sftp_host(
            cleaned,
            port=int(port),
            allowed_hosts=settings.allowed_connector_hosts,
            resolve_dns=True,
            resolver=resolver,
        )
    except SSRFBlockedError as exc:
        msg = str(exc)
        code = "CONNECTOR_DNS_FAILED_422" if "DNS resolution failed" in msg else "SSRF_BLOCKED_422"
        raise ReconcileXError(code, msg, status_code=422) from exc
    return norm_host, resolved_ips


def validate_sftp_host(
    host: str,
    *,
    port: int = 22,
    allow_private: bool | None = None,
    resolver: Callable[..., list[tuple]] | None = None,
) -> str:
    """Validate SFTP hostname against loopback/private/DNS-rebinding SSRF targets (RX-02)."""
    norm_host, _ = validate_sftp_host_with_ips(
        host, port=port, allow_private=allow_private, resolver=resolver
    )
    return norm_host


def sanitize_sftp_remote_dir(remote_dir: str) -> str:
    """Normalize SFTP remote directory and strictly reject directory traversal or control chars."""
    raw = (remote_dir or "/").strip().replace("\\", "/")
    if any(ch in raw for ch in ("\x00", "\r", "\n")):
        raise ReconcileXError(
            "SFTP_PATH_TRAVERSAL_422",
            "SFTP remote_dir contains forbidden control characters",
            status_code=422,
        )
    if ".." in raw.split("/"):
        raise ReconcileXError(
            "SFTP_PATH_TRAVERSAL_422",
            "SFTP remote_dir must not contain '..' traversal segments",
            status_code=422,
        )
    normalized = posixpath.normpath(raw if raw.startswith("/") else f"/{raw}")
    if ".." in normalized.split("/"):
        raise ReconcileXError(
            "SFTP_PATH_TRAVERSAL_422",
            "Invalid normalized SFTP remote_dir",
            status_code=422,
        )
    return normalized


def sanitize_sftp_filename(filename: str) -> str:
    """Ensure a discovered SFTP filename is strictly a single safe path segment."""
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or filename in (".", "..")
        or any(ch in filename for ch in ("\x00", "\r", "\n"))
    ):
        raise ReconcileXError(
            "SFTP_FILENAME_INVALID_422",
            f"Unsafe SFTP filename: {filename!r}",
            status_code=422,
        )
    return filename
