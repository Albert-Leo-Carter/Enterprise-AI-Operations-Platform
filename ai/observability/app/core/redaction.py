"""Observability-grade redaction layered on top of `shared/platform_core.redaction`.

Guarantees zero leakage of raw prompts, system prompts, completions, API keys,
JWTs, bearer tokens, URL credentials, or PII in stored spans, alert payloads,
logs, or exported cost/trace reports.
"""

from __future__ import annotations

from typing import Any

from app.core.config import attach_monorepo_packages

attach_monorepo_packages()

from eaop_platform_core.redaction import (  # noqa: E402
    mask_pii_dict,
    redact_sensitive_text,
    sanitize_url_no_userinfo,
)

_PROMPT_AND_SECRET_KEYS = (
    "prompt",
    "system_prompt",
    "raw_prompt",
    "messages",
    "completion",
    "raw_output",
    "raw_input",
    "access_token",
    "refresh_token",
    "bearer",
    "cookie",
    "set-cookie",
    "x-api-key",
)


def _is_prompt_or_secret_key(key: str) -> bool:
    low = str(key or "").strip().lower()
    return any(tok in low for tok in _PROMPT_AND_SECRET_KEYS)


def sanitize_obs_text(text: str | None, *, max_len: int = 512) -> str:
    """Redact secrets/PII from free text and clamp length."""
    cleaned = redact_sensitive_text(str(text or ""))
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


def sanitize_obs_payload(obj: Any, *, _depth: int = 0) -> Any:
    """Recursively redact raw prompts, tokens, secrets, and PII from dicts/lists."""
    if _depth > 16:
        return "[TRUNCATED]"
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if _is_prompt_or_secret_key(str(k)):
                out[k] = "[REDACTED_PROMPT_OR_TOKEN]"
            else:
                out[k] = sanitize_obs_payload(v, _depth=_depth + 1)
        return mask_pii_dict(out)
    if isinstance(obj, list):
        return [sanitize_obs_payload(item, _depth=_depth + 1) for item in obj]
    if isinstance(obj, tuple):
        return tuple(sanitize_obs_payload(item, _depth=_depth + 1) for item in obj)
    if isinstance(obj, str):
        return redact_sensitive_text(obj)
    return obj


__all__ = [
    "mask_pii_dict",
    "redact_sensitive_text",
    "sanitize_obs_payload",
    "sanitize_obs_text",
    "sanitize_url_no_userinfo",
]
