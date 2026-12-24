"""Time-ordered UUIDv7 and structured trace/run/checkpoint identifiers."""

from __future__ import annotations

import os
import time
from uuid import UUID


def generate_uuid7() -> UUID:
    ts_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    rand_bytes = os.urandom(10)
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & ((1 << 62) - 1)
    val = (ts_ms << 80) | (0x7 << 76) | (rand_a << 64) | (0x2 << 62) | rand_b
    return UUID(int=val)


def generate_trace_id() -> str:
    return f"agtr-{generate_uuid7().hex[:16]}"


def generate_checkpoint_id() -> str:
    return f"chk-{generate_uuid7().hex[:20]}"
