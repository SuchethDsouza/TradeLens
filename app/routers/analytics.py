from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import User
from ..services import analytics_service as svc

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/journal")
def journal(market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.journal_analytics(db, user.id, market)


@router.get("/account/{market}")
def account(market: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.account_analytics(db, user.id, market.upper())
