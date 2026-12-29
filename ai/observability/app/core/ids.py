"""Identifier and UTC timestamp utilities for EAOP M7 Observability."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> UUID:
    return uuid4()


def new_trace_id() -> str:
    return f"trc_{uuid4().hex[:24]}"


def new_span_id() -> str:
    return f"spn_{uuid4().hex[:16]}"
