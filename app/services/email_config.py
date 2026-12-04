"""Administrator-managed email (SMTP) and password-reset settings (Admin → Email & Reset).

Stored in ``app_settings``. The SMTP password is encrypted with the same SECRET_KEY-derived Fernet key as the other secrets and is NEVER
returned by any endpoint (only a masked hint). Anything not saved here falls back to the SMTP_* / EMAIL_FROM / APP_BASE_URL environment values,
so existing ``.env`` setups keep working.
"""
from __future__ import annotations

import json
from typing import NamedTuple

from sqlalchemy.orm import Session

from ..config import settings
from ..database import utcnow
from ..models.tables import AppSetting
from .ai import keystore

HOST, PORT, SECURITY = "smtp_host", "smtp_port", "smtp_security"
USER, PASSWORD = "smtp_username", "smtp_password"
FROM_ADDR, FROM_NAME = "smtp_from", "smtp_from_name"
BASE_URL, METHOD, EXPIRY, ENABLED = "reset_base_url", "reset_method", "reset_minutes", "reset_enabled"
LAST_SEND, LAST_TEST = "email_last_send", "email_last_test"
ALL_KEYS = (HOST, PORT, SECURITY, USER, PASSWORD, FROM_ADDR, FROM_NAME, BASE_URL, METHOD, EXPIRY, ENABLED, LAST_SEND, LAST_TEST)
METHODS = ("link", "otp", "both")
SECURITIES = ("starttls", "ssl", "none")


class Effective(NamedTuple):
    host: str
    port: int
    security: str          # starttls | ssl | none
    username: str
    password: str
    from_addr: str
    from_name: str
    base_url: str
    method: str            # link | otp | both
    minutes: int
    enabled: bool
    source: str            # 'database' | 'environment' | ''
    password_unreadable: bool


def _get(db: Session, name: str) -> str | None:
    row = db.get(AppSetting, name)
    return row.value if row and row.value else None


def _put(db: Session, name: str, value: str | None) -> None:
    row = db.get(AppSetting, name)
    if value is None or value == "":
        if row:
            db.delete(row)
    elif row:
        row.value = value
    else:
        db.add(AppSetting(key=name, value=value))


def _default_security(port: int) -> str:
    return "ssl" if port == 465 else "starttls"


def effective(db: Session) -> Effective:
    """What the server really uses: values saved in the admin page win, the environment fills the gaps."""
    host = _get(db, HOST)
    if host:
        port = int(_get(db, PORT) or 587)
        stored_pw = _get(db, PASSWORD)
        pw = keystore.decrypt(stored_pw) if stored_pw else None
        return Effective(host, port, _get(db, SECURITY) or _default_security(port), _get(db, USER) or "", pw or "",
                         _get(db, FROM_ADDR) or settings.EMAIL_FROM, _get(db, FROM_NAME) or "TradeLens",
                         (_get(db, BASE_URL) or "").rstrip("/"), _get(db, METHOD) or "both",
                         int(_get(db, EXPIRY) or settings.RESET_TOKEN_MINUTES), _get(db, ENABLED) != "0",
                         "database", bool(stored_pw and not pw))
    if settings.SMTP_HOST:
        return Effective(settings.SMTP_HOST, settings.SMTP_PORT, _default_security(settings.SMTP_PORT), settings.SMTP_USERNAME, settings.SMTP_PASSWORD,
                         settings.EMAIL_FROM, "TradeLens", (_get(db, BASE_URL) or "").rstrip("/"), _get(db, METHOD) or "both",
                         int(_get(db, EXPIRY) or settings.RESET_TOKEN_MINUTES), _get(db, ENABLED) != "0", "environment", False)
    return Effective("", 587, "starttls", "", "", settings.EMAIL_FROM, "TradeLens", (_get(db, BASE_URL) or "").rstrip("/"), _get(db, METHOD) or "both",
                     int(_get(db, EXPIRY) or settings.RESET_TOKEN_MINUTES), _get(db, ENABLED) != "0", "", False)


def save(db: Session, *, host: str, port: int, security: str, username: str, password: str | None, from_addr: str, from_name: str,
         base_url: str, method: str, minutes: int, enabled: bool) -> None:
    """``password=None`` or ``''`` keeps the stored password."""
    _put(db, HOST, host.strip())
    _put(db, PORT, str(port))
    _put(db, SECURITY, security)
    _put(db, USER, username.strip())
    if password:
        _put(db, PASSWORD, keystore.encrypt(password))
    _put(db, FROM_ADDR, from_addr.strip())
    _put(db, FROM_NAME, from_name.strip())
    _put(db, BASE_URL, base_url.strip().rstrip("/"))
    _put(db, METHOD, method)
    _put(db, EXPIRY, str(minutes))
    _put(db, ENABLED, "1" if enabled else "0")


def save_reset_options(db: Session, *, base_url: str, method: str, minutes: int, enabled: bool) -> None:
    """Used when SMTP itself comes from the environment but the admin still wants to pick link / code and the expiry."""
    _put(db, BASE_URL, base_url.strip().rstrip("/"))
    _put(db, METHOD, method)
    _put(db, EXPIRY, str(minutes))
    _put(db, ENABLED, "1" if enabled else "0")


def remove(db: Session) -> bool:
    had = any(db.get(AppSetting, k) for k in ALL_KEYS)
    for k in ALL_KEYS:
        _put(db, k, None)
    return had


def _record(db: Session, name: str, ok: bool, message: str) -> dict:
    entry = {"ok": ok, "at": utcnow().isoformat(), "message": message[:400]}
    _put(db, name, json.dumps(entry))
    return entry


def record_send(db: Session, ok: bool, message: str) -> dict:
    """Outcome of the most recent real password-reset email — shown to the admin so a silent SMTP problem is no longer silent."""
    return _record(db, LAST_SEND, ok, message)


def record_test(db: Session, ok: bool, message: str) -> dict:
    return _record(db, LAST_TEST, ok, message)


def _load(db: Session, name: str) -> dict | None:
    raw = _get(db, name)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def last_send(db: Session) -> dict | None:
    return _load(db, LAST_SEND)


def last_test(db: Session) -> dict | None:
    return _load(db, LAST_TEST)
