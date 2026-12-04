from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import User
from ..services import trading_engine

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


@router.get("/summary")
def summary(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One block per wallet (INR for stocks, USDT for crypto). Wallets are never added together."""
    return {"accounts": trading_engine.get_summary(db, user.id)}


@router.get("/positions")
def positions(market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"items": trading_engine.public_positions(db, user.id, market)}
