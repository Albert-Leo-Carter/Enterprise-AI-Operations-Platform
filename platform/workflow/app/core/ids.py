"""Deterministic ID, trace_id, and UTC timestamp helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> UUID:
    return uuid4()


def new_trace_id() -> str:
    return f"wftr-{uuid4().hex[:24]}"
