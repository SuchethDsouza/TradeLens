"""What an administrator sent to the signed-in user. Every query is scoped to the caller's own rows."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..database import get_db, utcnow
from ..dependencies import current_user
from ..models.tables import User, UserNotification
from ..services.errors import NotFound

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def _row(n: UserNotification) -> dict:
    return {"id": n.id, "title": n.title, "message": n.message, "category": n.category, "createdAt": n.created_at.isoformat(), "read": n.read_at is not None}


def _unread(db: Session, user_id: int) -> int:
    return db.scalar(select(func.count()).select_from(UserNotification).where(UserNotification.user_id == user_id, UserNotification.read_at.is_(None))) or 0


@router.get("")
def list_notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(UserNotification).where(UserNotification.user_id == user.id).order_by(UserNotification.id.desc()).limit(50))
    return {"items": [_row(n) for n in rows], "unread": _unread(db, user.id)}


@router.get("/unread-count")
def unread_count(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"unread": _unread(db, user.id)}


@router.post("/read-all")
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(update(UserNotification).where(UserNotification.user_id == user.id, UserNotification.read_at.is_(None)).values(read_at=utcnow()))
    db.commit()
    return {"unread": 0}


@router.post("/{nid}/read")
def mark_read(nid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.scalar(select(UserNotification).where(UserNotification.id == nid, UserNotification.user_id == user.id))
    if not n:
        raise NotFound("Notification not found.")
    if n.read_at is None:
        n.read_at = utcnow()
        db.commit()
    return {"unread": _unread(db, user.id)}
