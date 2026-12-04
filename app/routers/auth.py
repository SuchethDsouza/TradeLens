from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..dependencies import COOKIE_NAME, current_user, optional_user, session_token, user_allow_password_change
from ..models.tables import Session as DbSession
from ..models.tables import User
from ..schemas.auth import ChangePasswordRequest, ForgotPasswordRequest, GoogleLoginRequest, LoginRequest, RegisterRequest, ResetPasswordRequest, ResetWithCodeRequest
from ..security import auth_limiter, token_digest
from ..services import audit as audit_service, auth_service, google_config

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_public(u: User) -> dict:
    p = u.profile
    return {"id": u.id, "email": u.email, "fullName": u.full_name, "role": u.role, "mustChangePassword": u.must_change_password,
            "createdAt": u.created_at.isoformat(), "lastLoginAt": u.last_login_at.isoformat() if u.last_login_at else None,
            "profile": {"onboardingCompleted": bool(p and (p.onboarding_completed or p.onboarding_skipped)), "primaryMarket": p.primary_market if p else None,
                        "experienceLevel": p.experience_level if p else None, "defaultTimeframe": p.default_timeframe if p else "1D",
                        "theme": p.theme if p else "dark", "riskPerTradePct": str(p.risk_per_trade_pct) if p and p.risk_per_trade_pct is not None else None}}


def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(COOKIE_NAME, token, max_age=settings.SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=settings.COOKIE_SECURE, path="/")


def _limit(request: Request, bucket: str) -> None:
    ip = request.client.host if request.client else "unknown"
    if not auth_limiter.hit(f"{bucket}:{ip}"):
        raise HTTPException(429, "Too many attempts. Please wait a few minutes and try again.")


@router.get("/me")
def me(user: User | None = Depends(optional_user)):
    return {"authenticated": bool(user), "user": user_public(user) if user else None}


@router.post("/register", status_code=201)
def register(body: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    _limit(request, "register")
    user = auth_service.register(db, body.email, body.full_name, body.password)
    _set_cookie(response, auth_service.create_session(db, user, request.headers.get("user-agent")))
    return {"user": user_public(user)}


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    _limit(request, "login")
    user = auth_service.authenticate(db, body.email, body.password)
    _set_cookie(response, auth_service.create_session(db, user, request.headers.get("user-agent")))
    audit_service.log_if_admin(db, user, "admin.login", "email+password")
    return {"user": user_public(user)}


@router.get("/providers")
def providers(db: Session = Depends(get_db)):
    """What the login page may offer (the Google client ID is public by design). Admin → Google Login decides; GOOGLE_CLIENT_ID is the fallback."""
    return {"google": google_config.active_client_id(db) or None}


@router.post("/google")
def google_login(body: GoogleLoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    _limit(request, "login")
    user = auth_service.login_with_google(db, body.credential)
    _set_cookie(response, auth_service.create_session(db, user, request.headers.get("user-agent")))
    audit_service.log_if_admin(db, user, "admin.login", "google")
    return {"user": user_public(user)}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    auth_service.destroy_session(db, session_token(request))
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, request: Request, user: User = Depends(user_allow_password_change), db: Session = Depends(get_db)):
    auth_service.change_password(db, user, body.current_password, body.new_password, session_token(request))
    audit_service.log_if_admin(db, user, "admin.password_change")
    return {"ok": True}


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    _limit(request, "forgot")
    if not auth_limiter.hit(f"forgot-email:{body.email.strip().lower()}"):   # also per address, so one inbox cannot be flooded from many IPs
        raise HTTPException(429, "Too many reset requests for this email. Please wait a few minutes and try again.")
    method = auth_service.request_password_reset(db, body.email)
    what = {"link": "a reset link", "otp": "a 6-digit code", "both": "a 6-digit code and a reset link"}[method]
    return {"ok": True, "method": method, "message": f"If an account exists for that email, we have sent {what}."}


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    _limit(request, "reset")
    auth_service.reset_password(db, body.token, body.new_password)
    return {"ok": True}


@router.post("/reset-password-code")
def reset_password_code(body: ResetWithCodeRequest, request: Request, db: Session = Depends(get_db)):
    _limit(request, "reset")
    auth_service.reset_password_with_otp(db, body.email, body.code, body.new_password)
    return {"ok": True}


@router.get("/sessions")
def sessions(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    cur = token_digest(session_token(request) or "")
    rows = db.scalars(select(DbSession).where(DbSession.user_id == user.id).order_by(DbSession.created_at.desc()))
    return [{"createdAt": s.created_at.isoformat(), "expiresAt": s.expires_at.isoformat(), "userAgent": s.user_agent, "current": s.id == cur} for s in rows]


@router.delete("/sessions")
def revoke_others(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"revoked": auth_service.revoke_other_sessions(db, user.id, session_token(request))}
