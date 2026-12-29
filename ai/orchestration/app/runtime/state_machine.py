"""Strict 9-state FSM for EAOP Multi-Agent Orchestration runs."""

from __future__ import annotations

from enum import StrEnum

from app.core.errors import ConflictError, OrchErrorCode


class OrchRunStatus(StrEnum):
    DRAFT = "DRAFT"
    READY = "READY"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING = "WAITING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


TERMINAL_STATUSES: frozenset[str] = frozenset(
    {
        OrchRunStatus.SUCCEEDED.value,
        OrchRunStatus.FAILED.value,
        OrchRunStatus.CANCELLED.value,
        OrchRunStatus.TIMEOUT.value,
    }
)

_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    OrchRunStatus.DRAFT.value: frozenset({OrchRunStatus.READY.value, OrchRunStatus.QUEUED.value, OrchRunStatus.CANCELLED.value}),
    OrchRunStatus.READY.value: frozenset({OrchRunStatus.QUEUED.value, OrchRunStatus.RUNNING.value, OrchRunStatus.CANCELLED.value}),
    OrchRunStatus.QUEUED.value: frozenset({OrchRunStatus.RUNNING.value, OrchRunStatus.CANCELLED.value, OrchRunStatus.FAILED.value}),
    OrchRunStatus.RUNNING.value: frozenset(
        {
            OrchRunStatus.WAITING.value,
            OrchRunStatus.SUCCEEDED.value,
            OrchRunStatus.FAILED.value,
            OrchRunStatus.CANCELLED.value,
            OrchRunStatus.TIMEOUT.value,
            OrchRunStatus.QUEUED.value,  # stale lease recovery
        }
    ),
    OrchRunStatus.WAITING.value: frozenset(
        {
            OrchRunStatus.QUEUED.value,
            OrchRunStatus.RUNNING.value,
            OrchRunStatus.CANCELLED.value,
            OrchRunStatus.FAILED.value,
            OrchRunStatus.TIMEOUT.value,
        }
    ),
    OrchRunStatus.SUCCEEDED.value: frozenset(),
    OrchRunStatus.FAILED.value: frozenset(),
    OrchRunStatus.CANCELLED.value: frozenset(),
    OrchRunStatus.TIMEOUT.value: frozenset(),
}


def assert_valid_transition(current: str, target: str) -> None:
    if current == target:
        return
    allowed = _ALLOWED_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise ConflictError(
            f"Invalid orchestration state transition: {current} -> {target}",
            code=OrchErrorCode.INVALID_STATE_TRANSITION,
        )
