"""Structured domain exception hierarchy for EAOP Data Platform."""

from __future__ import annotations

from typing import Any


class DataErrorCode:
    BAD_REQUEST = "DATA_BAD_REQUEST"
    UNAUTHORIZED = "DATA_UNAUTHORIZED"
    FORBIDDEN = "DATA_FORBIDDEN"
    NOT_FOUND = "DATA_NOT_FOUND"
    CONFLICT = "DATA_CONFLICT"
    SSRF_BLOCKED = "DATA_SSRF_BLOCKED"
    SFTP_HOST_KEY_INVALID = "DATA_SFTP_HOST_KEY_INVALID"
    LINEAGE_CYCLE_DETECTED = "DATA_LINEAGE_CYCLE_DETECTED"
    QUALITY_ENGINE_ERROR = "DATA_QUALITY_ENGINE_ERROR"
    UPSTREAM_UNAVAILABLE = "DATA_UPSTREAM_UNAVAILABLE"
    SERVICE_UNAVAILABLE = "DATA_SERVICE_UNAVAILABLE"
    PAYLOAD_TOO_LARGE = "DATA_PAYLOAD_TOO_LARGE"


class DataPlatformError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = DataErrorCode.BAD_REQUEST,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class BadRequestError(DataPlatformError):
    def __init__(self, message: str, *, code: str = DataErrorCode.BAD_REQUEST, details: dict[str, Any] | None = None):
        super().__init__(message, status_code=400, code=code, details=details)


class UnauthorizedError(DataPlatformError):
    def __init__(self, message: str, *, code: str = DataErrorCode.UNAUTHORIZED):
        super().__init__(message, status_code=401, code=code)


class ForbiddenError(DataPlatformError):
    def __init__(self, message: str, *, code: str = DataErrorCode.FORBIDDEN):
        super().__init__(message, status_code=403, code=code)


class NotFoundError(DataPlatformError):
    def __init__(self, message: str, *, code: str = DataErrorCode.NOT_FOUND):
        super().__init__(message, status_code=404, code=code)


class ConflictError(DataPlatformError):
    def __init__(self, message: str, *, code: str = DataErrorCode.CONFLICT, details: dict[str, Any] | None = None):
        super().__init__(message, status_code=409, code=code, details=details)


class ServiceUnavailableError(DataPlatformError):
    def __init__(self, message: str, *, code: str = DataErrorCode.SERVICE_UNAVAILABLE):
        super().__init__(message, status_code=503, code=code)
