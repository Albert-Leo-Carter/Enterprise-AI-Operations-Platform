"""Identifier and UTC timestamp helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4


def new_uuid() -> UUID:
    return uuid4()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
