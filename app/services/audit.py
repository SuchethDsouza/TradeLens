"""Administrative activity log (one table, written by every admin action and by admin sign-ins). Never stores secrets."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models.tables import AdminAuditEvent, User


def log(db: Session, admin_id: int | None, action: str, target: int | None = None, detail: str | None = None) -> None:
    """Adds the event to the session; the caller commits (so the log and the action succeed or fail together)."""
    db.add(AdminAuditEvent(admin_id=admin_id, action=action[:50], target_user_id=target, detail=(detail or "")[:500] or None))


def log_if_admin(db: Session, user: User, action: str, detail: str | None = None) -> None:
    if user.role == "admin":
        log(db, user.id, action, None, detail)
        db.commit()
