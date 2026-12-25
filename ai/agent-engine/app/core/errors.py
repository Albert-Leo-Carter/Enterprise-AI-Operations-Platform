"""Canonical Agent Engine error taxonomy and HTTP exception hierarchy."""

from __future__ import annotations

from enum import StrEnum


class AgentErrorCode(StrEnum):
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    SOD_VIOLATION = "SOD_VIOLATION"
    TOOL_PERMISSION_DENIED = "TOOL_PERMISSION_DENIED"
    TOOL_VALIDATION_ERROR = "TOOL_VALIDATION_ERROR"
    TOOL_TIMEOUT = "TOOL_TIMEOUT"
    TOOL_EXECUTION_ERROR = "TOOL_EXECUTION_ERROR"
    MODEL_GATEWAY_ERROR = "MODEL_GATEWAY_ERROR"
    CONCURRENCY_LIMIT_EXCEEDED = "CONCURRENCY_LIMIT_EXCEEDED"
    STALE_FENCING_TOKEN = "STALE_FENCING_TOKEN"
    RUN_TIMEOUT = "RUN_TIMEOUT"
    RUN_CANCELLED = "RUN_CANCELLED"
    CHECKPOINT_NOT_FOUND = "CHECKPOINT_NOT_FOUND"
    SSRF_BLOCKED = "SSRF_BLOCKED"
    UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class AgentEngineError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: AgentErrorCode = AgentErrorCode.INTERNAL_ERROR,
        status_code: int = 500,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class UnauthorizedError(AgentEngineError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, code=AgentErrorCode.UNAUTHORIZED, status_code=401)


class ForbiddenError(AgentEngineError):
    def __init__(self, message: str = "Permission denied", *, code: AgentErrorCode = AgentErrorCode.FORBIDDEN) -> None:
        super().__init__(message, code=code, status_code=403)


class NotFoundError(AgentEngineError):
    def __init__(self, message: str = "Resource not found", *, code: AgentErrorCode = AgentErrorCode.NOT_FOUND) -> None:
        super().__init__(message, code=code, status_code=404)


class ConflictError(AgentEngineError):
    def __init__(self, message: str, *, code: AgentErrorCode = AgentErrorCode.CONFLICT) -> None:
        super().__init__(message, code=code, status_code=409)


class ValidationAgentError(AgentEngineError):
    def __init__(self, message: str, *, code: AgentErrorCode = AgentErrorCode.VALIDATION_ERROR) -> None:
        super().__init__(message, code=code, status_code=400)


class InvalidStateTransitionError(ConflictError):
    def __init__(self, current_status: str, target_status: str) -> None:
        super().__init__(
            f"Illegal AgentRun state transition: '{current_status}' -> '{target_status}'",
            code=AgentErrorCode.INVALID_STATE_TRANSITION,
        )


class SoDViolationError(ConflictError):
    def __init__(self, message: str = "Separation of Duties violation: requester cannot approve own action") -> None:
        super().__init__(message, code=AgentErrorCode.SOD_VIOLATION)
