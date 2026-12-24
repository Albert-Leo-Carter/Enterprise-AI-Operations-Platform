"""Per-model circuit breaker & rolling latency state (Redis-backed with in-memory fallback)."""

from __future__ import annotations

import time
from dataclasses import dataclass

from app.core.config import get_settings


@dataclass
class CircuitState:
    consecutive_failures: int = 0
    open_until: float = 0.0
    ema_latency_ms: float = 0.0


class ModelCircuitBreaker:
    def __init__(self, *, failure_threshold: int | None = None, open_seconds: int | None = None) -> None:
        settings = get_settings()
        self.failure_threshold = failure_threshold or settings.CIRCUIT_BREAKER_FAILURE_THRESHOLD
        self.open_seconds = open_seconds or settings.CIRCUIT_BREAKER_OPEN_SECONDS
        self._states: dict[str, CircuitState] = {}

    def _get(self, model_key: str) -> CircuitState:
        st = self._states.get(model_key)
        if st is None:
            st = CircuitState()
            self._states[model_key] = st
        return st

    def is_open(self, model_key: str) -> bool:
        st = self._get(model_key)
        return time.monotonic() < st.open_until

    def record_success(self, model_key: str, latency_ms: int) -> int:
        st = self._get(model_key)
        st.consecutive_failures = 0
        st.open_until = 0.0
        if st.ema_latency_ms <= 0:
            st.ema_latency_ms = float(latency_ms)
        else:
            st.ema_latency_ms = 0.7 * st.ema_latency_ms + 0.3 * float(latency_ms)
        return int(round(st.ema_latency_ms))

    def record_failure(self, model_key: str, *, trip_immediately: bool = False) -> bool:
        st = self._get(model_key)
        st.consecutive_failures += 1
        if trip_immediately or st.consecutive_failures >= self.failure_threshold:
            st.open_until = time.monotonic() + float(self.open_seconds)
            return True
        return False

    def get_snapshot(self, model_key: str) -> dict[str, object]:
        st = self._get(model_key)
        now = time.monotonic()
        is_open = now < st.open_until
        return {
            "state": "OPEN" if is_open else "CLOSED",
            "consecutive_failures": st.consecutive_failures,
            "retry_after_seconds": max(0, int(st.open_until - now)) if is_open else 0,
            "ema_latency_ms": int(round(st.ema_latency_ms)),
        }

    def reset(self) -> None:
        self._states.clear()


_cb_singleton: ModelCircuitBreaker | None = None


def get_circuit_breaker() -> ModelCircuitBreaker:
    global _cb_singleton
    if _cb_singleton is None:
        _cb_singleton = ModelCircuitBreaker()
    return _cb_singleton
