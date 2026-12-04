"""Registration, login, cookie-session lifecycle, password change/reset."""
from __future__ import annotations

import hmac
import logging
import secrets
import smtplib
import socket
import ssl
import threading
from datetime import timedelta
from decimal import Decimal
from email.message import EmailMessage
from email.utils import formataddr

from sqlalchemy import delete, select
from sqlalchemy.orm import Session as DBSession

from ..config import settings
from ..database import utcnow
from ..models.tables import PasswordResetOtp, PasswordResetToken, Session, User, UserProfile
from ..security import hash_password, new_token, token_digest, verify_password
from . import email_config, google_config
from .errors import AppError, Conflict, ValidationFailed
from .trading_engine import ensure_accounts

log = logging.getLogger(__name__)
_DUMMY_HASH = hash_password("not-a-real-password")  # constant-time-ish login for unknown emails


class AuthError(AppError):
    status_code = 401


def register(db: DBSession, email: str, full_name: str, password: str) -> User:
    email = email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise Conflict("An account with that email already exists.")
    user = User(email=email, full_name=full_name.strip(), password_hash=hash_password(password), role="user")
    user.profile = UserProfile()
    db.add(user)
    db.flush()
    ensure_accounts(db, user.id)
    db.commit()
    return user


def authenticate(db: DBSession, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    ok = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        raise AuthError("Incorrect email or password.")
    if not user.is_active:
        raise AuthError("This account has been disabled. Contact an administrator.", 403)
    user.last_login_at = utcnow()
    db.commit()
    return user


def create_session(db: DBSession, user: User, user_agent: str | None = None) -> str:
    token = new_token()
    db.add(Session(id=token_digest(token), user_id=user.id, expires_at=utcnow() + timedelta(days=settings.SESSION_DAYS),
                   user_agent=(user_agent or "")[:255] or None))
    db.commit()
    return token


def user_from_token(db: DBSession, token: str | None) -> User | None:
    if not token:
        return None
    s = db.get(Session, token_digest(token))
    if not s:
        return None
    if s.expires_at < utcnow():
        db.delete(s)
        db.commit()
        return None
    u = db.get(User, s.user_id)
    return u if u and u.is_active else None


def destroy_session(db: DBSession, token: str | None) -> None:
    if token:
        db.execute(delete(Session).where(Session.id == token_digest(token)))
        db.commit()


def revoke_other_sessions(db: DBSession, user_id: int, keep_token: str | None) -> int:
    keep = token_digest(keep_token) if keep_token else None
    q = delete(Session).where(Session.user_id == user_id)
    if keep:
        q = q.where(Session.id != keep)
    n = db.execute(q).rowcount
    db.commit()
    return n


def change_password(db: DBSession, user: User, current: str, new: str, keep_token: str | None) -> None:
    if not verify_password(current, user.password_hash):
        raise AuthError("Current password is incorrect.", 400)
    if verify_password(new, user.password_hash):
        raise ValidationFailed("Choose a password different from your current one.")
    user.password_hash, user.must_change_password = hash_password(new), False
    db.commit()
    revoke_other_sessions(db, user.id, keep_token)


# ----------------------------------------------------------------- reset flow
OTP_MAX_ATTEMPTS = 5
_GENERIC_BAD_CODE = "That code is wrong or has expired. Check the email, or request a new code."


def _otp_digest(user_id: int, code: str) -> str:
    return token_digest(f"otp:{user_id}:{code}")   # bound to the user, so one user's code can never unlock another account


def request_password_reset(db: DBSession, email: str) -> str:
    """Emails a reset link and/or a 6-digit code (the administrator picks which in Admin → Email & Reset).

    Never reveals whether the address has an account: it always returns normally. Returns the configured method (link | otp | both), which is
    not secret, so the page can show a code box when needed. The link is built ONLY from the admin-saved site address (or APP_BASE_URL) —
    never from request headers, which an attacker could forge to point a victim's reset email at their own site."""
    cfg = email_config.effective(db)
    user = db.scalar(select(User).where(User.email == email.strip().lower(), User.is_active.is_(True)))
    if not user or not cfg.enabled:
        return cfg.method
    now = utcnow()
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)))   # newest request wins
    db.execute(delete(PasswordResetOtp).where(PasswordResetOtp.user_id == user.id))
    link = otp = None
    expires = now + timedelta(minutes=cfg.minutes)
    if cfg.method in ("link", "both"):
        raw = new_token()
        db.add(PasswordResetToken(user_id=user.id, token_hash=token_digest(raw), expires_at=expires))
        link = f"{(cfg.base_url or settings.APP_BASE_URL).rstrip('/')}/#/reset-password?token={raw}"
    if cfg.method in ("otp", "both"):
        otp = f"{secrets.randbelow(1_000_000):06d}"
        db.add(PasswordResetOtp(user_id=user.id, code_hash=_otp_digest(user.id, otp), expires_at=expires))
    db.commit()
    _send_reset_email(user.email, link, otp, cfg)
    return cfg.method


def reset_password(db: DBSession, raw_token: str, new_password: str) -> None:
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_digest(raw_token)))
    if not row or row.used_at is not None or row.expires_at < utcnow():
        raise ValidationFailed("This reset link is invalid or has expired. Request a new one.")
    user = db.get(User, row.user_id)
    _apply_new_password(db, user, new_password)
    row.used_at = utcnow()
    db.execute(delete(PasswordResetOtp).where(PasswordResetOtp.user_id == user.id))
    db.commit()


def reset_password_with_otp(db: DBSession, email: str, code: str, new_password: str) -> None:
    """Checks the emailed 6-digit code. Five wrong guesses burn the code, so it cannot be brute-forced."""
    user = db.scalar(select(User).where(User.email == email.strip().lower(), User.is_active.is_(True)))
    row = db.scalar(select(PasswordResetOtp).where(PasswordResetOtp.user_id == user.id, PasswordResetOtp.used_at.is_(None))
                    .order_by(PasswordResetOtp.id.desc())) if user else None
    if not user or not row or row.expires_at < utcnow() or row.attempts >= OTP_MAX_ATTEMPTS:
        verify_password("x", _DUMMY_HASH)   # keep timing similar for unknown emails
        raise ValidationFailed(_GENERIC_BAD_CODE)
    if not hmac.compare_digest(row.code_hash, _otp_digest(user.id, "".join(ch for ch in code if ch.isdigit()))):
        row.attempts += 1
        db.commit()
        raise ValidationFailed(_GENERIC_BAD_CODE)
    _apply_new_password(db, user, new_password)
    row.used_at = utcnow()
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
    db.commit()


def _apply_new_password(db: DBSession, user: User, new_password: str) -> None:
    user.password_hash, user.must_change_password = hash_password(new_password), False
    db.execute(delete(Session).where(Session.user_id == user.id))   # sign out everywhere


def _build_reset_message(to: str, link: str | None = None, otp: str | None = None, minutes: int | None = None,
                         from_addr: str | None = None, from_name: str = "TradeLens") -> EmailMessage:
    minutes = minutes or settings.RESET_TOKEN_MINUTES
    msg = EmailMessage()
    msg["Subject"] = "Your TradeLens password reset code" if otp and not link else "Reset your TradeLens password"
    msg["From"], msg["To"] = formataddr((from_name, from_addr or settings.EMAIL_FROM)), to
    text = [f"Hi,\n\nWe received a request to reset your TradeLens password. It is valid for {minutes} minutes."]
    if otp:
        text.append(f"Your 6-digit code: {otp}\nEnter it on the reset page together with your new password.")
    if link:
        text.append(f"{'Or open' if otp else 'Open'} this link to choose a new password:\n{link}")
    text.append("If you did not ask for this, you can ignore this email — your password will not change.\n\nTradeLens")
    msg.set_content("\n\n".join(text))
    code_html = (f'<p style="margin:20px 0 6px">Your 6-digit code:</p><p style="font-size:32px;letter-spacing:8px;font-weight:700;margin:0 0 20px;'
                 f'font-family:Consolas,monospace">{otp}</p>') if otp else ""
    link_html = (f'<p style="margin:24px 0"><a href="{link}" style="background:#1a6cf0;color:#fff;text-decoration:none;padding:12px 22px;border-radius:8px;'
                 f'font-weight:600">Choose a new password</a></p><p style="font-size:13px;color:#5d6b86">Button not working? Paste this address into your browser:'
                 f'<br><span style="word-break:break-all">{link}</span></p>') if link else ""
    msg.add_alternative(
        f"""<div style="font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:auto;padding:24px;color:#1b2333">
<h2 style="margin:0 0 12px">Reset your password</h2>
<p>We received a request to reset your TradeLens password. It is valid for {minutes} minutes.</p>{code_html}{link_html}
<p style="font-size:13px;color:#5d6b86">If you did not ask for this, ignore this email — your password will not change.</p></div>""", subtype="html")
    return msg


def smtp_deliver(msg: EmailMessage, cfg: "email_config.Effective | None" = None) -> None:
    """Sends one message through the SMTP server. Raises on any failure (callers decide how to report it).
    ``cfg`` comes from Admin → Email & Reset; without it the SMTP_* environment values are used.
    Security 'ssl' = implicit TLS (port 465); 'starttls' = the server must offer STARTTLS before credentials are sent; 'none' = plain (local relays only)."""
    if cfg:
        host, port, security, user, pw = cfg.host, cfg.port, cfg.security, cfg.username, cfg.password
    else:
        host, port, user, pw = settings.SMTP_HOST, settings.SMTP_PORT, settings.SMTP_USERNAME, settings.SMTP_PASSWORD
        security = "ssl" if port == 465 else "starttls"
    ctx = ssl.create_default_context()
    server = smtplib.SMTP_SSL(host, port, timeout=20, context=ctx) if security == "ssl" else smtplib.SMTP(host, port, timeout=20)
    with server as s:
        s.ehlo()
        if security == "starttls":
            if s.has_extn("starttls"):
                s.starttls(context=ctx)
                s.ehlo()
            elif user:
                raise smtplib.SMTPNotSupportedError("The server does not offer STARTTLS, so the password would travel unencrypted. Use port 587 (STARTTLS) or 465 (SSL).")
        if user:
            s.login(user, pw)
        s.send_message(msg)


def friendly_smtp_error(e: Exception) -> str:
    """Turns an SMTP failure into a sentence an administrator can act on."""
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "The mail server rejected the username/password. Gmail needs a 16-character App Password (2-Step Verification must be on), not the normal password."
    if isinstance(e, smtplib.SMTPSenderRefused):
        return "The mail server refused the From address. Use the same address as the username, or one the provider allows."
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient address."
    if isinstance(e, smtplib.SMTPNotSupportedError):
        return str(e)
    if isinstance(e, (TimeoutError, socket.timeout)):
        return "Timed out reaching the mail server. Check the host and port, and that the network allows outgoing mail."
    if isinstance(e, (ConnectionRefusedError, socket.gaierror, OSError)) and not isinstance(e, ssl.SSLError):
        return f"Could not connect to the mail server ({e.__class__.__name__}: {e}). Check the host name and port."
    if isinstance(e, ssl.SSLError):
        return "The secure connection failed. Port 465 needs 'SSL', port 587 needs 'STARTTLS' — check the Security setting."
    return f"{e.__class__.__name__}: {e}"


def _deliver_reset(to: str, link: str | None, otp: str | None, cfg: "email_config.Effective") -> None:
    from ..database import SessionLocal

    try:
        smtp_deliver(_build_reset_message(to, link, otp, cfg.minutes, cfg.from_addr, cfg.from_name), cfg)
        ok, detail = True, f"Reset email delivered to the mail server for {to}."
        log.info("Password reset email sent to %s via %s:%s", to, cfg.host, cfg.port)
    except Exception as e:  # never include the link/code in logs
        ok, detail = False, f"Could not send to {to}: {friendly_smtp_error(e)}"
        log.error("COULD NOT SEND the password reset email to %s via %s:%s — %s: %s", to, cfg.host, cfg.port, e.__class__.__name__, e)
    try:
        with SessionLocal() as db:   # the admin sees this on the Email & Reset page
            email_config.record_send(db, ok, detail)
            db.commit()
    except Exception:
        log.exception("Could not record the email delivery result")


def _send_reset_email(to: str, link: str | None, otp: str | None, cfg: "email_config.Effective") -> None:
    if cfg.host:
        threading.Thread(target=_deliver_reset, args=(to, link, otp, cfg), daemon=True).start()   # the request must not wait on a slow mail server
    elif settings.ENVIRONMENT == "development":
        log.warning("DEV ONLY (no SMTP configured) — password reset for %s: link=%s code=%s", to, link, otp)
    else:
        log.error("Password reset requested but SMTP is not configured (Admin → Email & Reset); no email sent.")


# ------------------------------------------------------------ sign in with Google
def _verify_google_token(credential: str, client_id: str) -> dict:
    """Checks a Google ID token with Google's own tokeninfo endpoint (signature, expiry) and then our own audience/issuer/email checks."""
    import httpx

    try:
        r = httpx.get("https://oauth2.googleapis.com/tokeninfo", params={"id_token": credential}, timeout=10)
    except httpx.HTTPError as e:
        raise AuthError("Could not reach Google to verify the sign-in. Check your internet connection and try again.", 503) from e
    if r.status_code != 200:
        raise AuthError("Google sign-in could not be verified. Please try again.")
    info = r.json()
    if info.get("aud") != client_id or info.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise AuthError("Google sign-in was issued for a different application.")
    if str(info.get("email_verified")).lower() != "true" or not info.get("email"):
        raise AuthError("Your Google account's email address is not verified.")
    return info


def login_with_google(db: DBSession, credential: str) -> User:
    client_id = google_config.active_client_id(db)   # saved in Admin → Google Login, or the GOOGLE_CLIENT_ID environment fallback
    if not client_id:
        raise ValidationFailed("Sign in with Google is not set up on this server.")
    info = _verify_google_token(credential, client_id)
    email = info["email"].strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:   # first visit: create the account exactly like a normal registration (random unusable password)
        name = " ".join(str(info.get("name") or email.split("@")[0]).split())[:120] or "Trader"
        user = User(email=email, full_name=name, password_hash=hash_password(new_token()), role="user")
        user.profile = UserProfile()
        db.add(user)
        db.flush()
        ensure_accounts(db, user.id)
    if not user.is_active:
        raise AuthError("This account has been disabled. Contact an administrator.", 403)
    user.last_login_at = utcnow()
    db.commit()
    return user


# ------------------------------------------------------------ admin bootstrap
def bootstrap_admin(db: DBSession) -> None:
    """Creates the first admin ONLY from explicit env config (ADMIN_EMAIL + ADMIN_PASSWORD),
    and forces a password change at first login. There is no built-in default account."""
    if db.scalar(select(User).where(User.role == "admin")):
        return
    if not (settings.ADMIN_EMAIL and settings.ADMIN_PASSWORD):
        log.warning("No admin account exists. Set ADMIN_EMAIL and ADMIN_PASSWORD in .env (or run scripts/create_admin.py).")
        return
    # The login form validates emails strictly; an admin address it would reject could never sign in.
    from email_validator import EmailNotValidError, validate_email

    try:
        validate_email(settings.ADMIN_EMAIL, check_deliverability=False)
    except EmailNotValidError as e:
        log.error("ADMIN_EMAIL %r is not a valid email address (%s) — admin NOT created. Use e.g. admin@example.com.", settings.ADMIN_EMAIL, e)
        return
    if len(settings.ADMIN_PASSWORD) < settings.MIN_PASSWORD_LENGTH:
        log.error("ADMIN_PASSWORD is shorter than %d characters — admin NOT created.", settings.MIN_PASSWORD_LENGTH)
        return
    admin = User(email=settings.ADMIN_EMAIL.strip().lower(), full_name="Administrator", password_hash=hash_password(settings.ADMIN_PASSWORD),
                 role="admin", must_change_password=True)
    admin.profile = UserProfile(onboarding_completed=True)
    db.add(admin)
    db.flush()
    ensure_accounts(db, admin.id)
    db.commit()
    log.warning("Bootstrap admin %s created; password change is required at first login.", admin.email)
