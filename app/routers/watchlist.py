from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import User
from ..services import watchlist_service as svc

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


class WatchBody(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    market: Optional[str] = Field(default=None, pattern="^(STOCK|US|CRYPTO)$")
    name: Optional[str] = Field(default=None, max_length=120)


@router.get("")
def list_watchlist(sort: str = Query("added", pattern="^(added|symbol|change|price)$"), market: Optional[str] = Query(None, pattern="^(STOCK|US|CRYPTO)$"),
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"items": svc.watchlist_with_quotes(db, user.id, sort, market)}


@router.post("", status_code=201)
def add(body: WatchBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    it = svc.add_watch(db, user.id, body.symbol, body.market, body.name)
    return {"symbol": it.symbol, "market": it.market, "name": it.name}


@router.delete("/{symbol}", status_code=204)
def remove(symbol: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.remove_watch(db, user.id, symbol)
