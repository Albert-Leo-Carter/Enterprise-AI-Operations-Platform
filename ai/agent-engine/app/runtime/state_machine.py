"""Strict 9-state Agent Execution Lifecycle FSM with fencing-token safety."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum

from app.core.errors import AgentErrorCode, ConflictError, InvalidStateTransitionError
from app.models.agent import AgentRun


class AgentRunStatus(StrEnum):
    DRAFT = "DRAFT"
    READY = "READY"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING = "WAITING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


TERMINAL_STATES: frozenset[str] = frozenset(
    {
        AgentRunStatus.SUCCEEDED,
        AgentRunStatus.CANCELLED,
    }
)

# Strictly enumerated legal transitions (forbids arbitrary jumps!)
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    AgentRunStatus.DRAFT: frozenset({AgentRunStatus.READY, AgentRunStatus.CANCELLED}),
    AgentRunStatus.READY: frozenset({AgentRunStatus.QUEUED, AgentRunStatus.RUNNING, AgentRunStatus.CANCELLED}),
    AgentRunStatus.QUEUED: frozenset({AgentRunStatus.RUNNING, AgentRunStatus.CANCELLED, AgentRunStatus.TIMEOUT}),
    AgentRunStatus.RUNNING: frozenset(
        {
            AgentRunStatus.WAITING,
            AgentRunStatus.SUCCEEDED,
            AgentRunStatus.FAILED,
            AgentRunStatus.CANCELLED,
            AgentRunStatus.TIMEOUT,
        }
    ),
    AgentRunStatus.WAITING: frozenset(
        {
            AgentRunStatus.QUEUED,
            AgentRunStatus.RUNNING,
            AgentRunStatus.CANCELLED,
            AgentRunStatus.FAILED,
            AgentRunStatus.TIMEOUT,
        }
    ),
    AgentRunStatus.FAILED: frozenset({AgentRunStatus.QUEUED, AgentRunStatus.RUNNING, AgentRunStatus.CANCELLED}),
    AgentRunStatus.TIMEOUT: frozenset({AgentRunStatus.QUEUED, AgentRunStatus.RUNNING, AgentRunStatus.CANCELLED}),
    AgentRunStatus.SUCCEEDED: frozenset(),  # Strictly terminal!
    AgentRunStatus.CANCELLED: frozenset(),  # Strictly terminal!
}


def validate_transition(current_status: str, target_status: str) -> None:
    cur = current_status.upper()
    tgt = target_status.upper()
    if cur not in ALLOWED_TRANSITIONS or tgt not in ALLOWED_TRANSITIONS:
        raise InvalidStateTransitionError(current_status, target_status)
    if tgt not in ALLOWED_TRANSITIONS[cur]:
        raise InvalidStateTransitionError(cur, tgt)


def transition_run_status(
    run: AgentRun,
    target_status: str | AgentRunStatus,
    *,
    expected_fencing_token: int | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
) -> AgentRun:
    """Apply a verified state transition with optional fencing-token protection against stale workers."""
    if expected_fencing_token is not None and run.fencing_token != expected_fencing_token:
        raise ConflictError(
            f"Stale worker commit rejected (expected fencing_token={expected_fencing_token}, current={run.fencing_token})",
            code=AgentErrorCode.STALE_FENCING_TOKEN,
        )

    tgt = str(target_status).upper()
    validate_transition(run.status, tgt)

    now = datetime.now(timezone.utc)
    run.status = tgt
    run.updated_at = now
    if tgt == AgentRunStatus.RUNNING:
        if run.started_at is None:
            run.started_at = now
        run.completed_at = None
        if error_code is None:
            run.error_code = None
        if error_message is None:
            run.error_message = None
    if tgt == AgentRunStatus.SUCCEEDED:
        if error_code is None:
            run.error_code = None
        if error_message is None:
            run.error_message = None
    if tgt in (
        AgentRunStatus.SUCCEEDED,
        AgentRunStatus.FAILED,
        AgentRunStatus.CANCELLED,
        AgentRunStatus.TIMEOUT,
    ):
        run.completed_at = now
    if error_code is not None:
        run.error_code = error_code
    if error_message is not None:
        run.error_message = error_message[:500]
    return run
