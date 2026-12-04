from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import Announcement, JournalTrade, User, WatchlistItem
from ..services import analytics_service, journal_service, trading_engine, watchlist_service
from ..services.serializers import order_dict
from sqlalchemy import func

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Light aggregate of the user's OWN stored data. Live market data is fetched separately
    (/api/market/*) so a slow provider never blocks the portfolio."""
    orders, _ = trading_engine.list_orders(db, user.id, page=1, page_size=5)
    recent_j = db.scalars(select(JournalTrade).where(JournalTrade.user_id == user.id).order_by(JournalTrade.id.desc()).limit(5)).all()
    j = analytics_service.journal_analytics(db, user.id)
    return {
        "accounts": trading_engine.get_summary(db, user.id),
        "recentOrders": [order_dict(o) for o in orders],
        "recentJournal": [journal_service.trade_dict(t) for t in recent_j],
        "journalOverview": j["overview"],
        "watchlistCount": db.scalar(select(func.count()).select_from(WatchlistItem).where(WatchlistItem.user_id == user.id)) or 0,
        "recentInstruments": watchlist_service.recent_list(db, user.id),
    }


@router.get("/announcements")
def announcements(limit: int = Query(3, ge=1, le=50), user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Announcement).where(Announcement.active.is_(True)).order_by(Announcement.id.desc()).limit(limit))
    return {"items": [{"id": a.id, "title": a.title, "message": a.message, "level": a.level, "createdAt": a.created_at.isoformat()} for a in rows]}
