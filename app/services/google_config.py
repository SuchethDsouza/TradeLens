"""Storage for the administrator's "Sign in with Google" settings (Admin → Google Login).

Stored in the ``app_settings`` table. The client secret is encrypted at rest with the same SECRET_KEY-derived Fernet key as the Gemini key and is
NEVER returned by any endpoint (only a masked hint). The Client ID is public by design (it is sent to every browser), so it is shown in full.
If no settings were saved here, the ``GOOGLE_CLIENT_ID`` environment variable keeps working exactly as before.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import NamedTuple

from sqlalchemy.orm import Session

from ..config import settings
from ..database import utcnow
from ..models.tables import AppSetting
from .ai import keystore

CLIENT_ID = "google_client_id"
SECRET = "google_client_secret"
REDIRECT = "google_redirect_uri"
ENABLED = "google_enabled"
LAST_CHECK = "google_last_check"
ALL_KEYS = (CLIENT_ID, SECRET, REDIRECT, ENABLED, LAST_CHECK)


class Effective(NamedTuple):
    client_id: str
    secret: str
    redirect_uri: str
    enabled: bool
    source: str            # 'database' | 'environment' | ''
    secret_unreadable: bool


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


def effective(db: Session) -> Effective:
    """The settings the server really uses. A Client ID saved in the admin page wins over the GOOGLE_CLIENT_ID environment variable."""
    cid = _get(db, CLIENT_ID)
    if cid:
        stored_secret = _get(db, SECRET)
        secret = keystore.decrypt(stored_secret) if stored_secret else None
        return Effective(cid, secret or "", _get(db, REDIRECT) or "", _get(db, ENABLED) == "1", "database", bool(stored_secret and not secret))
    env = settings.GOOGLE_CLIENT_ID.strip()
    if env:
        return Effective(env, "", "", True, "environment", False)
    return Effective("", "", "", False, "", False)


def active_client_id(db: Session) -> str:
    """The Client ID to use for sign-in, or '' when Google login is switched off / not set up."""
    e = effective(db)
    return e.client_id if e.enabled else ""


def fingerprint(client_id: str, secret: str, redirect_uri: str) -> str:
    """Identifies a set of credentials without revealing them — used to know whether the last test still applies to what is saved."""
    return hashlib.sha256("\x00".join((client_id.strip(), secret.strip(), redirect_uri.strip())).encode()).hexdigest()[:24]


def save(db: Session, *, client_id: str, secret: str | None, redirect_uri: str, enabled: bool) -> None:
    """``secret=None`` keeps the stored secret; ``''`` is treated the same (blank box = keep)."""
    _put(db, CLIENT_ID, client_id.strip())
    if secret:
        _put(db, SECRET, keystore.encrypt(secret.strip()))
    _put(db, REDIRECT, redirect_uri.strip())
    _put(db, ENABLED, "1" if enabled else "0")
    invalidate()


def remove(db: Session) -> bool:
    had = any(db.get(AppSetting, k) for k in ALL_KEYS)
    for k in ALL_KEYS:
        _put(db, k, None)
    invalidate()
    return had


def record_check(db: Session, *, client_id: str, secret: str, redirect_uri: str, result: dict) -> dict:
    entry = {"ok": bool(result["ok"]), "checkedAt": utcnow().isoformat(), "fingerprint": fingerprint(client_id, secret, redirect_uri),
             "message": result["message"], "checks": result["checks"]}
    _put(db, LAST_CHECK, json.dumps(entry))
    return entry


def last_check(db: Session, current: Effective) -> dict | None:
    """The last test result, flagged with whether it was run on exactly the credentials that are saved now."""
    raw = _get(db, LAST_CHECK)
    if not raw:
        return None
    try:
        entry = json.loads(raw)
    except ValueError:
        return None
    entry["matchesSaved"] = bool(current.client_id) and entry.get("fingerprint") == fingerprint(current.client_id, current.secret, current.redirect_uri)
    entry.pop("fingerprint", None)
    return entry


# ----------------------------------------------------------------- tiny cache for the CSP header (built on every page request)
_cache: dict = {"at": 0.0, "id": ""}
_TTL = 15.0


def invalidate() -> None:
    _cache["at"] = 0.0


def cached_active_client_id() -> str:
    """Same as active_client_id but cached for a few seconds, because the Content-Security-Policy header is built for every page load.
    Other worker processes pick up a change within the TTL."""
    now = time.monotonic()
    if now - _cache["at"] > _TTL:
        from ..database import SessionLocal
        try:
            with SessionLocal() as db:
                _cache["id"] = active_client_id(db)
        except Exception:   # a database hiccup must never break page loads; fall back to the environment value
            _cache["id"] = settings.GOOGLE_CLIENT_ID.strip()
        _cache["at"] = now
    return _cache["id"]
