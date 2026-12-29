"""Structured domain exceptions for EAOP M7 Observability."""

from __future__ import annotations

from enum import StrEnum


class ObsErrorCode(StrEnum):
    UNAUTHORIZED = "EAOP_OBS_UNAUTHORIZED"
    FORBIDDEN = "EAOP_OBS_FORBIDDEN"
    NOT_FOUND = "EAOP_OBS_NOT_FOUND"
    VALIDATION_ERROR = "EAOP_OBS_VALIDATION_ERROR"
    CONFLICT = "EAOP_OBS_CONFLICT"
    SSRF_BLOCKED = "EAOP_OBS_SSRF_BLOCKED"
    REDIS_UNAVAILABLE = "EAOP_OBS_REDIS_UNAVAILABLE"
    UPSTREAM_UNAVAILABLE = "EAOP_OBS_UPSTREAM_UNAVAILABLE"


class ObsError(Exception):
    def __init__(self, message: str, *, code: ObsErrorCode, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class UnauthorizedError(ObsError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, code=ObsErrorCode.UNAUTHORIZED, status_code=401)


class ForbiddenError(ObsError):
    def __init__(self, message: str = "Permission denied") -> None:
        super().__init__(message, code=ObsErrorCode.FORBIDDEN, status_code=403)


class NotFoundError(ObsError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, code=ObsErrorCode.NOT_FOUND, status_code=404)


class ValidationError(ObsError):
    def __init__(self, message: str = "Invalid request", *, code: ObsErrorCode = ObsErrorCode.VALIDATION_ERROR) -> None:
        super().__init__(message, code=code, status_code=422)


class ConflictError(ObsError):
    def __init__(self, message: str = "Resource conflict") -> None:
        super().__init__(message, code=ObsErrorCode.CONFLICT, status_code=409)


class ServiceUnavailableError(ObsError):
    def __init__(
        self,
        message: str = "Dependency temporarily unavailable",
        *,
        code: ObsErrorCode = ObsErrorCode.UPSTREAM_UNAVAILABLE,
    ) -> None:
        super().__init__(message, code=code, status_code=503)
