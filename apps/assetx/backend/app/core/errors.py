"""Structured error hierarchy for EAOP AssetX (`ASSETX_*` error codes)."""

from __future__ import annotations

from typing import Any


class AssetXErrorCode:
    BAD_REQUEST = "ASSETX_BAD_REQUEST"
    CURRENCY_MISMATCH = "ASSETX_CURRENCY_MISMATCH"
    UNAUTHORIZED = "ASSETX_UNAUTHORIZED"
    FORBIDDEN = "ASSETX_FORBIDDEN"
    SOD_VIOLATION = "ASSETX_SOD_VIOLATION"
    NOT_FOUND = "ASSETX_NOT_FOUND"
    CONFLICT = "ASSETX_CONFLICT"
    IDEMPOTENCY_CONFLICT = "ASSETX_IDEMPOTENCY_CONFLICT"
    INVALID_STATE_TRANSITION = "ASSETX_INVALID_STATE_TRANSITION"
    ASSET_DISPOSED = "ASSETX_ASSET_DISPOSED"
    HANDOVER_RECEIPT_REQUIRED = "ASSETX_HANDOVER_RECEIPT_REQUIRED"
    HANDOVER_RECEIPT_MISMATCH = "ASSETX_HANDOVER_RECEIPT_MISMATCH"
    SNAPSHOT_MISMATCH = "ASSETX_SNAPSHOT_MISMATCH"
    SSRF_BLOCKED = "ASSETX_SSRF_BLOCKED"
    PAYLOAD_TOO_LARGE = "ASSETX_PAYLOAD_TOO_LARGE"
    SERVICE_UNAVAILABLE = "ASSETX_SERVICE_UNAVAILABLE"
    UPSTREAM_UNAVAILABLE = "ASSETX_UPSTREAM_UNAVAILABLE"


class AssetXError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = AssetXErrorCode.BAD_REQUEST,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class BadRequestError(AssetXError):
    def __init__(
        self, message: str, *, code: str = AssetXErrorCode.BAD_REQUEST, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=400, code=code, details=details)


class UnauthorizedError(AssetXError):
    def __init__(self, message: str = "Unauthorized", *, code: str = AssetXErrorCode.UNAUTHORIZED) -> None:
        super().__init__(message, status_code=401, code=code)


class ForbiddenError(AssetXError):
    def __init__(
        self, message: str = "Forbidden", *, code: str = AssetXErrorCode.FORBIDDEN, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=403, code=code, details=details)


class NotFoundError(AssetXError):
    def __init__(self, message: str = "Resource not found", *, code: str = AssetXErrorCode.NOT_FOUND) -> None:
        super().__init__(message, status_code=404, code=code)


class ConflictError(AssetXError):
    def __init__(
        self, message: str, *, code: str = AssetXErrorCode.CONFLICT, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message, status_code=409, code=code, details=details)


class ServiceUnavailableError(AssetXError):
    def __init__(
        self,
        message: str = "Service temporarily unavailable",
        *,
        code: str = AssetXErrorCode.SERVICE_UNAVAILABLE,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, status_code=503, code=code, details=details)
