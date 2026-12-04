"""Application errors. Messages are written for end users; routers never leak internals."""


class AppError(Exception):
    status_code = 400

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class ValidationFailed(AppError):
    status_code = 400


class NotFound(AppError):
    status_code = 404


class Conflict(AppError):
    status_code = 409


class Forbidden(AppError):
    status_code = 403


class MarketClosed(AppError):
    """The exchange is closed (or its price feed is stale) — new orders are refused, nothing is saved."""

    status_code = 409


class PriceUnavailable(AppError):
    """No trustworthy server-side price — the order was NOT executed."""

    status_code = 503
