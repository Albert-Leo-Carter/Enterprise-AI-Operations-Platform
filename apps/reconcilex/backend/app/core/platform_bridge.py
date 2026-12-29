"""Monorepo & container bridge to EAOP shared platform_core security utilities (QSR W1/W3).

Resolves `shared/platform_core` in both Monorepo/CI (`<repo>/shared/platform_core`) and packaged
Docker images (`/app/vendor/platform_core`) so ReconcileX directly reuses group-wide SSRF and
PII/secret redaction contracts without duplicating core security primitives.
"""

from __future__ import annotations

from pathlib import Path
import sys

_parents = Path(__file__).resolve().parents
for _candidate in (
    *([_parents[2] / "vendor" / "platform_core"] if len(_parents) > 2 else []),
    *([_parents[5] / "shared" / "platform_core"] if len(_parents) > 5 else []),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from eaop_platform_core.redaction import (  # noqa: E402
    mask_pii_dict as shared_mask_pii_dict,
    redact_sensitive_text as shared_redact_sensitive_text,
    sanitize_url_no_userinfo as shared_sanitize_url_no_userinfo,
)
from eaop_platform_core.ssrf import (  # noqa: E402
    SSRFBlockedError,
    validate_endpoint_url as shared_validate_endpoint_url,
    validate_sftp_host as shared_validate_sftp_host,
)

USING_SHARED_PLATFORM_CORE = True

__all__ = [
    "SSRFBlockedError",
    "USING_SHARED_PLATFORM_CORE",
    "shared_mask_pii_dict",
    "shared_redact_sensitive_text",
    "shared_sanitize_url_no_userinfo",
    "shared_validate_endpoint_url",
    "shared_validate_sftp_host",
]
