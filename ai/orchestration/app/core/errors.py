"""Typed error hierarchy for EAOP Multi-Agent Orchestration (M5)."""

from __future__ import annotations

from enum import StrEnum


class OrchErrorCode(StrEnum):
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    CONCURRENCY_LIMIT_EXCEEDED = "CONCURRENCY_LIMIT_EXCEEDED"
    STALE_FENCING_TOKEN = "STALE_FENCING_TOKEN"
    SOD_VIOLATION = "SOD_VIOLATION"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    HQ_READONLY_VIOLATION = "HQ_READONLY_VIOLATION"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    CURRENCY_MISMATCH = "CURRENCY_MISMATCH"
    A2A_POLICY_VIOLATION = "A2A_POLICY_VIOLATION"
    HANDOFF_LIMIT_EXCEEDED = "HANDOFF_LIMIT_EXCEEDED"
    REPLAN_LIMIT_EXCEEDED = "REPLAN_LIMIT_EXCEEDED"
    RUN_TIMEOUT = "RUN_TIMEOUT"
    RUN_CANCELLED = "RUN_CANCELLED"
    SSRF_BLOCKED = "SSRF_BLOCKED"
    MODEL_GATEWAY_ERROR = "MODEL_GATEWAY_ERROR"
    AGENT_ENGINE_ERROR = "AGENT_ENGINE_ERROR"
    UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"


class OrchError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: OrchErrorCode | str = OrchErrorCode.VALIDATION_ERROR,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = str(code)
        self.status_code = status_code


class UnauthorizedError(OrchError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, code=OrchErrorCode.UNAUTHORIZED, status_code=401)


class ForbiddenError(OrchError):
    def __init__(self, message: str = "Permission denied", *, code: OrchErrorCode = OrchErrorCode.FORBIDDEN) -> None:
        super().__init__(message, code=code, status_code=403)


class NotFoundError(OrchError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, code=OrchErrorCode.NOT_FOUND, status_code=404)


class ConflictError(OrchError):
    def __init__(self, message: str = "Resource conflict", *, code: OrchErrorCode = OrchErrorCode.CONFLICT) -> None:
        super().__init__(message, code=code, status_code=409)


class ValidationError(OrchError):
    def __init__(self, message: str = "Invalid request", *, code: OrchErrorCode = OrchErrorCode.VALIDATION_ERROR) -> None:
        super().__init__(message, code=code, status_code=422)


class BudgetExceededError(OrchError):
    def __init__(self, message: str = "Orchestration budget limit exceeded") -> None:
        super().__init__(message, code=OrchErrorCode.BUDGET_EXCEEDED, status_code=402)
