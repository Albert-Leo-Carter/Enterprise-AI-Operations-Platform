"""Standardized error hierarchy and codes for EAOP Workflow & Approval service."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class WFErrorCode(StrEnum):
    UNAUTHORIZED = "EAOP_WF_UNAUTHORIZED"
    FORBIDDEN = "EAOP_WF_FORBIDDEN"
    NOT_FOUND = "EAOP_WF_NOT_FOUND"
    CONFLICT = "EAOP_WF_CONFLICT"
    VALIDATION_ERROR = "EAOP_WF_VALIDATION_ERROR"
    INVALID_STATE_TRANSITION = "EAOP_WF_INVALID_STATE_TRANSITION"
    CONCURRENCY_LIMIT_EXCEEDED = "EAOP_WF_CONCURRENCY_LIMIT_EXCEEDED"
    FENCING_TOKEN_STALE = "EAOP_WF_FENCING_TOKEN_STALE"
    SOD_VIOLATION = "EAOP_WF_SOD_VIOLATION"
    SNAPSHOT_TAMPERED = "EAOP_WF_SNAPSHOT_TAMPERED"
    DELEGATION_PRIVILEGE_ESCALATION = "EAOP_WF_DELEGATION_PRIVILEGE_ESCALATION"
    SSRF_BLOCKED = "EAOP_WF_SSRF_BLOCKED"
    UPSTREAM_UNAVAILABLE = "EAOP_WF_UPSTREAM_UNAVAILABLE"
    PAYLOAD_TOO_LARGE = "EAOP_WF_PAYLOAD_TOO_LARGE"


class WFError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: WFErrorCode = WFErrorCode.VALIDATION_ERROR,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class UnauthorizedError(WFError):
    def __init__(self, message: str = "Unauthorized") -> None:
        super().__init__(message, code=WFErrorCode.UNAUTHORIZED, status_code=401)


class ForbiddenError(WFError):
    def __init__(self, message: str = "Forbidden", *, code: WFErrorCode = WFErrorCode.FORBIDDEN) -> None:
        super().__init__(message, code=code, status_code=403)


class NotFoundError(WFError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, code=WFErrorCode.NOT_FOUND, status_code=404)


class ConflictError(WFError):
    def __init__(self, message: str = "Conflict", *, code: WFErrorCode = WFErrorCode.CONFLICT) -> None:
        super().__init__(message, code=code, status_code=409)


class ValidationError(WFError):
    def __init__(self, message: str = "Validation error", *, code: WFErrorCode = WFErrorCode.VALIDATION_ERROR) -> None:
        super().__init__(message, code=code, status_code=422)


class ServiceUnavailableError(WFError):
    def __init__(
        self,
        message: str = "Service temporarily unavailable",
        *,
        code: WFErrorCode = WFErrorCode.UPSTREAM_UNAVAILABLE,
    ) -> None:
        super().__init__(message, code=code, status_code=503)
