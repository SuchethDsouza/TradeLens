"""Password hashing, session tokens and a small in-memory rate limiter."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from .config import settings

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored: str) -> bool:
    try:
        return _hasher.verify(stored, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    """Only this HMAC is stored, so a leaked database cannot be replayed as cookies."""
    return hmac.new(settings.SECRET_KEY.encode(), token.encode(), hashlib.sha256).hexdigest()


class RateLimiter:
    """Sliding-window limiter keyed by an arbitrary string (IP + route, etc.)."""

    def __init__(self, attempts: int, window_seconds: int):
        self.attempts, self.window = attempts, window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str) -> bool:
        """Records an attempt; returns False once the key is over its limit."""
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.attempts:
            return False
        q.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


auth_limiter = RateLimiter(settings.RATE_LIMIT_ATTEMPTS, settings.RATE_LIMIT_WINDOW_SECONDS)


# Company-research endpoints fan out to the shared, unofficial Yahoo endpoint; cap each user's request rate.
research_limiter = RateLimiter(settings.RESEARCH_RATE_LIMIT_PER_MINUTE, 60)
