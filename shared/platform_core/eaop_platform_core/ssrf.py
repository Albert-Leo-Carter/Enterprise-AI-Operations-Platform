"""Group-wide zero-trust SSRF guard with DNS resolution & IPv4-mapped IPv6 checks (QSR W1)."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlparse

_BLOCKED_EXACT_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
        "100.100.100.200",
        "fd00:ec2::254",
    }
)


class SSRFBlockedError(ValueError):
    """Raised when a target URL or host violates EAOP SSRF policy."""


def _normalize_host(raw_host: str) -> str:
    return (raw_host or "").strip().lower().rstrip(".")


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
        or ip_obj.is_reserved
    )


def _resolve_host_ips(
    host: str,
    port: int,
    resolver: Callable[..., list[tuple]] | None = None,
) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    resolve_fn = resolver or socket.getaddrinfo
    try:
        infos = resolve_fn(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SSRFBlockedError(f"DNS resolution failed for host '{host}': {exc}") from exc
    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        ips.append(ipaddress.ip_address(raw_ip))
    if not ips:
        raise SSRFBlockedError(f"DNS resolution returned no addresses for host '{host}'")
    return ips


def validate_endpoint_url(
    url: str,
    *,
    allowed_hosts: Iterable[str] = (),
    allow_mock: bool = False,
    resolve_dns: bool = True,
    resolver: Callable[..., list[tuple]] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Validate an HTTP(S) endpoint URL against SSRF policy and return (clean_url, resolved_ips)."""
    clean = (url or "").strip()
    if allow_mock and clean.startswith("mock://"):
        return clean, ()
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SSRFBlockedError("Endpoint must be a valid http:// or https:// URL")

    host = _normalize_host(parsed.hostname)
    if not host:
        raise SSRFBlockedError("Endpoint hostname cannot be empty")
    if host in _BLOCKED_EXACT_HOSTS:
        raise SSRFBlockedError(f"Endpoint host '{host}' is blocked by SSRF policy")

    allowset = {_normalize_host(h) for h in allowed_hosts if (h or "").strip()}
    if host in allowset:
        return clean.rstrip("/"), ()

    # Block literal private/loopback/metadata IPs
    try:
        lit_ip = ipaddress.ip_address(host)
    except ValueError:
        lit_ip = None
    if lit_ip is not None:
        if _is_forbidden_ip(lit_ip):
            raise SSRFBlockedError(
                f"Private/loopback/reserved IP '{host}' requires explicit allowlist registration"
            )
        return clean.rstrip("/"), (str(lit_ip),)

    if host.endswith(".internal") or host.endswith(".local"):
        raise SSRFBlockedError(
            f"Internal hostname '{host}' requires explicit allowlist registration"
        )

    if not resolve_dns:
        return clean.rstrip("/"), ()

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    resolved_ips = _resolve_host_ips(host, port, resolver=resolver)
    for ip_obj in resolved_ips:
        if _is_forbidden_ip(ip_obj):
            raise SSRFBlockedError(
                f"Hostname '{host}' resolves to forbidden IP '{ip_obj}' (blocked by SSRF policy)"
            )
    return clean.rstrip("/"), tuple(str(ip) for ip in resolved_ips)


def validate_sftp_host(
    host: str,
    port: int = 22,
    *,
    allowed_hosts: Iterable[str] = (),
    resolve_dns: bool = True,
    resolver: Callable[..., list[tuple]] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Validate an SFTP target host (including DNS resolution) against SSRF policy."""
    norm = _normalize_host(host)
    if not norm:
        raise SSRFBlockedError("SFTP host cannot be empty")
    if norm in _BLOCKED_EXACT_HOSTS:
        raise SSRFBlockedError(f"SFTP host '{norm}' is blocked by SSRF policy")

    allowset = {_normalize_host(h) for h in allowed_hosts if (h or "").strip()}
    if norm in allowset:
        return norm, ()

    try:
        lit_ip = ipaddress.ip_address(norm)
    except ValueError:
        lit_ip = None
    if lit_ip is not None:
        if _is_forbidden_ip(lit_ip):
            raise SSRFBlockedError(f"SFTP IP '{norm}' is blocked by SSRF policy")
        return norm, (str(lit_ip),)

    if norm.endswith(".internal") or norm.endswith(".local"):
        raise SSRFBlockedError(f"Internal SFTP hostname '{norm}' requires explicit allowlist registration")

    if not resolve_dns:
        return norm, ()

    resolved_ips = _resolve_host_ips(norm, int(port), resolver=resolver)
    for ip_obj in resolved_ips:
        if _is_forbidden_ip(ip_obj):
            raise SSRFBlockedError(
                f"SFTP host '{norm}' resolves to forbidden IP '{ip_obj}' (blocked by SSRF policy)"
            )
    return norm, tuple(str(ip) for ip in resolved_ips)
