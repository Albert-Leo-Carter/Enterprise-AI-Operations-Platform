"""Structured error hierarchy for EAOP IndustrialX (`INDX_*` error codes)."""

from __future__ import annotations

from typing import Any


class INDXErrorCode:
    BAD_REQUEST = "INDX_BAD_REQUEST"
    CURRENCY_MISMATCH = "INDX_CURRENCY_MISMATCH"
    UNAUTHORIZED = "INDX_UNAUTHORIZED"
    FORBIDDEN = "INDX_FORBIDDEN"
    SOD_VIOLATION = "INDX_SOD_VIOLATION"
    NOT_FOUND = "INDX_NOT_FOUND"
    CONFLICT = "INDX_CONFLICT"
    IDEMPOTENCY_CONFLICT = "INDX_IDEMPOTENCY_CONFLICT"
    INVALID_STATE_TRANSITION = "INDX_INVALID_STATE_TRANSITION"
    EQUIPMENT_DECOMMISSIONED = "INDX_EQUIPMENT_DECOMMISSIONED"
    COMPLETION_RECEIPT_REQUIRED = "INDX_COMPLETION_RECEIPT_REQUIRED"
    COMPLETION_RECEIPT_MISMATCH = "INDX_COMPLETION_RECEIPT_MISMATCH"
    SNAPSHOT_MISMATCH = "INDX_SNAPSHOT_MISMATCH"
    SSRF_BLOCKED = "INDX_SSRF_BLOCKED"
    PAYLOAD_TOO_LARGE = "INDX_PAYLOAD_TOO_LARGE"
    SERVICE_UNAVAILABLE = "INDX_SERVICE_UNAVAILABLE"
    UPSTREAM_UNAVAILABLE = "INDX_UPSTREAM_UNAVAILABLE"


class INDXError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = INDXErrorCode.BAD_REQUEST,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class BadRequestError(INDXError):
    def __init__(
        self, message: str, *, code: str = INDXErrorCode.BAD_REQUEST, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=400, code=code, details=details)


class UnauthorizedError(INDXError):
    def __init__(self, message: str = "Unauthorized", *, code: str = INDXErrorCode.UNAUTHORIZED) -> None:
        super().__init__(message, status_code=401, code=code)


class ForbiddenError(INDXError):
    def __init__(
        self, message: str = "Forbidden", *, code: str = INDXErrorCode.FORBIDDEN, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=403, code=code, details=details)


class NotFoundError(INDXError):
    def __init__(self, message: str = "Resource not found", *, code: str = INDXErrorCode.NOT_FOUND) -> None:
        super().__init__(message, status_code=404, code=code)


class ConflictError(INDXError):
    def __init__(
        self, message: str, *, code: str = INDXErrorCode.CONFLICT, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=409, code=code, details=details)


class ServiceUnavailableError(INDXError):
    def __init__(
        self,
        message: str = "Service temporarily unavailable",
        *,
        code: str = INDXErrorCode.SERVICE_UNAVAILABLE,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, status_code=503, code=code, details=details)
