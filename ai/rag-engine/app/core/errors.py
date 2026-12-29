"""Structured error hierarchy for EAOP M6 RAG, Memory & Tool Registry."""

from __future__ import annotations

from enum import StrEnum


class RagMemoryErrorCode(StrEnum):
    UNAUTHORIZED = "EAOP_M6_UNAUTHORIZED"
    FORBIDDEN = "EAOP_M6_FORBIDDEN"
    NOT_FOUND = "EAOP_M6_NOT_FOUND"
    CONFLICT = "EAOP_M6_CONFLICT"
    VALIDATION_ERROR = "EAOP_M6_VALIDATION_ERROR"
    SSRF_BLOCKED = "EAOP_M6_SSRF_BLOCKED"
    RATE_LIMITED = "EAOP_M6_RATE_LIMITED"
    UPSTREAM_UNAVAILABLE = "EAOP_M6_UPSTREAM_UNAVAILABLE"
    REDIS_UNAVAILABLE = "EAOP_M6_REDIS_UNAVAILABLE"


class RagMemoryError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: RagMemoryErrorCode = RagMemoryErrorCode.VALIDATION_ERROR,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class UnauthorizedError(RagMemoryError):
    def __init__(self, message: str = "Unauthorized") -> None:
        super().__init__(message, code=RagMemoryErrorCode.UNAUTHORIZED, status_code=401)


class ForbiddenError(RagMemoryError):
    def __init__(self, message: str = "Forbidden") -> None:
        super().__init__(message, code=RagMemoryErrorCode.FORBIDDEN, status_code=403)


class NotFoundError(RagMemoryError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, code=RagMemoryErrorCode.NOT_FOUND, status_code=404)


class ConflictError(RagMemoryError):
    def __init__(self, message: str = "Resource conflict") -> None:
        super().__init__(message, code=RagMemoryErrorCode.CONFLICT, status_code=409)


class ValidationError(RagMemoryError):
    def __init__(self, message: str = "Invalid request") -> None:
        super().__init__(message, code=RagMemoryErrorCode.VALIDATION_ERROR, status_code=422)


class SSRFViolationError(RagMemoryError):
    def __init__(self, message: str = "Target endpoint blocked by SSRF policy") -> None:
        super().__init__(message, code=RagMemoryErrorCode.SSRF_BLOCKED, status_code=403)


class RateLimitError(RagMemoryError):
    def __init__(self, message: str = "Rate limit exceeded") -> None:
        super().__init__(message, code=RagMemoryErrorCode.RATE_LIMITED, status_code=429)


class ServiceUnavailableError(RagMemoryError):
    def __init__(
        self,
        message: str = "Service dependency temporarily unavailable",
        *,
        code: RagMemoryErrorCode = RagMemoryErrorCode.UPSTREAM_UNAVAILABLE,
    ) -> None:
        super().__init__(message, code=code, status_code=503)
