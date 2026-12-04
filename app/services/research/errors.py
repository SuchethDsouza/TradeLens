"""Research-module errors. They derive from the application-wide AppError, so the shared exception
handler turns them into {"detail": message, "code": code}; `code` is a stable machine-readable tag."""
from __future__ import annotations

from typing import Any, Optional

from ..errors import AppError as BaseAppError


class AppError(BaseAppError):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, code: Optional[str] = None, status_code: Optional[int] = None, details: Optional[Any] = None):
        super().__init__(message, status_code)
        if code:
            self.code = code
        self.details = details


class InvalidSymbolError(AppError):
    status_code = 422
    code = "invalid_symbol"


class InvalidInputError(AppError):
    status_code = 422
    code = "invalid_input"


class SymbolNotFoundError(AppError):
    status_code = 404
    code = "symbol_not_found"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ProviderUnavailableError(AppError):
    status_code = 503
    code = "provider_unavailable"


class LimitExceededError(AppError):
    status_code = 409
    code = "limit_exceeded"
