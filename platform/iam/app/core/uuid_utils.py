"""Time-ordered UUIDv7 generator (RFC 9562) for PostgreSQL B-Tree index locality."""

from __future__ import annotations

import os
import time
import uuid


def generate_uuid7() -> uuid.UUID:
    unix_ts_ms = int(time.time() * 1000) & 0xFFFFFFFFFFFF
    rand_bytes = os.urandom(10)

    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & 0x3FFFFFFFFFFFFFFF

    value = (unix_ts_ms << 80) | (0x7 << 76) | (rand_a << 64) | (0x2 << 62) | rand_b
    return uuid.UUID(int=value)
