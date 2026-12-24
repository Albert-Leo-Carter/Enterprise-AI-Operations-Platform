"""SSRF protection for model provider endpoints."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.errors import ValidationGatewayError

_BLOCKED_METADATA_HOSTS = frozenset({"169.254.169.254", "metadata.google.internal", "100.100.100.200"})


def validate_provider_endpoint(url: str, *, allow_mock: bool = False) -> str:
    clean = (url or "").strip()
    if allow_mock and clean.startswith("mock://"):
        return clean
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValidationGatewayError("Endpoint must be a valid http:// or https:// URL")

    host = parsed.hostname.lower()
    if host in _BLOCKED_METADATA_HOSTS:
        raise ValidationGatewayError(f"Endpoint host '{host}' is blocked by SSRF policy")

    settings = get_settings()
    if host in settings.allowed_internal_hosts:
        return clean.rstrip("/")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            raise ValidationGatewayError(f"Endpoint IP '{host}' is blocked by SSRF policy")
        if (ip.is_private or ip.is_loopback) and host not in settings.allowed_internal_hosts:
            raise ValidationGatewayError(
                f"Private/loopback endpoint '{host}' requires explicit registration in ALLOWED_INTERNAL_ENDPOINTS"
            )
    except ValueError:
        # Hostname (not literal IP)
        if host.endswith(".internal") and host not in settings.allowed_internal_hosts:
            raise ValidationGatewayError(
                f"Internal hostname '{host}' requires explicit registration in ALLOWED_INTERNAL_ENDPOINTS"
            )

    return clean.rstrip("/")
