"""FastAPI dependencies: DB session, current user, role checks."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .database import get_db
from .models.tables import User
from .services import auth_service

COOKIE_NAME = "tradelens_session"


def session_token(request: Request) -> str | None:
    return request.cookies.get(COOKIE_NAME)


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    return auth_service.user_from_token(db, session_token(request))


def user_allow_password_change(user: User | None = Depends(optional_user)) -> User:
    if not user:
        raise HTTPException(401, "Please log in to continue.")
    return user


def current_user(user: User = Depends(user_allow_password_change)) -> User:
    """Every private route uses this. Accounts flagged must_change_password are locked to the
    change-password endpoint until they pick a new password (server-side, not just in the UI)."""
    if user.must_change_password:
        raise HTTPException(403, "You must change your password before continuing.", headers={"X-Password-Change-Required": "1"})
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "This action requires an administrator account.")
    return user
