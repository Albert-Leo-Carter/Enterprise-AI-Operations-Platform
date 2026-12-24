"""Unified Model Gateway error taxonomy distinguishing retryable vs non-retryable faults."""

from __future__ import annotations

from enum import StrEnum


class GatewayErrorCategory(StrEnum):
    RETRYABLE_TRANSIENT = "RETRYABLE_TRANSIENT"  # 429 upstream / 502 / 503 / 504 / connect error
    TIMEOUT_ERROR = "TIMEOUT_ERROR"  # Connect vs read timeout (strict duplicate-billing guard)
    AUTH_ERROR = "AUTH_ERROR"  # 401 / 403 upstream provider key invalid (no same-provider retry)
    QUOTA_ERROR = "QUOTA_ERROR"  # Upstream provider quota/billing exhausted (failover only)
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"  # 404 / circuit open / disabled (failover candidate)
    INVALID_REQUEST_ERROR = "INVALID_REQUEST_ERROR"  # 400 / 422 caller mistake (NEVER retry or failover)
    CAPABILITY_UNSUPPORTED = "CAPABILITY_UNSUPPORTED"  # Model lacks requested capability
    RATE_LIMITED = "RATE_LIMITED"  # Gateway Redis RPM/TPM/concurrency exceeded
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"  # Request size exceeds limit
    UNAUTHORIZED = "UNAUTHORIZED"  # IAM JWT invalid or revoked
    FORBIDDEN = "FORBIDDEN"  # IAM permission or tenant isolation violation
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    STREAM_CANCELLED = "STREAM_CANCELLED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class GatewayError(Exception):
    def __init__(
        self,
        message: str,
        *,
        category: GatewayErrorCategory = GatewayErrorCategory.INTERNAL_ERROR,
        status_code: int = 500,
        retryable_same_model: bool = False,
        allow_failover: bool = False,
        upstream_status: int | None = None,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.category = category
        self.status_code = status_code
        self.retryable_same_model = retryable_same_model
        self.allow_failover = allow_failover
        self.upstream_status = upstream_status
        self.retry_after_seconds = retry_after_seconds


class UnauthorizedError(GatewayError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__(message, category=GatewayErrorCategory.UNAUTHORIZED, status_code=401)


class ForbiddenError(GatewayError):
    def __init__(self, message: str = "Permission denied") -> None:
        super().__init__(message, category=GatewayErrorCategory.FORBIDDEN, status_code=403)


class NotFoundError(GatewayError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, category=GatewayErrorCategory.NOT_FOUND, status_code=404)


class ConflictError(GatewayError):
    def __init__(self, message: str = "Resource conflict") -> None:
        super().__init__(message, category=GatewayErrorCategory.CONFLICT, status_code=409)


class ValidationGatewayError(GatewayError):
    def __init__(self, message: str) -> None:
        super().__init__(message, category=GatewayErrorCategory.INVALID_REQUEST_ERROR, status_code=400)


class RateLimitExceededError(GatewayError):
    def __init__(self, message: str, *, retry_after_seconds: int = 60) -> None:
        super().__init__(
            message,
            category=GatewayErrorCategory.RATE_LIMITED,
            status_code=429,
            retry_after_seconds=retry_after_seconds,
        )
