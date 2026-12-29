"""Security, PII/secret redaction, and SSRF validation reusing `shared/platform_core`."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

_parents = Path(__file__).resolve().parents
for _candidate in (
    Path("/shared/platform_core"),
    *([_parents[4] / "shared" / "platform_core"] if len(_parents) > 4 else []),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from eaop_platform_core.redaction import (  # noqa: E402
    mask_pii_dict,
    redact_sensitive_text,
    sanitize_url_no_userinfo,
)
from eaop_platform_core.ssrf import SSRFBlockedError, validate_endpoint_url  # noqa: E402

from app.core.errors import OrchError, OrchErrorCode

_FORBIDDEN_A2A_CREDENTIAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(?:postgresql|postgres|mysql|redis|rediss|mongodb)://[^\s:@]+:[^\s@]+@"),
    re.compile(r"(?i)\bbearer\s+eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"),
)

_FORBIDDEN_A2A_CREDENTIAL_KEYS = frozenset(
    {
        "access_token",
        "refresh_token",
        "bearer_token",
        "authorization",
        "db_password",
        "database_url",
        "connection_string",
        "private_key",
    }
)


def redact_structure(obj: Any) -> Any:
    """Recursively mask sensitive keys, JWTs, API keys, and PII via `eaop_platform_core`."""
    return mask_pii_dict(obj)


def sanitize_a2a_payload(payload: dict[str, Any], *, max_bytes: int = 65536) -> dict[str, Any]:
    """Validate and redact an A2A Envelope payload before persistence or inter-agent handoff.

    Hard rules:
    1. Rejects explicit credential keys (`access_token`, `database_url`, `private_key`, etc.).
    2. Rejects raw DB connection strings or Bearer JWTs embedded in payload strings.
    3. Applies `eaop_platform_core.redaction.mask_pii_dict` to redact all remaining PII/secrets.
    4. Enforces strict UTF-8 JSON size upper bound (default 64KB).
    """
    if not isinstance(payload, dict):
        raise OrchError(
            "A2A payload must be a JSON object",
            code=OrchErrorCode.A2A_POLICY_VIOLATION,
            status_code=422,
        )

    def _check_forbidden(node: Any, depth: int = 0) -> None:
        if depth > 16:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                if str(k).strip().lower() in _FORBIDDEN_A2A_CREDENTIAL_KEYS:
                    raise OrchError(
                        f"A2A payload MUST NOT carry credential/token field '{k}'",
                        code=OrchErrorCode.A2A_POLICY_VIOLATION,
                        status_code=422,
                    )
                _check_forbidden(v, depth + 1)
        elif isinstance(node, list):
            for item in node:
                _check_forbidden(item, depth + 1)
        elif isinstance(node, str):
            for pat in _FORBIDDEN_A2A_CREDENTIAL_PATTERNS:
                if pat.search(node):
                    raise OrchError(
                        "A2A payload MUST NOT contain raw Bearer JWTs or database credentials",
                        code=OrchErrorCode.A2A_POLICY_VIOLATION,
                        status_code=422,
                    )

    _check_forbidden(payload)
    redacted = mask_pii_dict(payload)
    encoded_size = len(json.dumps(redacted, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if encoded_size > max_bytes:
        raise OrchError(
            f"A2A payload exceeds maximum allowed size ({encoded_size} > {max_bytes} bytes)",
            code=OrchErrorCode.A2A_POLICY_VIOLATION,
            status_code=422,
        )
    return redacted


def validate_upstream_url(url: str, *, allowed_hosts: frozenset[str]) -> str:
    """Validate upstream M3/M4/IAM URLs with `eaop_platform_core.ssrf`."""
    try:
        clean, _ = validate_endpoint_url(
            url,
            allowed_hosts=allowed_hosts,
            allow_mock=False,
            resolve_dns=False,
        )
        return clean
    except SSRFBlockedError as exc:
        raise OrchError(
            f"Upstream URL blocked by SSRF policy: {exc}",
            code=OrchErrorCode.SSRF_BLOCKED,
            status_code=403,
        ) from exc


__all__ = [
    "SSRFBlockedError",
    "redact_sensitive_text",
    "redact_structure",
    "sanitize_a2a_payload",
    "sanitize_url_no_userinfo",
    "validate_upstream_url",
]
