"""Identifier & timestamp utilities."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4


def new_uuid() -> UUID:
    return uuid4()


def new_trace_id() -> str:
    return f"trc_{uuid4().hex[:24]}"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
