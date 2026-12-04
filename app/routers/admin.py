from __future__ import annotations

import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db, utcnow
from ..dependencies import require_admin
from ..models.tables import (AdminAuditEvent, Announcement, AppSetting, JournalTrade, Order, Session as DbSession, User, UserNotification, UserProfile)
from ..schemas.auth import _strong
from ..security import hash_password
from ..services import ai_service, audit as audit_service, auth_service, email_config, google_check, google_config
from ..services.ai import keystore, providers as ai_providers
from ..services.ai.model_pick import is_free_tier, model_label
from ..services.ai.providers import AIUnavailable
from ..services.errors import Conflict, Forbidden, NotFound, ValidationFailed
from ..services.serializers import d, order_dict
from ..services.trading_engine import ensure_accounts

router = APIRouter(prefix="/api/admin", tags=["admin"])


def audit(db: Session, admin: User, action: str, target: int | None = None, detail: str | None = None) -> None:
    audit_service.log(db, admin.id, action, target, detail)


def _row(u: User, db: Session) -> dict:  # never includes password hashes
    return {"id": u.id, "email": u.email, "fullName": u.full_name, "role": u.role, "isActive": u.is_active, "mustChangePassword": u.must_change_password,
            "createdAt": u.created_at.isoformat(), "lastLoginAt": u.last_login_at.isoformat() if u.last_login_at else None,
            "orders": db.scalar(select(func.count()).select_from(Order).where(Order.user_id == u.id)) or 0,
            "journalTrades": db.scalar(select(func.count()).select_from(JournalTrade).where(JournalTrade.user_id == u.id)) or 0}


def _admin_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))) or 0


def _target(db: Session, uid: int) -> User:
    u = db.get(User, uid)
    if not u:
        raise NotFound("User not found.")
    return u


def _event(e: AdminAuditEvent, names: dict[int, tuple[str, str]]) -> dict:
    adm, tgt = names.get(e.admin_id or -1), names.get(e.target_user_id or -1)
    return {"id": e.id, "adminId": e.admin_id, "adminName": adm[0] if adm else None, "adminEmail": adm[1] if adm else None, "action": e.action,
            "targetUserId": e.target_user_id, "targetName": tgt[0] if tgt else None, "targetEmail": tgt[1] if tgt else None,
            "detail": e.detail, "createdAt": e.created_at.isoformat()}


def _names(db: Session, ids: set[int]) -> dict[int, tuple[str, str]]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {uid: (n, em) for uid, n, em in db.execute(select(User.id, User.full_name, User.email).where(User.id.in_(ids)))}


@router.get("/stats")
def stats(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    c = lambda m, *w: db.scalar(select(func.count()).select_from(m).where(*w)) or 0  # noqa: E731
    users, active, ann, pub = c(User, User.role == "user"), c(User, User.role == "user", User.is_active.is_(True)), c(Announcement), c(Announcement, Announcement.active.is_(True))
    events = list(db.scalars(select(AdminAuditEvent).order_by(AdminAuditEvent.id.desc()).limit(8)))
    names = _names(db, {e.admin_id for e in events} | {e.target_user_id for e in events})
    return {"users": users, "admins": c(User, User.role == "admin"), "activeUsers": active, "inactiveUsers": users - active, "orders": c(Order),
            "filledOrders": c(Order, Order.status == "FILLED"), "pendingOrders": c(Order, Order.status == "PENDING"), "journalTrades": c(JournalTrade),
            "activeSessions": c(DbSession, DbSession.expires_at > utcnow()), "announcements": ann, "publishedAnnouncements": pub, "draftAnnouncements": ann - pub,
            "notificationsSent": db.scalar(select(func.count(func.distinct(UserNotification.batch_id)))) or 0,
            "recentActivity": [_event(e, names) for e in events]}


@router.get("/users")
def users(q: str | None = Query(None, max_length=60), status: str | None = Query(None, pattern="^(active|inactive)$"),
          admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(User).where(User.role == "user").order_by(User.id)
    if q and q.strip():
        t = q.strip().lower()
        stmt = stmt.where(or_(func.lower(User.email).contains(t, autoescape=True), func.lower(User.full_name).contains(t, autoescape=True)))
    if status:
        stmt = stmt.where(User.is_active.is_(status == "active"))
    return {"items": [_row(u, db) for u in db.scalars(stmt)]}


@router.get("/users/{uid}")
def user_detail(uid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Basic details of one account (never the password hash)."""
    u = _target(db, uid)
    p = u.profile
    return {**_row(u, db), "primaryMarket": p.primary_market if p else None, "experienceLevel": p.experience_level if p else None,
            "defaultTimeframe": p.default_timeframe if p else None, "onboardingCompleted": bool(p and p.onboarding_completed),
            "activeSessions": db.scalar(select(func.count()).select_from(DbSession).where(DbSession.user_id == u.id, DbSession.expires_at > utcnow())) or 0}


class CreateUser(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str
    role: str = Field(default="user", pattern="^(user|admin)$")
    _pw = field_validator("password")(_strong)


@router.post("/users", status_code=201)
def create_user(body: CreateUser, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise Conflict("An account with that email already exists.")
    u = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password), role=body.role, must_change_password=True)
    u.profile = UserProfile()
    db.add(u)
    db.flush()
    ensure_accounts(db, u.id)
    audit(db, admin, "user.create", u.id, f"role={body.role}")
    db.commit()
    return _row(u, db)


class UpdateUser(BaseModel):
    role: Optional[str] = Field(default=None, pattern="^(user|admin)$")
    is_active: Optional[bool] = None


@router.patch("/users/{uid}")
def update_user(uid: int, body: UpdateUser, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = _target(db, uid)
    demoting = body.role == "user" and u.role == "admin"
    disabling = body.is_active is False and u.is_active
    if (demoting or (disabling and u.role == "admin")) and (u.id == admin.id or _admin_count(db) <= 1):
        raise Forbidden("You cannot demote or disable yourself or the last remaining administrator.")
    if disabling and u.id == admin.id:
        raise Forbidden("You cannot disable your own account.")
    if body.role and body.role != u.role:
        audit(db, admin, "user.role", u.id, f"{u.role}->{body.role}")
        u.role = body.role
    if body.is_active is not None and body.is_active != u.is_active:
        audit(db, admin, "user.enable" if body.is_active else "user.disable", u.id)
        u.is_active = body.is_active
        if not body.is_active:
            db.execute(delete(DbSession).where(DbSession.user_id == u.id))
    db.commit()
    return _row(u, db)


class ResetPw(BaseModel):
    temporary_password: str
    _pw = field_validator("temporary_password")(_strong)


@router.post("/users/{uid}/reset-password")
def reset_password(uid: int, body: ResetPw, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = _target(db, uid)
    u.password_hash, u.must_change_password = hash_password(body.temporary_password), True
    db.execute(delete(DbSession).where(DbSession.user_id == u.id))
    audit(db, admin, "user.reset_password", u.id)  # the password itself is never logged
    db.commit()
    return {"ok": True}


class DeleteUser(BaseModel):
    confirm_email: str


@router.post("/users/{uid}/delete")
def delete_user(uid: int, body: DeleteUser, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """POST (not DELETE) so a typed confirmation body can be required SERVER-side."""
    u = _target(db, uid)
    if body.confirm_email.strip().lower() != u.email:
        raise ValidationFailed("Type the user's exact email address to confirm deletion.")
    if u.id == admin.id or (u.role == "admin" and _admin_count(db) <= 1):
        raise Forbidden("You cannot delete yourself or the last remaining administrator.")
    audit(db, admin, "user.delete", u.id, u.email)
    db.delete(u)
    db.commit()
    return {"ok": True}


@router.get("/orders")
def all_orders(limit: int = Query(100, ge=1, le=500), user_id: int | None = None, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    q = select(Order, User.email).join(User, User.id == Order.user_id).order_by(Order.id.desc()).limit(limit)
    if user_id:
        q = q.where(Order.user_id == user_id)
    return {"items": [{**order_dict(o), "userEmail": email} for o, email in db.execute(q)]}


LEVELS = "^(info|warning|critical)$"   # priority: Normal / High / Urgent


class AnnouncementIn(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    message: str = Field(min_length=1, max_length=500)
    level: str = Field(default="info", pattern=LEVELS)
    published: bool = True   # False = saved as a draft


class AnnouncementPatch(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    message: Optional[str] = Field(default=None, min_length=1, max_length=500)
    level: Optional[str] = Field(default=None, pattern=LEVELS)
    published: Optional[bool] = None


def _ann(a: Announcement, names: dict[int, tuple[str, str]]) -> dict:
    by = names.get(a.created_by or -1)
    return {"id": a.id, "title": a.title, "message": a.message, "level": a.level, "published": a.active, "active": a.active,
            "createdBy": by[0] if by else None, "createdAt": a.created_at.isoformat(), "updatedAt": a.updated_at.isoformat() if a.updated_at else None}


def _announcement(db: Session, aid: int) -> Announcement:
    a = db.get(Announcement, aid)
    if not a:
        raise NotFound("Announcement not found.")
    return a


@router.get("/announcements")
def list_announcements(status: str = Query("all", pattern="^(all|published|draft)$"), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(Announcement).order_by(Announcement.id.desc()).limit(200)
    if status != "all":
        stmt = stmt.where(Announcement.active.is_(status == "published"))
    rows = list(db.scalars(stmt))
    names = _names(db, {a.created_by for a in rows})
    return {"items": [_ann(a, names) for a in rows]}


@router.post("/announcements", status_code=201)
def create_announcement(body: AnnouncementIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    a = Announcement(title=(body.title or "").strip() or None, message=body.message.strip(), level=body.level, active=body.published, created_by=admin.id)
    db.add(a)
    db.flush()
    audit(db, admin, "announcement.create", None, f"#{a.id} {'published' if a.active else 'draft'}: {(a.title or a.message)[:80]}")
    db.commit()
    return _ann(a, _names(db, {admin.id}))


@router.patch("/announcements/{aid}")
def update_announcement(aid: int, body: AnnouncementPatch, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    a = _announcement(db, aid)
    sent = body.model_fields_set
    if "title" in sent:
        a.title = (body.title or "").strip() or None
    if body.message is not None:
        a.message = body.message.strip()
    if body.level is not None:
        a.level = body.level
    changed_content = bool(sent & {"title", "message", "level"})
    if body.published is not None and body.published != a.active:
        a.active = body.published
        audit(db, admin, "announcement.publish" if a.active else "announcement.unpublish", None, f"#{a.id}")
    if changed_content:
        audit(db, admin, "announcement.update", None, f"#{a.id} {(a.title or a.message)[:80]}")
    a.updated_at = utcnow()
    db.commit()
    return _ann(a, _names(db, {a.created_by}))


@router.delete("/announcements/{aid}", status_code=204)
def delete_announcement(aid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    a = _announcement(db, aid)
    audit(db, admin, "announcement.delete", None, f"#{a.id} {(a.title or a.message)[:80]}")
    db.delete(a)
    db.commit()


# ------------------------------------------------------------------ notifications (admin -> users)
CATEGORIES = "^(general|update|maintenance|security|trading)$"


class NotificationIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=1000)
    category: str = Field(default="general", pattern=CATEGORIES)
    audience: str = Field(default="all", pattern="^(all|selected)$")
    user_ids: list[int] = Field(default_factory=list, max_length=1000)


@router.post("/notifications", status_code=201)
def send_notification(body: NotificationIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if body.audience == "all":
        ids = list(db.scalars(select(User.id).where(User.role == "user", User.is_active.is_(True))))
    else:
        wanted = set(body.user_ids)
        if not wanted:
            raise ValidationFailed("Choose at least one recipient.")
        ids = list(db.scalars(select(User.id).where(User.id.in_(wanted), User.role == "user", User.is_active.is_(True))))
        if len(ids) != len(wanted):
            raise ValidationFailed("Some selected users do not exist or are deactivated.")
    if not ids:
        raise ValidationFailed("There is nobody to send this to.")
    batch = secrets.token_hex(8)
    title, msg = body.title.strip(), body.message.strip()
    db.add_all([UserNotification(user_id=i, batch_id=batch, title=title, message=msg, category=body.category, created_by=admin.id) for i in ids])
    audit(db, admin, "notification.send", None, f"{title[:60]} -> {'all users' if body.audience == 'all' else 'selected'} ({len(ids)})")
    db.commit()
    return {"batchId": batch, "recipients": len(ids)}


@router.get("/notifications")
def sent_notifications(limit: int = Query(50, ge=1, le=200), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    N = UserNotification
    rows = db.execute(select(N.batch_id, func.min(N.title), func.min(N.message), func.min(N.category), func.min(N.created_at), func.min(N.created_by),
                             func.count(), func.count(N.read_at)).group_by(N.batch_id).order_by(func.min(N.created_at).desc()).limit(limit)).all()
    names = _names(db, {r[5] for r in rows})
    return {"items": [{"batchId": r[0], "title": r[1], "message": r[2], "category": r[3], "sentAt": r[4].isoformat(), "sentBy": (names.get(r[5]) or (None,))[0],
                       "recipients": r[6], "read": r[7], "unread": r[6] - r[7]} for r in rows]}


@router.get("/notifications/{batch_id}")
def notification_recipients(batch_id: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(select(UserNotification.user_id, UserNotification.read_at, User.full_name, User.email).join(User, User.id == UserNotification.user_id)
                      .where(UserNotification.batch_id == batch_id).order_by(User.full_name).limit(500)).all()
    if not rows:
        raise NotFound("Notification not found.")
    return {"items": [{"userId": r[0], "name": r[2], "email": r[3], "read": r[1] is not None, "readAt": r[1].isoformat() if r[1] else None} for r in rows]}


# ------------------------------------------------------------------ activity log
_GROUPS = {"auth": "admin.%", "users": "user.%", "announcements": "announcement.%", "notifications": "notification.%", "ai": "ai.%", "google": "google.%"}


@router.get("/audit")
def audit_log(limit: int = Query(100, ge=1, le=500), group: str | None = Query(None, pattern="^(auth|users|announcements|notifications|ai|google)$"),
              admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    stmt = select(AdminAuditEvent).order_by(AdminAuditEvent.id.desc()).limit(limit)
    if group:
        stmt = stmt.where(AdminAuditEvent.action.like(_GROUPS[group]))
    rows = list(db.scalars(stmt))
    names = _names(db, {e.admin_id for e in rows} | {e.target_user_id for e in rows})
    return {"items": [_event(e, names) for e in rows]}


# ------------------------------------------------------------------ AI settings (Gemini only)
class AITestBody(BaseModel):
    api_key: Optional[str] = Field(default=None, max_length=300)   # omitted/blank = test the key that is already saved


class AISaveBody(BaseModel):
    api_key: Optional[str] = Field(default=None, max_length=300)   # omitted/blank = keep the saved key and only change the model
    model: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9.\-]+$")


def _ai_overview(db: Session) -> dict:
    """Everything the AI Settings page needs. The key itself is NEVER included — only whether one exists, where it comes from, and a masked hint."""
    saved, stored = keystore.saved_key_state(db)
    key, source = keystore.effective_key(db)
    model = keystore.selected_model(db)
    return {"status": ai_service.status(db),
            "key": {"configured": bool(key), "source": source or None, "hint": keystore.mask(key) if key else None,
                    "unreadable": bool(stored and not saved)},   # a saved key exists but cannot be decrypted (SECRET_KEY changed)
            "model": model, "modelLabel": model_label(model), "modelIsFree": is_free_tier(model)}


@router.get("/ai-config")
def get_ai_config(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _ai_overview(db)


@router.post("/ai-config/test")
def test_ai_key(body: AITestBody, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Checks a key (the typed one, or the saved one when the box is empty) against Gemini and returns ONLY the free models that really answered."""
    key = keystore.normalize(body.api_key)
    if key and not keystore.looks_like_key(key):
        raise ValidationFailed("That does not look like a Gemini API key. Copy it again from Google AI Studio (aistudio.google.com/apikey).")
    if not key:
        key, _src = keystore.effective_key(db)
        if not key:
            raise ValidationFailed("Enter a Gemini API key to test." if not db.get(AppSetting, keystore.KEY_SETTING)
                                   else "The saved key can no longer be read (the server's SECRET_KEY changed). Enter the key again.")
    try:
        result = ai_providers.discover_working_models(key)
    except AIUnavailable as e:
        audit(db, admin, "ai.key_test", None, "failed")
        db.commit()
        return {"ok": False, "models": [], "checked": 0, "failed": [], "message": e.message}
    audit(db, admin, "ai.key_test", None, f"{len(result['models'])} of {result['checked']} free models working")
    db.commit()
    message = (None if result["models"] else
               "The key is valid, but none of the free Gemini models answered. They may be at their free-tier limit right now — wait a minute and test again.")
    return {"ok": bool(result["models"]), **result, "message": message}


@router.put("/ai-config")
def save_ai_config(body: AISaveBody, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Saves the key (encrypted) and the chosen model. The model must be a free one, and it is re-checked with a real request first."""
    model = body.model.strip()
    if not is_free_tier(model):
        raise ValidationFailed("Only free Gemini models can be selected.")
    key = keystore.normalize(body.api_key)
    if key and not keystore.looks_like_key(key):
        raise ValidationFailed("That does not look like a Gemini API key.")
    use = key or keystore.effective_key(db)[0]
    if not use:
        raise ValidationFailed("Add a Gemini API key first.")
    ok, why = ai_providers.GeminiProvider(use, model).probe(model)
    if not ok:
        raise ValidationFailed(f"Nothing was saved: {model} did not answer with this key. {why}")
    keystore.save(db, key or None, model)
    audit(db, admin, "ai.key_save" if key else "ai.model", None, model)   # the key itself is never logged
    db.commit()
    return _ai_overview(db)


@router.delete("/ai-config/key")
def remove_ai_key(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Deletes the key saved in the database (a GEMINI_API_KEY environment variable, if any, then becomes the fallback)."""
    if not keystore.remove_key(db):
        raise NotFound("No saved API key to remove.")
    audit(db, admin, "ai.key_remove")
    db.commit()
    return _ai_overview(db)


# ------------------------------------------------------------------ Google login settings
class GoogleTestBody(BaseModel):
    """A blank Client ID / secret falls back to the saved one, so the admin can re-test without retyping the secret. An omitted redirect URI also falls back."""
    client_id: Optional[str] = Field(default=None, max_length=200)
    client_secret: Optional[str] = Field(default=None, max_length=200)
    redirect_uri: Optional[str] = Field(default=None, max_length=500)


class GoogleSaveBody(BaseModel):
    client_id: str = Field(min_length=1, max_length=200)
    client_secret: Optional[str] = Field(default=None, max_length=200)   # blank/omitted = keep the saved secret
    redirect_uri: str = Field(default="", max_length=500)
    enabled: bool = False


def _google_overview(db: Session) -> dict:
    """Everything the Google Login page needs. The client secret is NEVER included — only whether one exists and a masked hint."""
    e = google_config.effective(db)
    return {"enabled": e.enabled, "source": e.source or None, "clientId": e.client_id, "redirectUri": e.redirect_uri,
            "secret": {"configured": bool(e.secret), "hint": keystore.mask(e.secret) if e.secret else None, "unreadable": e.secret_unreadable},
            "appBaseUrl": settings.APP_BASE_URL, "lastCheck": google_config.last_check(db, e)}


def _origin(request: Request) -> str:
    """The address users actually open the site on (used for the 'authorised origin' reminder)."""
    return request.headers.get("origin") or f"{request.url.scheme}://{request.headers.get('host', request.url.netloc)}"


@router.get("/google-config")
def get_google_config(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _google_overview(db)


@router.post("/google-config/test")
def test_google_config(body: GoogleTestBody, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Runs the connection check on the typed values (blank = the saved ones) and remembers the result."""
    saved = google_config.effective(db)
    cid = (body.client_id or "").strip() or saved.client_id
    secret = (body.client_secret or "").strip() or saved.secret
    redirect = body.redirect_uri.strip() if body.redirect_uri is not None else saved.redirect_uri
    if saved.secret_unreadable and not (body.client_secret or "").strip():
        secret = ""   # cannot decrypt (SECRET_KEY changed) — test without it rather than failing silently
    result = google_check.run_checks(cid, secret, redirect, _origin(request))
    entry = google_config.record_check(db, client_id=cid, secret=secret, redirect_uri=redirect, result=result)
    audit(db, admin, "google.test", None, "passed" if result["ok"] else "failed")
    db.commit()
    return {"ok": entry["ok"], "message": entry["message"], "checks": entry["checks"], "checkedAt": entry["checkedAt"]}


@router.put("/google-config")
def save_google_config(body: GoogleSaveBody, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Saves the settings (secret encrypted). The format is validated here; whether Google accepts them is what the Test button is for."""
    cid, secret, redirect = body.client_id.strip(), (body.client_secret or "").strip(), body.redirect_uri.strip()
    problems = [google_check.check_client_id_format(cid), google_check.check_redirect_format(redirect)]
    if secret:
        problems.append(google_check.check_secret_format(secret))
    bad = next((c for c in problems if c["status"] == "fail"), None)
    if bad:
        raise ValidationFailed(f"Nothing was saved. {bad['label']}: {bad['message']}")
    google_config.save(db, client_id=cid, secret=secret or None, redirect_uri=redirect, enabled=body.enabled)
    audit(db, admin, "google.config", None, f"{'enabled' if body.enabled else 'disabled'}; secret {'updated' if secret else 'unchanged'}")   # never the secret
    db.commit()
    google_config.invalidate()
    return _google_overview(db)


@router.delete("/google-config")
def remove_google_config(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Deletes everything saved here (a GOOGLE_CLIENT_ID environment variable, if any, then becomes the fallback)."""
    if not google_config.remove(db):
        raise NotFound("No saved Google login settings to remove.")
    audit(db, admin, "google.remove")
    db.commit()
    google_config.invalidate()
    return _google_overview(db)


# ------------------------------------------------------------------ Email & password-reset settings
class EmailSaveBody(BaseModel):
    host: str = Field(default="", max_length=200)   # blank = keep using the SMTP_* environment values; only the reset options below are saved
    port: int = Field(default=587, ge=1, le=65535)
    security: str = Field(default="starttls", pattern="^(starttls|ssl|none)$")
    username: str = Field(default="", max_length=200)
    password: Optional[str] = Field(default=None, max_length=200)   # blank/omitted = keep the saved password
    from_addr: str = Field(default="", max_length=200)
    from_name: str = Field(default="TradeLens", max_length=80)
    base_url: str = Field(default="", max_length=300)
    method: str = Field(default="both", pattern="^(link|otp|both)$")
    minutes: int = Field(default=30, ge=5, le=120)
    enabled: bool = True


class EmailTestBody(BaseModel):
    to: Optional[EmailStr] = None
    host: Optional[str] = Field(default=None, max_length=200)
    port: Optional[int] = Field(default=None, ge=1, le=65535)
    security: Optional[str] = Field(default=None, pattern="^(starttls|ssl|none)$")
    username: Optional[str] = Field(default=None, max_length=200)
    password: Optional[str] = Field(default=None, max_length=200)
    from_addr: Optional[str] = Field(default=None, max_length=200)
    from_name: Optional[str] = Field(default=None, max_length=80)


def _email_overview(db: Session) -> dict:
    """Everything the Email & Reset page needs. The SMTP password is NEVER included — only whether one exists and a masked hint."""
    e = email_config.effective(db)
    return {"source": e.source or None, "host": e.host, "port": e.port, "security": e.security, "username": e.username,
            "fromAddr": e.from_addr, "fromName": e.from_name, "baseUrl": e.base_url, "method": e.method, "minutes": e.minutes, "enabled": e.enabled,
            "password": {"configured": bool(e.password), "hint": keystore.mask(e.password) if e.password else None, "unreadable": e.password_unreadable},
            "configured": bool(e.host), "effectiveBaseUrl": e.base_url or settings.APP_BASE_URL,
            "lastSend": email_config.last_send(db), "lastTest": email_config.last_test(db)}


def _check_email_body(b: EmailSaveBody) -> None:
    if b.host.strip() and not b.from_addr.strip():
        raise ValidationFailed("Nothing was saved. Enter the From address the emails should come from.")
    if b.from_addr.strip():
        from email_validator import EmailNotValidError, validate_email
        try:
            validate_email(b.from_addr.strip(), check_deliverability=False)
        except EmailNotValidError:
            raise ValidationFailed("Nothing was saved. The From address is not a valid email address.")
    if b.base_url.strip() and not b.base_url.strip().lower().startswith(("http://", "https://")):
        raise ValidationFailed("Nothing was saved. The site address must start with http:// or https:// (for example https://tradelens.example.com).")
    if b.host.strip() and any(c in b.host for c in " /\\@"):
        raise ValidationFailed("Nothing was saved. The mail server host should be just a name like smtp.gmail.com — no spaces, slashes or http://.")


@router.get("/email-config")
def get_email_config(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _email_overview(db)


@router.put("/email-config")
def save_email_config(body: EmailSaveBody, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Saves the mail server (password encrypted) and the reset options. Whether the server accepts them is what the Test button is for."""
    _check_email_body(body)
    pw = (body.password or "").strip()
    if body.host.strip():
        email_config.save(db, host=body.host, port=body.port, security=body.security, username=body.username, password=pw or None, from_addr=body.from_addr,
                          from_name=body.from_name or "TradeLens", base_url=body.base_url, method=body.method, minutes=body.minutes, enabled=body.enabled)
    else:
        email_config.save_reset_options(db, base_url=body.base_url, method=body.method, minutes=body.minutes, enabled=body.enabled)
    audit(db, admin, "email.config", None, f"{body.method}; {body.minutes} min; {'on' if body.enabled else 'off'}; password {'updated' if pw else 'unchanged'}")   # never the password
    db.commit()
    return _email_overview(db)


@router.post("/email-config/test")
def test_email_config(body: EmailTestBody, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Sends a real test message using the typed values (blank = the saved ones) and reports the exact reason if it fails. Runs synchronously on purpose."""
    saved = email_config.effective(db)
    host = (body.host or "").strip() or saved.host
    if not host:
        raise ValidationFailed("Enter the mail server host first (for example smtp.gmail.com).")
    port = body.port or saved.port
    cfg = saved._replace(host=host, port=port, security=body.security or (saved.security if not body.port else ("ssl" if port == 465 else saved.security)),
                         username=body.username if body.username is not None else saved.username,
                         password=(body.password or "").strip() or ("" if saved.password_unreadable else saved.password),
                         from_addr=(body.from_addr or "").strip() or saved.from_addr, from_name=(body.from_name or "").strip() or saved.from_name)
    to = str(body.to or admin.email)
    try:
        auth_service.smtp_deliver(auth_service._build_reset_message(to, "https://example.invalid/this-is-only-a-test" if cfg.method != "otp" else None,
                                                                    "123456" if cfg.method != "link" else None, cfg.minutes, cfg.from_addr, cfg.from_name), cfg)
        ok, message = True, f"The mail server accepted a test email for {to}. Check that inbox (and the spam folder)."
    except Exception as e:
        ok, message = False, auth_service.friendly_smtp_error(e)
    entry = email_config.record_test(db, ok, message)
    audit(db, admin, "email.test", None, "passed" if ok else "failed")
    db.commit()
    return {"ok": ok, "message": message, "checkedAt": entry["at"], "to": to}


@router.delete("/email-config")
def remove_email_config(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Deletes everything saved here (SMTP_* environment values, if any, then become the fallback)."""
    if not email_config.remove(db):
        raise NotFound("No saved email settings to remove.")
    audit(db, admin, "email.remove")
    db.commit()
    return _email_overview(db)
