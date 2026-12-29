"""Field-level data masking engine reusing `eaop_platform_core.redaction`."""

from __future__ import annotations

import hashlib
from typing import Any

from app.core.config import attach_monorepo_packages

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict, redact_sensitive_text  # noqa: E402


def apply_field_mask(value: Any, strategy: str) -> Any:
    if value is None:
        return None
    strat = (strategy or "REDACT_PII").upper()
    s_val = str(value)
    if strat == "FULL_MASK":
        return "******"
    if strat == "PARTIAL_MASK":
        if len(s_val) <= 4:
            return "*" * len(s_val)
        return f"{s_val[:2]}{'*' * (len(s_val) - 4)}{s_val[-2:]}"
    if strat == "HASH_SHA256":
        return f"sha256:{hashlib.sha256(s_val.encode('utf-8')).hexdigest()[:16]}"
    # Default: REDACT_PII via shared/platform_core
    redacted = redact_sensitive_text(s_val)
    return redacted if redacted != s_val else "[REDACTED]"


def apply_masking_rules_to_record(
    record: dict[str, Any],
    *,
    field_strategies: dict[str, str],
    caller_roles: tuple[str, ...] = (),
    rule_exempt_roles: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Apply explicit field masking rules plus group-wide `eaop_platform_core.redaction`."""
    exempt_map = rule_exempt_roles or {}
    caller_role_set = set(caller_roles)
    out: dict[str, Any] = {}

    for key, val in record.items():
        low_key = key.lower()
        strategy = field_strategies.get(low_key)
        if strategy is not None:
            exempt = set(exempt_map.get(low_key, []))
            if caller_role_set & exempt:
                out[key] = val
            else:
                out[key] = apply_field_mask(val, strategy)
        else:
            # Always run baseline `eaop_platform_core.redaction` to catch unconfigured PII/secrets
            if isinstance(val, (dict, list)):
                out[key] = mask_pii_dict(val)
            elif isinstance(val, str):
                out[key] = redact_sensitive_text(val)
            else:
                out[key] = val
    return out
