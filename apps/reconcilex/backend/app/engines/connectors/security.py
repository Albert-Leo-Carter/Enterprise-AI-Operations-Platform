"""Security guards for external connectors: SSRF protection & SFTP path sanitization."""

from __future__ import annotations

import ipaddress
import posixpath
import socket
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.exceptions import ReconcileXError

_ALLOWED_HTTP_SCHEMES_PROD = frozenset({"https"})
_ALLOWED_HTTP_SCHEMES_DEV = frozenset({"https", "http"})


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_connector_http_url(url: str, *, allow_private: bool | None = None) -> str:
    """Validate an HTTP API connector endpoint URL and block SSRF targets."""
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

    if not allow_priv:
        if hostname in ("localhost", "localhost.localdomain") or hostname.endswith(".local"):
            raise ReconcileXError(
                "SSRF_BLOCKED_422",
                f"Private/local hostname '{hostname}' is blocked by SSRF policy",
                status_code=422,
            )
        # Direct IP literal check
        try:
            lit_ip = ipaddress.ip_address(hostname)
        except ValueError:
            lit_ip = None

        if lit_ip is not None:
            if _is_forbidden_ip(lit_ip):
                raise ReconcileXError(
                    "SSRF_BLOCKED_422",
                    f"Target IP '{lit_ip}' is in a restricted/private range",
                    status_code=422,
                )
        else:
            # DNS resolution check to prevent DNS rebinding to internal IPs / cloud IMDS
            try:
                infos = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
            except socket.gaierror as exc:
                raise ReconcileXError(
                    "CONNECTOR_DNS_FAILED_422",
                    f"Unable to resolve connector hostname '{hostname}'",
                    status_code=422,
                ) from exc
            for _fam, _type, _proto, _canon, sockaddr in infos:
                resolved_ip = ipaddress.ip_address(sockaddr[0])
                if _is_forbidden_ip(resolved_ip):
                    raise ReconcileXError(
                        "SSRF_BLOCKED_422",
                        f"Hostname '{hostname}' resolves to restricted IP '{resolved_ip}'",
                        status_code=422,
                    )
    return cleaned


def validate_sftp_host(host: str, *, allow_private: bool | None = None) -> str:
    """Validate SFTP hostname against loopback/metadata SSRF targets unless private endpoints allowed."""
    settings = get_settings()
    allow_priv = (
        settings.ALLOW_PRIVATE_CONNECTOR_ENDPOINTS
        if allow_private is None
        else allow_private
    )
    cleaned = (host or "").strip()
    if not cleaned or any(ch in cleaned for ch in (" ", "/", "\\", "@", ":")):
        raise ReconcileXError("SFTP_HOST_INVALID_422", "Invalid SFTP hostname", status_code=422)

    if not allow_priv:
        low = cleaned.lower()
        if low in ("localhost", "localhost.localdomain") or low.endswith(".local"):
            raise ReconcileXError("SSRF_BLOCKED_422", f"SFTP host '{cleaned}' is blocked", status_code=422)
        try:
            lit_ip = ipaddress.ip_address(low)
            if _is_forbidden_ip(lit_ip):
                raise ReconcileXError(
                    "SSRF_BLOCKED_422", f"SFTP target IP '{lit_ip}' is blocked", status_code=422
                )
        except ValueError:
            pass
    return cleaned


def sanitize_sftp_remote_dir(remote_dir: str) -> str:
    """Normalize SFTP remote directory and strictly reject directory traversal segments."""
    raw = (remote_dir or "/").strip().replace("\\", "/")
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
    if not filename or "/" in filename or "\\" in filename or filename in (".", ".."):
        raise ReconcileXError(
            "SFTP_FILENAME_INVALID_422",
            f"Unsafe SFTP filename: {filename!r}",
            status_code=422,
        )
    return filename
