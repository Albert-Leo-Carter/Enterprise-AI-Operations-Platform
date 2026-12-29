"""Pre-write PII and credential redaction for enterprise memories (delegating to shared/platform_core)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_cur_parents = Path(__file__).resolve().parents
for _idx in range(min(len(_cur_parents), 6)):
    _candidate = _cur_parents[_idx] / "shared" / "platform_core"
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))
        break
if Path("/shared/platform_core").is_dir() and "/shared/platform_core" not in sys.path:
    sys.path.insert(0, "/shared/platform_core")

from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text  # noqa: E402


def sanitize_memory_text(text: str, *, max_chars: int = 4000) -> str:
    """Redact phones, ID cards, bank cards, emails, JWTs, API keys, and Bearer tokens before storage."""
    cleaned = redact_sensitive_text(str(text or "")).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars] + "... [TRUNCATED]"
    return cleaned


def sanitize_memory_payload(payload: Any) -> Any:
    """Recursively mask sensitive keys and PII patterns in structured memory metadata."""
    return mask_pii_dict(payload)
