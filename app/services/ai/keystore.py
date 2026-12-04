"""Storage for the administrator's Gemini API key.

The key is encrypted at rest (Fernet, AES-128-CBC + HMAC) with a key derived from SECRET_KEY and stored in the ``app_settings`` table.
It is NEVER returned by any endpoint (only a masked hint such as ``AIza…wxyz``) and never logged. If SECRET_KEY changes (for example a
development server that generates a fresh one on every start), the stored key can no longer be decrypted and the admin is asked to enter
it again — nothing is leaked and nothing crashes.
"""
from __future__ import annotations

import base64
import hashlib
import re

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from ...config import settings
from ...models.tables import AppSetting

KEY_SETTING = "ai_gemini_key"
MODEL_SETTING = "ai_model"
LEGACY_SETTINGS = ("ai_provider",)   # written by the old multi-provider admin page; removed when settings are saved
_PREFIX = "enc1:"
_KEY_SHAPE = re.compile(r"^[A-Za-z0-9._\-]{20,200}$")


def _fernet() -> Fernet:
    digest = hashlib.sha256(b"tradelens-ai-key|" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def normalize(raw: str | None) -> str:
    return (raw or "").strip()


def looks_like_key(raw: str) -> bool:
    return bool(_KEY_SHAPE.match(raw))


def mask(key: str) -> str:
    return f"{key[:4]}…{key[-4:]}" if len(key) >= 12 else "••••"


def encrypt(key: str) -> str:
    return _PREFIX + _fernet().encrypt(key.encode()).decode()


def decrypt(stored: str | None) -> str | None:
    if not stored or not stored.startswith(_PREFIX):
        return None
    try:
        return _fernet().decrypt(stored[len(_PREFIX):].encode()).decode()
    except (InvalidToken, ValueError):
        return None


def _get(db: Session, name: str) -> str | None:
    row = db.get(AppSetting, name)
    return row.value if row and row.value else None


def _put(db: Session, name: str, value: str | None) -> None:
    row = db.get(AppSetting, name)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=name, value=value))


def saved_key_state(db: Session) -> tuple[str | None, bool]:
    """(decrypted key or None, whether something is stored at all)."""
    stored = _get(db, KEY_SETTING)
    return decrypt(stored), bool(stored)


def effective_key(db: Session) -> tuple[str, str]:
    """(key, source) where source is 'database', 'environment' or '' when no key is configured. The admin's saved key wins."""
    key, _ = saved_key_state(db)
    if key:
        return key, "database"
    if settings.GEMINI_API_KEY.strip():
        return settings.GEMINI_API_KEY.strip(), "environment"
    return "", ""


def selected_model(db: Session) -> str:
    return _get(db, MODEL_SETTING) or settings.GEMINI_MODEL


def save(db: Session, key: str | None, model: str) -> None:
    """Stores the model (and the key, when one is given). Also clears settings left over from the old multi-provider page."""
    if key:
        _put(db, KEY_SETTING, encrypt(key))
    _put(db, MODEL_SETTING, model)
    for legacy in LEGACY_SETTINGS:
        row = db.get(AppSetting, legacy)
        if row:
            db.delete(row)


def remove_key(db: Session) -> bool:
    row = db.get(AppSetting, KEY_SETTING)
    if not row:
        return False
    db.delete(row)
    return True
