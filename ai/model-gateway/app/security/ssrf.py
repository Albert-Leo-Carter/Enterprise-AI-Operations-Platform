"""SSRF protection for model provider endpoints (delegates to shared `eaop_platform_core.ssrf`)."""

from __future__ import annotations

from collections.abc import Callable

from app.core.config import get_settings
from app.core.errors import ValidationGatewayError
from app.core.platform_bridge import SSRFBlockedError, shared_validate_endpoint_url


def validate_provider_endpoint(
    url: str,
    *,
    allow_mock: bool = False,
    resolve_dns: bool = True,
    resolver: Callable[..., list[tuple]] | None = None,
) -> str:
    """Validate a provider endpoint URL against group-wide SSRF policy (DNS + IPv4/IPv6 checks)."""
    settings = get_settings()
    try:
        clean_url, _ = shared_validate_endpoint_url(
            url,
            allowed_hosts=settings.allowed_internal_hosts,
            allow_mock=allow_mock,
            resolve_dns=resolve_dns,
            resolver=resolver,
        )
    except SSRFBlockedError as exc:
        raise ValidationGatewayError(str(exc)) from exc
    return clean_url
