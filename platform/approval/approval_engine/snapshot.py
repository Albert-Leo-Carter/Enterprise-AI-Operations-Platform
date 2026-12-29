"""Canonical JSON & SHA-256 business snapshot tamper-proof verification."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import hmac
import json
from typing import Any


def _normalize_for_hash(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value.quantize(Decimal("0.000001")), "f")
    if isinstance(value, dict):
        return {str(k): _normalize_for_hash(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_normalize_for_hash(v) for v in value]
    return value


def compute_snapshot_sha256(payload: dict[str, Any]) -> str:
    """Compute deterministic lowercase hex SHA-256 over canonicalized snapshot payload."""
    normalized = _normalize_for_hash(payload)
    canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_snapshot_sha256(
    stored_payload: dict[str, Any],
    stored_sha256: str,
    supplied_sha256: str | None = None,
) -> tuple[bool, str]:
    """Verify both storage integrity (payload vs stored digest) and caller-supplied digest.

    Returns (is_valid, reason).
    """
    recomputed = compute_snapshot_sha256(stored_payload)
    if not hmac.compare_digest(recomputed, (stored_sha256 or "").strip().lower()):
        return False, "Stored approval business snapshot failed SHA-256 integrity check (tampering detected)"
    if supplied_sha256 is not None:
        clean = supplied_sha256.strip().lower()
        if not hmac.compare_digest(recomputed, clean):
            return False, "Supplied snapshot_sha256 does not match the frozen approval business snapshot"
    return True, "ok"
