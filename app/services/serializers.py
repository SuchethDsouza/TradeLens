"""Row -> JSON-safe dict helpers. Decimals are emitted as strings so the browser never
receives a lossy float for a balance, price or P&L figure."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal


def d(v: Decimal | None) -> str | None:
    """Canonical string: no exponent, no trailing zeros ('60000', '0.12'), whatever the source of the Decimal."""
    if v is None:
        return None
    v = v.normalize() if v != 0 else Decimal(0)
    return format(v, "f")


def t(v: datetime | None) -> str | None:
    return None if v is None else v.isoformat()


def order_dict(o) -> dict:
    return {
        "id": o.id, "market": o.market, "symbol": o.symbol, "side": o.side, "orderType": o.order_type,
        "quantity": d(o.quantity), "limitPrice": d(o.limit_price), "status": o.status,
        "executedPrice": d(o.executed_price), "value": d(o.value), "fee": d(o.fee), "realizedPnl": d(o.realized_pnl),
        "entryPriceAtClose": d(o.entry_price_at_close), "note": o.note,
        "stopLoss": d(o.stop_loss), "takeProfit": d(o.take_profit), "trigger": o.trigger, "closedQty": d(o.closed_qty), "product": o.product or "CNC", "journalTradeId": o.journal_trade_id,
        "createdAt": t(o.created_at), "executedAt": t(o.executed_at),
    }


def account_dict(a) -> dict:
    return {
        "id": a.id, "market": a.market, "currency": a.currency, "initialBalance": d(a.initial_balance),
        "cash": d(a.cash_balance), "realizedPnl": d(a.realized_pnl), "totalFees": d(a.total_fees), "resetCount": a.reset_count,
    }
