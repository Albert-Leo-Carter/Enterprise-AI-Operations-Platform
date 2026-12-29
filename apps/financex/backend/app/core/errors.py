"""Structured error hierarchy for EAOP FinanceX (`FINX_*` error codes)."""

from __future__ import annotations

from typing import Any


class FINXErrorCode:
    BAD_REQUEST = "FINX_BAD_REQUEST"
    CURRENCY_MISMATCH = "FINX_CURRENCY_MISMATCH"
    UNAUTHORIZED = "FINX_UNAUTHORIZED"
    FORBIDDEN = "FINX_FORBIDDEN"
    SOD_VIOLATION = "FINX_SOD_VIOLATION"
    NOT_FOUND = "FINX_NOT_FOUND"
    CONFLICT = "FINX_CONFLICT"
    IDEMPOTENCY_CONFLICT = "FINX_IDEMPOTENCY_CONFLICT"
    INVALID_STATE_TRANSITION = "FINX_INVALID_STATE_TRANSITION"
    CREDIT_LINE_BLOCKED = "FINX_CREDIT_LINE_BLOCKED"
    CREDIT_LIMIT_EXCEEDED = "FINX_CREDIT_LIMIT_EXCEEDED"
    RECEIPT_REQUIRED = "FINX_RECEIPT_REQUIRED"
    RECEIPT_MISMATCH = "FINX_RECEIPT_MISMATCH"
    SNAPSHOT_MISMATCH = "FINX_SNAPSHOT_MISMATCH"
    SSRF_BLOCKED = "FINX_SSRF_BLOCKED"
    PAYLOAD_TOO_LARGE = "FINX_PAYLOAD_TOO_LARGE"
    SERVICE_UNAVAILABLE = "FINX_SERVICE_UNAVAILABLE"
    UPSTREAM_UNAVAILABLE = "FINX_UPSTREAM_UNAVAILABLE"


class FINXError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = FINXErrorCode.BAD_REQUEST,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class BadRequestError(FINXError):
    def __init__(
        self, message: str, *, code: str = FINXErrorCode.BAD_REQUEST, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=400, code=code, details=details)


class UnauthorizedError(FINXError):
    def __init__(self, message: str = "Unauthorized", *, code: str = FINXErrorCode.UNAUTHORIZED) -> None:
        super().__init__(message, status_code=401, code=code)


class ForbiddenError(FINXError):
    def __init__(
        self, message: str = "Forbidden", *, code: str = FINXErrorCode.FORBIDDEN, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=403, code=code, details=details)


class NotFoundError(FINXError):
    def __init__(self, message: str = "Resource not found", *, code: str = FINXErrorCode.NOT_FOUND) -> None:
        super().__init__(message, status_code=404, code=code)


class ConflictError(FINXError):
    def __init__(
        self, message: str, *, code: str = FINXErrorCode.CONFLICT, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=409, code=code, details=details)


class ServiceUnavailableError(FINXError):
    def __init__(
        self,
        message: str = "Service temporarily unavailable",
        *,
        code: str = FINXErrorCode.SERVICE_UNAVAILABLE,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, status_code=503, code=code, details=details)
