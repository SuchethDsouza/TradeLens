from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import PriceAlert, User
from ..services import watchlist_service as svc

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class AlertBody(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    market: Optional[str] = Field(default=None, pattern="^(STOCK|US|CRYPTO)$")
    direction: str = Field(pattern="^(?i)(ABOVE|BELOW)$")
    target_price: Decimal = Field(gt=0)


@router.get("")
def list_alerts(market: Optional[str] = Query(None, pattern="^(STOCK|US|CRYPTO)$"), user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(PriceAlert).where(PriceAlert.user_id == user.id)
    if market:
        q = q.where(PriceAlert.market == market)
    rows = db.scalars(q.order_by(PriceAlert.id.desc()).limit(200))
    return {"items": [svc.alert_dict(a) for a in rows]}


@router.post("", status_code=201)
def create(body: AlertBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.alert_dict(svc.create_alert(db, user.id, body.symbol, body.market, body.direction, body.target_price))


@router.get("/unseen")
def unseen(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Triggered alerts the browser has not shown yet (the scheduler fires them server-side)."""
    rows = db.scalars(select(PriceAlert).where(PriceAlert.user_id == user.id, PriceAlert.status == "TRIGGERED", PriceAlert.seen.is_(False)))
    items = [svc.alert_dict(a) for a in rows]
    return {"items": items}


@router.post("/ack", status_code=204)
def ack(user: User = Depends(current_user), db: Session = Depends(get_db)):
    for a in db.scalars(select(PriceAlert).where(PriceAlert.user_id == user.id, PriceAlert.status == "TRIGGERED", PriceAlert.seen.is_(False))):
        a.seen = True
    db.commit()


@router.delete("/{alert_id}", status_code=204)
def delete(alert_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.delete_alert(db, user.id, alert_id)
