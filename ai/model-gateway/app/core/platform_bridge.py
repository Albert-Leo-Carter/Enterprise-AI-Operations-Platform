"""Monorepo & container bridge to EAOP shared platform_core security utilities (QSR W1/W4).

Resolves `shared/platform_core` in both Monorepo/CI (`<repo>/shared/platform_core`) and packaged
Docker images (`/shared/platform_core` or `/app/vendor/platform_core`) so Model Gateway directly
reuses group-wide SSRF and redaction contracts without duplicating core security primitives.
"""

from __future__ import annotations

from pathlib import Path
import sys

_parents = Path(__file__).resolve().parents
for _candidate in (
    Path("/shared/platform_core"),
    *([_parents[2] / "vendor" / "platform_core"] if len(_parents) > 2 else []),
    *([_parents[4] / "shared" / "platform_core"] if len(_parents) > 4 else []),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from eaop_platform_core.ssrf import (  # noqa: E402
    SSRFBlockedError,
    validate_endpoint_url as shared_validate_endpoint_url,
)

USING_SHARED_PLATFORM_CORE = True

__all__ = [
    "SSRFBlockedError",
    "USING_SHARED_PLATFORM_CORE",
    "shared_validate_endpoint_url",
]
