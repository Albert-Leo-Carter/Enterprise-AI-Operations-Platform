"""Domain exceptions mapped cleanly to standardized EAOP API error codes."""

from __future__ import annotations

from typing import Any


class IAMError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        detail: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.detail = detail or {}


class UnauthorizedError(IAMError):
    def __init__(self, message: str = "Authentication required", code: str = "UNAUTHORIZED_401") -> None:
        super().__init__(code=code, message=message, status_code=401)


class ForbiddenError(IAMError):
    def __init__(self, message: str = "Permission denied", code: str = "FORBIDDEN_403") -> None:
        super().__init__(code=code, message=message, status_code=403)


class NotFoundError(IAMError):
    def __init__(self, message: str = "Resource not found", code: str = "NOT_FOUND_404") -> None:
        super().__init__(code=code, message=message, status_code=404)


class ConflictError(IAMError):
    def __init__(self, message: str = "Resource conflict", code: str = "CONFLICT_409") -> None:
        super().__init__(code=code, message=message, status_code=409)


class SodViolationError(IAMError):
    def __init__(self, message: str = "Separation of duties constraint violated") -> None:
        super().__init__(code="SOD_VIOLATION_409", message=message, status_code=409)


class ValidationError(IAMError):
    def __init__(self, message: str = "Validation failed", code: str = "VALIDATION_422") -> None:
        super().__init__(code=code, message=message, status_code=422)


class AccountLockedError(IAMError):
    def __init__(self, message: str = "Account is temporarily locked due to repeated failures") -> None:
        super().__init__(code="ACCOUNT_LOCKED_423", message=message, status_code=423)


class RateLimitError(IAMError):
    def __init__(self, message: str = "Too many attempts; please try again later") -> None:
        super().__init__(code="RATE_LIMIT_429", message=message, status_code=429)


class ServiceUnavailableError(IAMError):
    def __init__(
        self,
        message: str = "Security state store unavailable",
        code: str = "REVOCATION_STORE_UNAVAILABLE_503",
    ) -> None:
        super().__init__(code=code, message=message, status_code=503)
