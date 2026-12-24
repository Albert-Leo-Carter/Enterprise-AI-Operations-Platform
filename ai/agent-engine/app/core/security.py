"""Secret/PII redaction and SSRF protection for Agent Engine prompts, logs, and tool endpoints."""

from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.errors import AgentErrorCode, ValidationAgentError

_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{12,}|Bearer\s+[A-Za-z0-9\.\-_]{16,}|eyJ[A-Za-z0-9_\-]{12,}\.[A-Za-z0-9_\-]{12,}\.[A-Za-z0-9_\-]{12,})",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)")
_CARD_RE = re.compile(r"(?<!\d)(\d{4})\d{8,12}(\d{4})(?!\d)")
_SENSITIVE_KEY_NAMES = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "authorization",
        "private_key",
        "token",
        "credential",
    }
)
_BLOCKED_METADATA_HOSTS = frozenset({"169.254.169.254", "metadata.google.internal", "100.100.100.200"})


def redact_sensitive_text(text: str) -> str:
    if not text:
        return text
    cleaned = _SECRET_RE.sub("[REDACTED_SECRET]", text)
    cleaned = _PHONE_RE.sub(r"\1****\2", cleaned)
    cleaned = _CARD_RE.sub(r"\1********\2", cleaned)
    return cleaned


def redact_sensitive_structure(obj: Any, *, max_depth: int = 8) -> Any:
    """Recursively sanitize dicts/lists before writing to logs, checkpoints, or audit tables."""
    if max_depth <= 0:
        return "[TRUNCATED]"
    if isinstance(obj, str):
        return redact_sensitive_text(obj)
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(sk in kl for sk in _SENSITIVE_KEY_NAMES):
                out[str(k)] = "[REDACTED]"
            else:
                out[str(k)] = redact_sensitive_structure(v, max_depth=max_depth - 1)
        return out
    if isinstance(obj, list):
        return [redact_sensitive_structure(item, max_depth=max_depth - 1) for item in obj[:100]]
    return obj


def assert_no_secrets_in_prompt(prompt: str) -> None:
    """Reject prompts containing literal API keys, private keys, or Bearer JWTs."""
    if not prompt:
        return
    if _SECRET_RE.search(prompt) or "BEGIN PRIVATE KEY" in prompt.upper() or "BEGIN RSA PRIVATE KEY" in prompt.upper():
        raise ValidationAgentError(
            "System prompt must NOT contain literal API keys, private keys, or Bearer tokens"
        )


def validate_tool_endpoint(url: str) -> str:
    """Zero-trust SSRF guard for INTERNAL_REST and MCP tool URLs."""
    clean = (url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValidationAgentError("Tool endpoint must be a valid http:// or https:// URL", code=AgentErrorCode.SSRF_BLOCKED)

    host = parsed.hostname.lower()
    if host in _BLOCKED_METADATA_HOSTS:
        raise ValidationAgentError(f"Tool endpoint host '{host}' blocked by SSRF policy", code=AgentErrorCode.SSRF_BLOCKED)

    settings = get_settings()
    if host in settings.allowed_internal_tool_hosts:
        return clean.rstrip("/")

    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_private or ip.is_loopback:
            raise ValidationAgentError(
                f"Private/loopback tool endpoint '{host}' requires explicit registration in ALLOWED_INTERNAL_TOOL_HOSTS",
                code=AgentErrorCode.SSRF_BLOCKED,
            )
    except ValueError:
        if host.endswith(".internal") or host == "localhost":
            raise ValidationAgentError(
                f"Internal tool host '{host}' requires explicit registration in ALLOWED_INTERNAL_TOOL_HOSTS",
                code=AgentErrorCode.SSRF_BLOCKED,
            )

    return clean.rstrip("/")
