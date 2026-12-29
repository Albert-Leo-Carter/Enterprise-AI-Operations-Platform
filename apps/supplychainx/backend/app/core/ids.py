"""Identifiers, UTC timestamps, and canonical SHA-256 hashing helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Any
from uuid import UUID, uuid4


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> UUID:
    return uuid4()


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return f"{obj:.6f}"
    if isinstance(obj, UUID):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def canonical_sha256(payload: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hex digest matching EAOP Approval Center snapshot contract."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_json_default).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()
