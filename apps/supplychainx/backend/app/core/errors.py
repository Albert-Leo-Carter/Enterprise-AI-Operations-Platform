"""Structured domain exception hierarchy for EAOP SupplyChainX."""

from __future__ import annotations

from typing import Any


class SCXErrorCode:
    BAD_REQUEST = "SCX_BAD_REQUEST"
    UNAUTHORIZED = "SCX_UNAUTHORIZED"
    FORBIDDEN = "SCX_FORBIDDEN"
    NOT_FOUND = "SCX_NOT_FOUND"
    CONFLICT = "SCX_CONFLICT"
    CURRENCY_MISMATCH = "SCX_CURRENCY_MISMATCH"
    SUPPLIER_BLOCKED = "SCX_SUPPLIER_BLOCKED"
    INVALID_STATE_TRANSITION = "SCX_INVALID_STATE_TRANSITION"
    IDEMPOTENCY_CONFLICT = "SCX_IDEMPOTENCY_CONFLICT"
    SOD_VIOLATION = "SCX_SOD_VIOLATION"
    SNAPSHOT_MISMATCH = "SCX_SNAPSHOT_MISMATCH"
    THREE_WAY_MATCH_FAILED = "SCX_THREE_WAY_MATCH_FAILED"
    INSUFFICIENT_INVENTORY = "SCX_INSUFFICIENT_INVENTORY"
    SSRF_BLOCKED = "SCX_SSRF_BLOCKED"
    UPSTREAM_UNAVAILABLE = "SCX_UPSTREAM_UNAVAILABLE"
    SERVICE_UNAVAILABLE = "SCX_SERVICE_UNAVAILABLE"
    PAYLOAD_TOO_LARGE = "SCX_PAYLOAD_TOO_LARGE"


class SCXError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = SCXErrorCode.BAD_REQUEST,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class BadRequestError(SCXError):
    def __init__(self, message: str, *, code: str = SCXErrorCode.BAD_REQUEST, details: dict[str, Any] | None = None):
        super().__init__(message, status_code=400, code=code, details=details)


class UnauthorizedError(SCXError):
    def __init__(self, message: str, *, code: str = SCXErrorCode.UNAUTHORIZED):
        super().__init__(message, status_code=401, code=code)


class ForbiddenError(SCXError):
    def __init__(self, message: str, *, code: str = SCXErrorCode.FORBIDDEN, details: dict[str, Any] | None = None):
        super().__init__(message, status_code=403, code=code, details=details)


class NotFoundError(SCXError):
    def __init__(self, message: str, *, code: str = SCXErrorCode.NOT_FOUND):
        super().__init__(message, status_code=404, code=code)


class ConflictError(SCXError):
    def __init__(self, message: str, *, code: str = SCXErrorCode.CONFLICT, details: dict[str, Any] | None = None):
        super().__init__(message, status_code=409, code=code, details=details)


class ServiceUnavailableError(SCXError):
    def __init__(self, message: str, *, code: str = SCXErrorCode.SERVICE_UNAVAILABLE):
        super().__init__(message, status_code=503, code=code)
