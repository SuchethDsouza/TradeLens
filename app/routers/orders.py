from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.tables import Order, User
from ..services import trading_engine
from ..services.errors import NotFound
from ..services.serializers import order_dict

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("")
def list_orders(market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), status: str | None = Query(None, pattern="^(?i)(PENDING|FILLED|CANCELLED|REJECTED)$"),
                page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows, total = trading_engine.list_orders(db, user.id, market=market, status=status, page=page, page_size=page_size)
    return {"items": [order_dict(o) for o in rows], "total": total, "page": page, "pageSize": page_size}


@router.get("/history")
def trade_history(market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), side: str | None = Query(None, pattern="^(?i)(BUY|SELL)$"),
                  result: str | None = Query(None, pattern="^(?i)(WIN|LOSS|BREAKEVEN)$"), q: str | None = Query(None, max_length=30),
                  sort: str = Query("newest", pattern="^(newest|oldest)$"), page: int = Query(1, ge=1), page_size: int = Query(15, ge=1, le=100),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Executed paper trades only (never journal entries)."""
    rows, total = trading_engine.list_history(db, user.id, market=market, side=side, result=result, q=q, sort=sort, page=page, page_size=page_size)
    return {"items": rows, "total": total, "page": page, "pageSize": page_size}


@router.get("/export.csv")
def export_csv(market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), user: User = Depends(current_user), db: Session = Depends(get_db)):
    from datetime import date

    tag = {"STOCK": "india", "US": "us", "CRYPTO": "crypto"}.get(market or "", "all-markets")
    return Response(trading_engine.export_fills_csv(db, user.id, market), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="tradelens-orders-{tag}-{date.today().isoformat()}.csv"'})


@router.get("/export.xlsx")
def export_xlsx(market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), user: User = Depends(current_user), db: Session = Depends(get_db)):
    from datetime import date

    from ..services import orders_export

    tag = {"STOCK": "india", "US": "us", "CRYPTO": "crypto"}.get(market or "", "all-markets")
    try:
        data = orders_export.to_xlsx(trading_engine.export_fills(db, user.id, market), market)
    except ImportError:
        return Response("Excel export needs the 'openpyxl' package: run  pip install openpyxl  and restart the server (or download the CSV instead).", status_code=501)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="tradelens-orders-{tag}-{date.today().isoformat()}.xlsx"'})


@router.get("/{order_id}")
def get_order(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    o = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not o:
        raise NotFound("Order not found.")
    return order_dict(o)


@router.delete("/{order_id}")
def cancel(order_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return order_dict(trading_engine.cancel_order(db, user.id, order_id))


class OrderProtectionRequest(BaseModel):
    """Both levels are replaced together; send null to remove one."""

    stop_loss: Optional[Decimal] = Field(default=None, gt=0)
    take_profit: Optional[Decimal] = Field(default=None, gt=0)


@router.put("/{order_id}/protection")
def set_protection(order_id: int, body: OrderProtectionRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return order_dict(trading_engine.set_order_protection(db, user.id, order_id, stop_loss=body.stop_loss, take_profit=body.take_profit))
