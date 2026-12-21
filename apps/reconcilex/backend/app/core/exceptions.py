from __future__ import annotations

from typing import Any


class ReconcileXError(Exception):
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


class UnauthorizedError(ReconcileXError):
    def __init__(self, message: str = "Authentication required") -> None:
        super().__init__("AUTH_401", message, status_code=401)


class ForbiddenError(ReconcileXError):
    def __init__(self, message: str = "Permission denied", code: str = "FORBIDDEN_403") -> None:
        super().__init__(code, message, status_code=403)


class SodViolationError(ReconcileXError):
    def __init__(self, message: str = "Separation of Duties violation: proposer cannot approve own resolution") -> None:
        super().__init__("SOD_VIOLATION_403", message, status_code=403)


class NotFoundError(ReconcileXError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__("NOT_FOUND_404", message, status_code=404)


class DuplicateImportError(ReconcileXError):
    def __init__(self, message: str, existing_batch_id: str) -> None:
        super().__init__(
            "DUPLICATE_IMPORT_409",
            message,
            status_code=409,
            detail={"existing_batch_id": existing_batch_id},
        )


class ConflictError(ReconcileXError):
    def __init__(self, message: str, code: str = "CONFLICT_409", detail: dict[str, Any] | None = None) -> None:
        super().__init__(code, message, status_code=409, detail=detail)


class PrecisionValidationError(ReconcileXError):
    def __init__(self, message: str) -> None:
        super().__init__("PRECISION_ERROR_422", message, status_code=422)
