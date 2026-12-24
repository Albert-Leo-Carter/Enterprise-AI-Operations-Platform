"""UUIDv7 and unique Gateway Request ID generators."""

from __future__ import annotations

import os
import time
from uuid import UUID


def generate_uuid7() -> UUID:
    ts_ms = int(time.time() * 1000)
    rand_bytes = os.urandom(10)
    val = (ts_ms & 0xFFFFFFFFFFFF) << 80
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & 0x3FFFFFFFFFFFFFFF
    val |= (0x7 << 76) | (rand_a << 64) | (0x2 << 62) | rand_b
    return UUID(int=val)


def generate_request_id() -> str:
    return f"gwreq-{generate_uuid7().hex[:20]}"
