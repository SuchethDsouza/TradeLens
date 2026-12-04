from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import current_user
from ..models.enums import Market, OrderType, Side
from ..models.tables import User
from ..services import trading_engine
from ..services.errors import ValidationFailed
from ..services.serializers import account_dict, d, order_dict

router = APIRouter(prefix="/api/trading", tags=["trading"])


class OrderRequest(BaseModel):
    """NOTE: there is intentionally no `price` field for market orders — the server prices them.
    `limit_price` is the user's LIMIT price or STOP trigger, never an execution price."""

    symbol: str = Field(min_length=1, max_length=30)
    side: Side
    order_type: OrderType = OrderType.MARKET
    quantity: Decimal = Field(gt=0)
    limit_price: Optional[Decimal] = Field(default=None, gt=0)
    market: Optional[Market] = None
    stop_loss: Optional[Decimal] = Field(default=None, gt=0)    # BUY only: auto-sell level below the price
    take_profit: Optional[Decimal] = Field(default=None, gt=0)  # BUY only: auto-sell level above the price
    product: Optional[str] = Field(default=None, max_length=4)  # CNC = delivery (default), MIS = intraday (Indian stocks only)
    client_request_id: str = Field(min_length=1, max_length=64)


@router.post("/orders", status_code=201)
def place_order(body: OrderRequest, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order, replay = trading_engine.place_order(
        db, user.id, symbol=body.symbol, side=body.side.value, order_type=body.order_type.value, quantity=body.quantity,
        limit_price=body.limit_price, market=body.market.value if body.market else None, client_request_id=body.client_request_id,
        stop_loss=body.stop_loss, take_profit=body.take_profit, product=body.product)
    if replay:
        response.status_code = 200  # idempotent replay: same order returned, nothing executed twice
    return {"order": order_dict(order), "replayed": replay}


class CloseRequest(BaseModel):
    symbol: str
    client_request_id: str = Field(min_length=1, max_length=64)


@router.post("/positions/close")
def close_position(body: CloseRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order, replay = trading_engine.close_position(db, user.id, symbol=body.symbol, client_request_id=body.client_request_id)
    return {"order": order_dict(order), "replayed": replay}


class ProtectionRequest(BaseModel):
    """Both levels are replaced together; send null to remove one."""

    stop_loss: Optional[Decimal] = Field(default=None, gt=0)
    take_profit: Optional[Decimal] = Field(default=None, gt=0)


@router.put("/positions/{symbol}/protection")
def set_protection(symbol: str, body: ProtectionRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    pos = trading_engine.set_protection(db, user.id, symbol=symbol, stop_loss=body.stop_loss, take_profit=body.take_profit)
    return {"symbol": pos.symbol, "stopLoss": d(pos.stop_loss), "takeProfit": d(pos.take_profit)}


@router.get("/accounts")
def accounts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = trading_engine.ensure_accounts(db, user.id)
    db.commit()
    return [{**account_dict(a), "feeRate": str(trading_engine.fee_rate(a.market)),
             "maxOrderQty": str(trading_engine.max_order_qty(a.market)), "wholeUnits": a.market in ("STOCK", "US"),
             **({"intraday": trading_engine.intraday_config()} if a.market == "STOCK" else {})} for a in rows]


class ResetRequest(BaseModel):
    confirm: bool = False


@router.post("/accounts/{market}/reset")
def reset(market: str, body: ResetRequest, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not body.confirm:
        raise ValidationFailed("Resetting deletes this wallet's orders, positions and history. Send confirm=true to proceed.")
    return account_dict(trading_engine.reset_account(db, user.id, market.upper()))
