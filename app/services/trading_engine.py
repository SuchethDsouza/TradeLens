"""Paper-trading engine: orders, fills, positions, and the pending-order processor.

Execution model (see README "How paper trading works"):

* Every order uses VIRTUAL money only. Nothing is ever sent to Yahoo Finance or Binance.
* The execution price always comes from the server's market-data provider
  (services/pricing.py); a price sent by the browser is ignored.
* MARKET   -> fills immediately at the latest server price. While the market is CLOSED it is QUEUED as PENDING and
              fills at the first live price after the market opens (like a real broker's after-market order).
* LIMIT    -> stored PENDING; fills when price <= limit (buy) / >= limit (sell), at the
              observed price (limit or better).
* STOP     -> stop-loss. Stored PENDING; once price crosses the trigger it fills at the
              observed price, which can be WORSE than the trigger after a gap.
* STOP LOSS / TAKE PROFIT -> attached to a position (or to a BUY order, applied when it fills). When the
              server price crosses the level the WHOLE position is sold at the observed price (a gap can fill
              worse than the stop) and the sell order is labelled trigger=STOP_LOSS / TAKE_PROFIT. Whichever level
              hits first closes the position, so the other disappears with it (one-cancels-other).
* The scheduler checks pending orders every SCHEDULER_INTERVAL_SECONDS. A price that
  touches a level and reverses between two checks can be missed — this is a polling
  simulation, not an exchange matching engine. Stock orders (Indian and US) never trigger while
  the market is closed; they wait as PENDING.
* No naked selling outside Indian intraday: a SELL (market, limit or stop) must be covered by a long holding in every market.
  Short selling exists only as Indian intraday (MIS). US and Crypto have no intraday and no shorting.
* Concurrency: the write lock is taken BEFORE any balance read (database.lock_for_write),
  and (user_id, client_request_id) is unique, so double-clicks never double-fill.
"""
from __future__ import annotations

import csv
import io
import logging
import uuid
from datetime import datetime, time as dtime, timedelta, timezone
from decimal import Decimal
from typing import Callable

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal, lock_for_write, utcnow
from ..models.tables import Fill, Order, Position, TradingAccount
from . import ledger
from .errors import AppError, Conflict, MarketClosed, NotFound, PriceUnavailable, ValidationFailed
from .market_data import registry
from .pricing import execution_quote, reference_quote

log = logging.getLogger(__name__)

CURRENCY = {"STOCK": "INR", "US": "USD", "CRYPTO": "USDT"}
MARKETS = ("STOCK", "US", "CRYPTO")


def fee_rate(market: str) -> Decimal:
    return {"STOCK": settings.STOCK_FEE_RATE, "US": settings.US_FEE_RATE}.get(market, settings.CRYPTO_FEE_RATE)


def max_order_qty(market: str) -> Decimal:
    return {"STOCK": settings.STOCK_MAX_ORDER_QTY, "US": settings.US_MAX_ORDER_QTY}.get(market, settings.CRYPTO_MAX_ORDER_QTY)


def _whole(market: str) -> bool:
    return market in ("STOCK", "US")


def starting_balance(market: str) -> Decimal:
    return {"STOCK": settings.STOCK_STARTING_BALANCE, "US": settings.US_STARTING_BALANCE}.get(market, settings.CRYPTO_STARTING_BALANCE)


# ---------------------------------------------------------------- intraday (MIS)
IST = timezone(timedelta(hours=5, minutes=30))
CNC, MIS = "CNC", "MIS"


def intraday_cutoff() -> dtime:
    h, m = settings.INTRADAY_CUTOFF_HHMM.split(":")
    return dtime(int(h), int(m))


def ist_now() -> datetime:
    return datetime.now(timezone.utc).astimezone(IST)


def is_past_cutoff(now: datetime | None = None) -> bool:
    n = now or ist_now()
    return n.weekday() < 5 and n.time() >= intraday_cutoff()


def _product(p) -> str:
    return MIS if (p or "").upper() == MIS else CNC


def _lev(product: str) -> Decimal:
    return settings.INTRADAY_LEVERAGE if product == MIS else Decimal(1)


def _fee_params(market: str, product: str) -> tuple[Decimal, Decimal | None]:
    """(fee rate, per-order fee cap). Intraday: 0.03% capped at Rs 20 per order, like Zerodha."""
    if market == "STOCK" and product == MIS:
        return settings.INTRADAY_FEE_RATE, settings.INTRADAY_FEE_CAP
    return fee_rate(market), None


def intraday_config() -> dict:
    return {"leverage": str(settings.INTRADAY_LEVERAGE), "feeRate": str(settings.INTRADAY_FEE_RATE), "feeCap": str(settings.INTRADAY_FEE_CAP),
            "cutoff": settings.INTRADAY_CUTOFF_HHMM, "marginCallPct": str(settings.INTRADAY_MARGIN_CALL_PCT), "timezone": "IST"}


# ------------------------------------------------------------------ accounts
def get_or_create_account(db: Session, user_id: int, market: str) -> TradingAccount:
    acct = db.scalar(select(TradingAccount).where(TradingAccount.user_id == user_id, TradingAccount.market == market))
    if acct:
        return acct
    bal = starting_balance(market)
    acct = TradingAccount(user_id=user_id, market=market, currency=CURRENCY[market], initial_balance=bal, cash_balance=bal)
    db.add(acct)
    try:
        db.flush()
    except IntegrityError:  # created concurrently by another request
        db.rollback()
        acct = db.scalar(select(TradingAccount).where(TradingAccount.user_id == user_id, TradingAccount.market == market))
    return acct


def ensure_accounts(db: Session, user_id: int) -> list[TradingAccount]:
    return [get_or_create_account(db, user_id, m) for m in MARKETS]


# -------------------------------------------------------------------- helpers
def _find_by_request(db: Session, user_id: int, rid: str) -> Order | None:
    return db.scalar(select(Order).where(Order.user_id == user_id, Order.client_request_id == rid))


def _check_replay(o: Order, symbol: str, side: str, qty: Decimal, otype: str) -> None:
    if (o.symbol, o.side, o.quantity, o.order_type) != (symbol, side, qty, otype):
        raise Conflict("This request id was already used for a different order. Please retry.")


def _position(db: Session, account_id: int, symbol: str) -> Position | None:
    return db.scalar(select(Position).where(Position.account_id == account_id, Position.symbol == symbol))


def _mix_msg(sym: str, held: str) -> str:
    return (f"You already hold {sym} as an {'intraday (MIS)' if held == MIS else 'Invest'} position. "
            f"Close it first before trading {sym} as {'Invest' if held == MIS else 'intraday'}.")


def _sellable(db, account, sym: str, exclude_order_id: int | None = None) -> Decimal:
    """Invest (CNC) shares of `sym` the user can still sell: the long holding minus what other pending delivery sells already commit."""
    held = _position(db, account.id, sym)
    have = held.quantity if held and held.quantity > 0 and _product(held.product) == CNC else ledger.ZERO
    committed = ledger.ZERO
    for o in db.scalars(select(Order).where(Order.account_id == account.id, Order.symbol == sym, Order.side == "SELL", Order.status == "PENDING",
                                            or_(Order.product.is_(None), Order.product == CNC))):
        if o.id != exclude_order_id:
            committed += o.quantity
    return max(have - committed, ledger.ZERO)


def _no_naked_delivery_sell(sym: str, qty: Decimal, sellable: Decimal, market: str = "STOCK") -> None:
    """Invest (delivery) sells must be covered by holdings. Applies to every market: Indian, US and Crypto."""
    if qty <= sellable:
        return
    label = "shares" if _whole(market) else "coins"
    msg = f"You can only sell {sym} {label} you already hold under Invest (you can sell up to {sellable.normalize():f}). "
    if market == "STOCK":
        msg += f"Selling {label} you don't own is not allowed under Invest — use Intraday to sell first and buy back the same day."
    else:
        msg += f"Short selling is not available in the {'US' if market == 'US' else 'Crypto'} market — buy {sym} first, then sell it."
    raise ValidationFailed(msg)


def _apply_fill(db: Session, account: TradingAccount, order: Order, price: Decimal, note: str | None = None) -> None:
    """Mutates cash, position, order and writes the ledger line. Caller commits."""
    pos = _position(db, account.id, order.symbol)
    prod = _product(order.product)
    if pos and _product(pos.product) != prod:  # delivery and intraday are kept apart (one position row per symbol)
        raise ValidationFailed(_mix_msg(order.symbol, _product(pos.product)))
    if prod == CNC and order.side == "SELL":  # no naked short in delivery/Invest (Indian, US and Crypto; MIS exists for Indian stocks only)
        _no_naked_delivery_sell(order.symbol, order.quantity, pos.quantity if pos and pos.quantity > 0 else ledger.ZERO, order.market)
    frate, fcap = _fee_params(order.market, prod)
    res = ledger.apply_trade(cash=account.cash_balance, pos_qty=pos.quantity if pos else ledger.ZERO,
                             pos_avg=pos.avg_entry_price if pos else ledger.ZERO, side=order.side, qty=order.quantity, price=price,
                             fee_rate=frate, whole=_whole(order.market), leverage=_lev(prod), fee_cap=fcap)
    now = utcnow()
    if res.closed_qty > 0:
        order.entry_price_at_close, order.closed_qty = res.entry_price_at_close, res.closed_qty
    opened_dir_ok = res.quantity != 0 and (order.side == "BUY") == (res.quantity > 0)  # this order opened / extended the position it leaves behind
    if res.quantity == 0:
        db.delete(pos)
        pos_obj = None
    elif pos:
        flipped = (pos.quantity > 0) != (res.quantity > 0)
        pos.quantity, pos.avg_entry_price = res.quantity, res.avg_entry_price
        pos.realized_pnl = pos.realized_pnl + res.realized_pnl
        if flipped:  # levels belonged to the old direction
            pos.stop_loss = pos.take_profit = None
            pos.opened_at = now
        pos_obj = pos
    else:
        pos_obj = Position(account_id=account.id, symbol=order.symbol, quantity=res.quantity, avg_entry_price=res.avg_entry_price,
                           realized_pnl=res.realized_pnl, opened_at=now, product=prod if prod == MIS else None,
                           leverage=_lev(prod) if prod == MIS else None)
        db.add(pos_obj)
    if pos_obj is not None and opened_dir_ok and (order.stop_loss is not None or order.take_profit is not None):
        dropped = _attach_protection(pos_obj, order, price)
        if dropped:
            note = f"{note + ' · ' if note else ''}{dropped}"

    account.cash_balance = res.cash
    account.realized_pnl = account.realized_pnl + res.realized_pnl
    account.total_fees = account.total_fees + res.fee
    order.status, order.executed_price, order.value, order.fee = "FILLED", price, res.value, res.fee
    order.realized_pnl, order.executed_at = res.realized_pnl, now
    if note:
        order.note = note
    db.flush()
    db.add(Fill(order_id=order.id, user_id=order.user_id, account_id=account.id, symbol=order.symbol, side=order.side,
                quantity=order.quantity, price=price, value=res.value, fee=res.fee, realized_pnl=res.realized_pnl,
                cash_after=res.cash, closed_qty=res.closed_qty, executed_at=now))  # 0 for opening fills; NULL only on rows from before shorting existed


def _attach_protection(pos: Position, order: Order, fill_price: Decimal) -> str | None:
    """Copies SL/TP from a filled order onto the position. A level that is already breached by the actual fill
    price (possible when a limit order fills at a better price) is NOT attached, and the order note says so.
    Long (BUY): stop-loss below / take-profit above the fill. Short (SELL): stop-loss above / take-profit below."""
    short = order.side == "SELL"
    msgs = []
    if order.stop_loss is not None:
        if (order.stop_loss > fill_price) if short else (order.stop_loss < fill_price):
            pos.stop_loss = order.stop_loss
        else:
            msgs.append(f"stop-loss {order.stop_loss} not set (not {'above' if short else 'below'} fill price {fill_price})")
    if order.take_profit is not None:
        if (order.take_profit < fill_price) if short else (order.take_profit > fill_price):
            pos.take_profit = order.take_profit
        else:
            msgs.append(f"take-profit {order.take_profit} not set (not {'below' if short else 'above'} fill price {fill_price})")
    return "; ".join(msgs).capitalize() if msgs else None


def _check_levels(sl, tp, ref: Decimal, what: str = "the current price", short: bool = False) -> None:
    if short:  # a short profits when the price falls: stop-loss ABOVE the price, take-profit BELOW it
        if sl is not None and sl <= ref:
            raise ValidationFailed(f"For a short, the stop-loss must be above {what} ({ref}).")
        if tp is not None and tp >= ref:
            raise ValidationFailed(f"For a short, the take-profit must be below {what} ({ref}).")
        if sl is not None and tp is not None and tp >= sl:
            raise ValidationFailed("Take-profit must be below the stop-loss for a short.")
        return
    if sl is not None and sl >= ref:
        raise ValidationFailed(f"Stop-loss must be below {what} ({ref}).")
    if tp is not None and tp <= ref:
        raise ValidationFailed(f"Take-profit must be above {what} ({ref}).")
    if sl is not None and tp is not None and sl >= tp:
        raise ValidationFailed("Stop-loss must be below take-profit.")


# ---------------------------------------------------------------- place order
def place_order(db: Session, user_id: int, *, symbol: str, side: str, order_type: str, quantity, client_request_id: str,
                limit_price=None, market: str | None = None, stop_loss=None, take_profit=None, product: str | None = None) -> tuple[Order, bool]:
    """Returns (order, is_replay). Raises AppError subclasses; nothing is persisted on error."""
    side, order_type = (side or "").upper(), (order_type or "MARKET").upper()
    if side not in ("BUY", "SELL"):
        raise ValidationFailed("Side must be BUY or SELL.")
    if order_type not in ("MARKET", "LIMIT", "STOP"):
        raise ValidationFailed("Order type must be MARKET, LIMIT or STOP.")
    rid = (client_request_id or "").strip()
    if not rid or len(rid) > 64:
        raise ValidationFailed("A client request id (1–64 characters) is required to prevent duplicate orders.")

    try:
        sym, mkt = registry.canonical_symbol(symbol, market)
    except AppError:
        raise
    except Exception as e:  # SymbolNotFound is a MarketDataError
        raise ValidationFailed(getattr(e, "message", "Invalid symbol.")) from e
    if sym.startswith("^"):
        raise ValidationFailed("Indices are not tradable instruments.")
    prod = (product or CNC).upper()
    if prod not in (CNC, MIS):
        raise ValidationFailed("Product must be CNC (Invest) or MIS (intraday).")
    if prod == MIS and mkt != "STOCK":
        raise ValidationFailed("Intraday (MIS) trading is available for Indian stocks only.")
    qty = ledger.normalize_quantity(mkt, quantity)
    if qty > max_order_qty(mkt):
        raise ValidationFailed(f"The maximum quantity per order is {max_order_qty(mkt).normalize():f}. Please enter a smaller quantity.")
    price_in = ledger.normalize_price(limit_price, "Limit/trigger price") if order_type != "MARKET" else None
    if order_type != "MARKET" and price_in is None:
        raise ValidationFailed("A price is required for limit and stop orders.")

    sl = ledger.normalize_price(stop_loss, "Stop-loss") if stop_loss is not None else None
    tp = ledger.normalize_price(take_profit, "Take-profit") if take_profit is not None else None

    existing = _find_by_request(db, user_id, rid)
    if existing:
        _check_replay(existing, sym, side, qty, order_type)
        return existing, True

    # Network call BEFORE taking the DB write lock.
    try:
        quote, note = execution_quote(sym, mkt)
        live = True
    except MarketClosed:  # market closed / feed delayed: accept the order and queue it as PENDING until the market opens
        quote, note, live = reference_quote(sym, mkt), None, False

    if order_type == "STOP":
        if side == "SELL" and price_in >= quote.price:
            raise ValidationFailed(f"A sell stop must be set below the current price ({quote.price}).")
        if side == "BUY" and price_in <= quote.price:
            raise ValidationFailed(f"A buy stop must be set above the current price ({quote.price}).")

    if sl is not None or tp is not None:  # levels are checked against the price the position will start from
        ref, what = (quote.price, "the current price") if order_type == "MARKET" else (price_in, "this order's price")
        _check_levels(sl, tp, ref, what, short=side == "SELL")

    lock_for_write(db)  # <-- write lock before any balance read
    existing = _find_by_request(db, user_id, rid)
    if existing:
        _check_replay(existing, sym, side, qty, order_type)
        return existing, True
    account = get_or_create_account(db, user_id, mkt)
    held_any = _position(db, account.id, sym)
    if held_any and _product(held_any.product) != prod:
        raise ValidationFailed(_mix_msg(sym, _product(held_any.product)))
    if prod == CNC and side == "SELL":  # sells must be covered by holdings already owned (market AND pending orders) in every market
        _no_naked_delivery_sell(sym, qty, _sellable(db, account, sym), mkt)
    if prod == MIS and is_past_cutoff() and _opening_qty(db, account, sym, side, qty) > 0:
        raise ValidationFailed(f"Intraday (MIS) orders that open or add to a position are not accepted after {settings.INTRADAY_CUTOFF_HHMM} IST — "
                               f"open positions are squared off automatically. You can still close an existing position.")
    if sl is not None or tp is not None:
        held = _position(db, account.id, sym)
        if held and ((side == "SELL" and held.quantity > 0) or (side == "BUY" and held.quantity < 0)):
            raise ValidationFailed("This order closes your open position, so it cannot carry a stop-loss / take-profit. "
                                   "Close the position first, or set the levels on the position itself.")

    if order_type == "MARKET":
        order = Order(user_id=user_id, account_id=account.id, market=mkt, symbol=sym, side=side, order_type="MARKET", quantity=qty,
                      stop_loss=sl, take_profit=tp, status="PENDING", client_request_id=rid, created_at=utcnow(), product=MIS if prod == MIS else None)
        _validate_funds_for_market(db, account, order, quote.price)
        if not live:  # QUEUED: market is closed. Fills at the first live price after it opens (process_pending_orders).
            _validate_pending_reserve(db, account, mkt, sym, side, qty, quote.price, prod)
            order.value = ledger.order_value(qty, quote.price)  # estimate only: lets the cash reserve count this order; overwritten at fill
            order.note = f"Queued: market closed. Will execute at the market price when it opens (last price {quote.price})."
            db.add(order)
            db.commit()
            return order, False
        db.add(order)
        db.flush()
        _apply_fill(db, account, order, quote.price, note)
        db.commit()
        return order, False

    # LIMIT / STOP -> pending
    _validate_pending(db, account, mkt, sym, side, qty, price_in, prod)
    _validate_pending_reserve(db, account, mkt, sym, side, qty, price_in, prod)
    order = Order(user_id=user_id, account_id=account.id, market=mkt, symbol=sym, side=side, order_type=order_type, quantity=qty,
                  limit_price=price_in, stop_loss=sl, take_profit=tp, status="PENDING", client_request_id=rid, created_at=utcnow(),
                  product=MIS if prod == MIS else None, note=None if live else "Queued: market closed. Will be checked once the market opens.")
    db.add(order)
    db.flush()
    if live and ledger.trigger_hit(order_type, side, price_in, quote.price):  # marketable right now
        _try_fill_pending(db, account, order, quote.price)
    db.commit()
    return order, False


def _validate_funds_for_market(db, account, order, price) -> None:
    # apply_trade enforces cash; run it as a dry check so a failure raises BEFORE any row is added.
    _dry_run(db, account, order.symbol, order.side, order.quantity, price, order.market, _product(order.product))


def _dry_run(db, account, sym, side, qty, price, mkt, prod: str = CNC) -> None:
    pos = _position(db, account.id, sym)
    frate, fcap = _fee_params(mkt, prod)
    ledger.apply_trade(cash=account.cash_balance, pos_qty=pos.quantity if pos else ledger.ZERO, pos_avg=pos.avg_entry_price if pos else ledger.ZERO,
                       side=side, qty=qty, price=price, fee_rate=frate, whole=_whole(mkt), leverage=_lev(prod), fee_cap=fcap)


def _validate_pending(db, account, mkt, sym, side, qty, price, prod: str = CNC) -> None:
    try:  # would this order be affordable if it filled at its trigger price right now?
        _dry_run(db, account, sym, side, qty, price, mkt, prod)
    except ValidationFailed as e:
        raise ValidationFailed(f"This order could not be filled at its price with your current balance/position: {e.message}") from e


def _opening_qty(db, account, sym, side, qty) -> Decimal:
    """Part of an order that OPENS / ADDS exposure (needs cash); the part that closes an opposite position needs none."""
    held = _position(db, account.id, sym)
    opposite = abs(held.quantity) if held and ((side == "SELL" and held.quantity > 0) or (side == "BUY" and held.quantity < 0)) else ledger.ZERO
    return qty - min(qty, opposite)


def _validate_pending_reserve(db, account, mkt, sym, side, qty, price, prod: str = CNC) -> None:
    """Pending orders do not hold cash, so without this a user could queue orders worth many times their balance
    (most would later be REJECTED at trigger time). Cash needed by the OTHER pending opening orders is counted here."""
    def need(sy, sd, q, px, pr):  # margin (value / leverage) + fee
        fr, cap = _fee_params(mkt, pr)
        v = ledger.order_value(_opening_qty(db, account, sy, sd, q), px)
        return ledger.margin_for(v, _lev(pr)) + ledger.fee_for(v, fr, cap)

    new_need = need(sym, side, qty, price, prod)
    if new_need <= 0:
        return
    reserved = ledger.ZERO
    for o in db.scalars(select(Order).where(Order.account_id == account.id, Order.status == "PENDING")):
        px = o.limit_price if o.limit_price is not None else (o.value / o.quantity if o.value and o.quantity else None)  # queued market orders: estimate
        if px is not None:
            reserved += need(o.symbol, o.side, o.quantity, px, _product(o.product))
    free = account.cash_balance - reserved
    if new_need > free:
        raise ValidationFailed(f"Not enough free cash: this order needs {ledger.q6(new_need)}, but {ledger.q6(max(free, ledger.ZERO))} is free "
                               f"after your other pending orders ({ledger.q6(reserved)} is already reserved for them).")


def _try_fill_pending(db: Session, account: TradingAccount, order: Order, price: Decimal) -> bool:
    """Fills a PENDING order; if the rules now forbid it (cash/holdings changed) it is REJECTED, not left dangling."""
    try:
        with db.begin_nested():
            _apply_fill(db, account, order, price)
        return True
    except ValidationFailed as e:
        order.status, order.note, order.executed_at = "REJECTED", f"Not filled at trigger: {e.message}", utcnow()
        return False


# ------------------------------------------------------------ position protection
def set_protection(db: Session, user_id: int, *, symbol: str, stop_loss=None, take_profit=None) -> Position:
    """Sets (or with None clears) the stop-loss and take-profit of an open position. Both are replaced together."""
    sym, mkt = registry.canonical_symbol(symbol)
    sl = ledger.normalize_price(stop_loss, "Stop-loss") if stop_loss is not None else None
    tp = ledger.normalize_price(take_profit, "Take-profit") if take_profit is not None else None
    try:  # network call BEFORE the write lock; plain quote so levels can also be edited while the Indian market is closed
        price = registry.provider_for_market(mkt).quote(sym).price
    except Exception as e:  # noqa: BLE001
        raise PriceUnavailable(f"No market price is available right now ({getattr(e, 'message', e)}); levels were not changed.") from e
    lock_for_write(db)
    acct = get_or_create_account(db, user_id, mkt)
    pos = _position(db, acct.id, sym)
    if not pos:
        raise NotFound("You have no open position in that instrument.")
    if sl is not None or tp is not None:
        _check_levels(sl, tp, price, short=pos.quantity < 0)
    pos.stop_loss, pos.take_profit = sl, tp
    db.commit()
    return pos


def set_order_protection(db: Session, user_id: int, order_id: int, *, stop_loss=None, take_profit=None) -> Order:
    """Sets (or with None clears) the stop-loss / take-profit carried by a PENDING order that opens a position (BUY = long, SELL = short); both are replaced together.
    They are validated against the order's own price and become the position's levels when the order fills."""
    sl = ledger.normalize_price(stop_loss, "Stop-loss") if stop_loss is not None else None
    tp = ledger.normalize_price(take_profit, "Take-profit") if take_profit is not None else None
    lock_for_write(db)
    o = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
    if not o:
        raise NotFound("Order not found.")
    if o.status != "PENDING":
        raise Conflict(f"Only pending orders can be changed (this one is {o.status}).")
    if o.limit_price is None:
        raise ValidationFailed("Stop-loss / take-profit can only be attached to a pending limit or stop order.")
    held = _position(db, o.account_id, o.symbol)
    if held and ((o.side == "SELL" and held.quantity > 0) or (o.side == "BUY" and held.quantity < 0)):
        raise ValidationFailed("This order would close your open position, so it cannot carry a stop-loss / take-profit.")
    _check_levels(sl, tp, o.limit_price, "this order's price", short=o.side == "SELL")
    o.stop_loss, o.take_profit = sl, tp
    db.commit()
    return o


# --------------------------------------------------------------------- cancel
def cancel_order(db: Session, user_id: int, order_id: int) -> Order:
    lock_for_write(db)
    o = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user_id))
    if not o:
        raise NotFound("Order not found.")
    if o.status != "PENDING":
        raise Conflict(f"Only pending orders can be cancelled (this one is {o.status}).")
    o.status, o.executed_at, o.note = "CANCELLED", utcnow(), "Cancelled by user"
    db.commit()
    return o


# ------------------------------------------------------------- pending / scheduler
def process_pending_orders(session_factory: Callable[[], Session] = SessionLocal) -> list[dict]:
    """Checks every PENDING order and every stop-loss / take-profit against fresh server-side prices. Safe to call concurrently."""
    results: list[dict] = []
    try:  # intraday first: cancel its pending orders and square positions off at the cut-off / on margin call
        results += square_off_intraday(session_factory)
    except Exception:  # noqa: BLE001 - never let this block normal pending-order processing
        log.exception("Intraday square-off pass failed")
    with session_factory() as db:
        pend = [(o.id, o.symbol, o.market) for o in db.scalars(select(Order).where(Order.status == "PENDING"))]
        guarded = [(p.id, p.symbol, a.market) for p, a in db.execute(
            select(Position, TradingAccount).join(TradingAccount, TradingAccount.id == Position.account_id)
            .where(or_(Position.stop_loss.is_not(None), Position.take_profit.is_not(None)))).all()]
    if not pend and not guarded:
        return results
    prices: dict[tuple[str, str], Decimal] = {}
    for sym, mkt in {(s, m) for _, s, m in pend} | {(s, m) for _, s, m in guarded}:
        try:
            prices[(sym, mkt)] = execution_quote(sym, mkt, for_trigger=True)[0].price
        except AppError as e:
            log.info("Pending-order check skipped for %s: %s", sym, e.message)
    for oid, sym, mkt in pend:
        price = prices.get((sym, mkt))
        if price is None:
            continue
        with session_factory() as db:
            lock_for_write(db)
            o = db.get(Order, oid)
            if not o or o.status != "PENDING" or not ledger.trigger_hit(o.order_type, o.side, o.limit_price, price):
                db.rollback()
                continue
            acct = db.get(TradingAccount, o.account_id)
            ok = _try_fill_pending(db, acct, o, price)
            db.commit()
            results.append({"orderId": oid, "symbol": sym, "side": o.side, "status": o.status, "price": str(price), "ok": ok})
    for pid, sym, mkt in guarded:  # after pending fills, so a buy that just attached a level is checked in the same pass
        price = prices.get((sym, mkt))
        if price is None:
            continue
        with session_factory() as db:
            r = _trigger_protection(db, pid, price)
            if r:
                results.append(r)
    return results


def _square_off_position(db: Session, pos_id: int, price: Decimal, reason: str, note: str) -> dict | None:
    """Closes a whole intraday position at `price` (caller holds the write lock). trigger = AUTO_SQOFF / MARGIN_CALL."""
    pos = db.get(Position, pos_id)
    if not pos or _product(pos.product) != MIS:
        db.rollback()
        return None
    acct = db.get(TradingAccount, pos.account_id)
    sym, qty, closing = pos.symbol, abs(pos.quantity), ("BUY" if pos.quantity < 0 else "SELL")
    for o in db.scalars(select(Order).where(Order.account_id == acct.id, Order.symbol == sym, Order.status == "PENDING", Order.product == MIS)):
        o.status, o.executed_at, o.note = "CANCELLED", utcnow(), "Cancelled: intraday position squared off"
    order = Order(user_id=acct.user_id, account_id=acct.id, market=acct.market, symbol=sym, side=closing, order_type="MARKET", quantity=qty,
                  product=MIS, trigger=reason, status="PENDING", client_request_id=f"auto-{reason[:2].lower()}-{pos.id}-{uuid.uuid4().hex[:16]}", created_at=utcnow())
    db.add(order)
    db.flush()
    try:
        _apply_fill(db, acct, order, price, note)
    except ValidationFailed as e:
        order.status, order.note, order.executed_at = "REJECTED", f"Square-off could not execute: {e.message}", utcnow()
    db.commit()
    return {"orderId": order.id, "symbol": sym, "side": closing, "status": order.status, "price": str(price), "ok": order.status == "FILLED", "trigger": reason}


def _any_price(sym: str, mkt: str) -> tuple[Decimal, bool]:
    """(price, live). Live trigger price when available, else the last known quote (used after the close / for stale positions)."""
    try:
        return execution_quote(sym, mkt, for_trigger=True)[0].price, True
    except AppError:
        q = registry.provider_for_market(mkt).quote(sym)
        if q.price is None or q.price <= 0:
            raise PriceUnavailable("No price available.")
        return q.price, False


def square_off_intraday(session_factory: Callable[[], Session] = SessionLocal, now: datetime | None = None) -> list[dict]:
    """Zerodha-style RMS for MIS:
      * from the cut-off time (15:20 IST, Mon-Fri) every intraday position is closed at the market price and every pending
        intraday order is cancelled;
      * a position carried over from an earlier day (server was down at the cut-off) is closed at the next opportunity;
      * a position whose loss reaches INTRADAY_MARGIN_CALL_PCT of its margin is closed immediately (margin call)."""
    n = now or ist_now()
    past = is_past_cutoff(n)
    today = n.date()
    with session_factory() as db:
        rows = [(p.id, p.symbol, a.market, p.opened_at, p.quantity, p.avg_entry_price, p.leverage or settings.INTRADAY_LEVERAGE)
                for p, a in db.execute(select(Position, TradingAccount).join(TradingAccount, TradingAccount.id == Position.account_id)
                                       .where(Position.product == MIS)).all()]
        has_pending = bool(db.scalar(select(func.count()).select_from(Order).where(Order.status == "PENDING", Order.product == MIS)))
    out: list[dict] = []
    if (past or n.weekday() < 5) and has_pending:  # pending intraday orders never survive the cut-off / the day
        with session_factory() as db:
            lock_for_write(db)
            for o in db.scalars(select(Order).where(Order.status == "PENDING", Order.product == MIS)):
                if past or o.created_at.astimezone(IST).date() < today:
                    o.status, o.executed_at, o.note = "CANCELLED", utcnow(), f"Intraday order cancelled at {settings.INTRADAY_CUTOFF_HHMM} IST auto square-off"
            db.commit()
    for pid, sym, mkt, opened, qty, avg, lev in rows:
        stale = opened.astimezone(IST).date() < today
        try:
            price, live = _any_price(sym, mkt)
        except AppError:
            continue
        except Exception:  # noqa: BLE001 - provider hiccup: retry on the next pass
            continue
        margin = ledger.margin_for(ledger.q6(abs(qty) * avg), lev)
        loss = -ledger.unrealized_pnl(qty, avg, price)
        mc = live and margin > 0 and loss > 0 and loss * 100 >= margin * settings.INTRADAY_MARGIN_CALL_PCT
        if not (past or stale or mc):
            continue
        reason = "AUTO_SQOFF" if (past or stale) else "MARGIN_CALL"
        note = (f"Intraday auto square-off at {price}" + ("" if live else " (last available price; market closed)")) if reason == "AUTO_SQOFF" \
            else f"Margin call: loss reached {settings.INTRADAY_MARGIN_CALL_PCT.normalize():f}% of margin — position squared off at {price}"
        with session_factory() as db:
            lock_for_write(db)
            r = _square_off_position(db, pid, price, reason, note)
            if r:
                out.append(r)
    return out


def _trigger_protection(db: Session, position_id: int, price: Decimal) -> dict | None:
    lock_for_write(db)
    pos = db.get(Position, position_id)
    if not pos:
        db.rollback()
        return None
    short = pos.quantity < 0
    sl_hit = pos.stop_loss is not None and ((price >= pos.stop_loss) if short else (price <= pos.stop_loss))
    tp_hit = pos.take_profit is not None and ((price <= pos.take_profit) if short else (price >= pos.take_profit))
    if sl_hit:
        reason, level, label = "STOP_LOSS", pos.stop_loss, "Stop-loss"
    elif tp_hit:
        reason, level, label = "TAKE_PROFIT", pos.take_profit, "Take-profit"
    else:
        db.rollback()
        return None
    acct = db.get(TradingAccount, pos.account_id)
    sym, qty, closing = pos.symbol, abs(pos.quantity), ("BUY" if short else "SELL")
    for o in db.scalars(select(Order).where(Order.account_id == acct.id, Order.symbol == sym, Order.side == closing, Order.status == "PENDING")):
        o.status, o.executed_at, o.note = "CANCELLED", utcnow(), f"Cancelled: position closed by {label.lower()}"
    order = Order(user_id=acct.user_id, account_id=acct.id, market=acct.market, symbol=sym, side=closing, order_type="MARKET", quantity=qty, product=pos.product,
                  trigger=reason, status="PENDING", client_request_id=f"auto-{reason[:2].lower()}-{pos.id}-{uuid.uuid4().hex[:16]}", created_at=utcnow())
    db.add(order)
    db.flush()
    note = f"{label} triggered at {price} (level {level})"
    if price != level:
        note += " — price moved past the level between checks, so the fill is at the observed price"
    try:
        _apply_fill(db, acct, order, price, note)
    except ValidationFailed as e:  # cannot happen for a full close, but never leave a dangling PENDING row
        order.status, order.note, order.executed_at = "REJECTED", f"{label} could not execute: {e.message}", utcnow()
    db.commit()
    return {"orderId": order.id, "symbol": sym, "side": closing, "status": order.status, "price": str(price), "ok": order.status == "FILLED", "trigger": reason}


# --------------------------------------------------------------------- queries
def list_orders(db: Session, user_id: int, *, market: str | None = None, status: str | None = None,
                page: int = 1, page_size: int = 25) -> tuple[list[Order], int]:
    q = select(Order).where(Order.user_id == user_id)
    if market:
        q = q.where(Order.market == market)
    if status:
        q = q.where(Order.status == status.upper())
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(Order.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return list(rows), total


def get_summary(db: Session, user_id: int) -> list[dict]:
    """One block per wallet; INR and USDT are never added together."""
    out = []
    for acct in ensure_accounts(db, user_id):
        positions, complete = positions_view(db, acct)
        mv = sum((p["_mv"] for p in positions), ledger.ZERO)
        cost = sum((p["_cost"] for p in positions), ledger.ZERO)
        unreal = sum((p["_unreal"] for p in positions), ledger.ZERO)
        equity = acct.cash_balance + mv
        out.append({
            "market": acct.market, "currency": acct.currency, "initialBalance": _s(acct.initial_balance), "cash": _s(acct.cash_balance),
            "investedValue": _s(cost), "marketValue": _s(mv), "equity": _s(equity), "unrealizedPnl": _s(unreal),
            "realizedPnl": _s(acct.realized_pnl), "totalFees": _s(acct.total_fees),
            "totalReturnPct": _s(ledger.q6((equity - acct.initial_balance) / acct.initial_balance * 100)) if acct.initial_balance else None,
            "pricesComplete": complete, "positionCount": len(positions),
            "allocation": [{"symbol": p["symbol"], "value": p["marketValue"]} for p in positions] + [{"symbol": "CASH", "value": _s(acct.cash_balance)}],
        })
    db.commit()
    return out


def _s(v: Decimal) -> str:
    from .serializers import d

    return d(v)


def positions_view(db: Session, acct: TradingAccount) -> tuple[list[dict], bool]:
    rows = db.scalars(select(Position).where(Position.account_id == acct.id).order_by(Position.symbol)).all()
    out, complete = [], True
    for p in rows:
        price, as_of, delayed, ok = None, None, None, True
        try:
            qte = registry.provider_for_market(acct.market).quote(p.symbol)
            price, as_of, delayed = qte.price, qte.as_of, qte.is_delayed
        except Exception:
            ok, complete = False, False
        size = abs(p.quantity)
        prod = _product(p.product)
        lev = p.leverage if prod == MIS and p.leverage else Decimal(1)
        exposure = ledger.q6(size * p.avg_entry_price)
        cost = ledger.margin_for(exposure, lev)  # invested (long) / collateral held (short) / margin blocked (intraday)
        mv = ledger.position_value(p.quantity, p.avg_entry_price, price, lev) if price is not None else cost  # at cost if no price
        unreal = ledger.unrealized_pnl(p.quantity, p.avg_entry_price, price) if price is not None else ledger.ZERO
        out.append({
            "symbol": p.symbol, "market": acct.market, "currency": acct.currency, "side": "SHORT" if p.quantity < 0 else "LONG", "quantity": _s(size), "avgEntryPrice": _s(p.avg_entry_price),
            "currentPrice": None if price is None else _s(price), "priceAvailable": ok, "priceAsOf": as_of.isoformat() if as_of else None,
            "priceIsDelayed": delayed, "marketValue": _s(mv), "invested": _s(cost), "unrealizedPnl": _s(unreal),
            "unrealizedPnlPct": _s(ledger.q6(unreal / cost * 100)) if cost and ok else None, "realizedPnl": _s(p.realized_pnl),
            "product": prod, "leverage": _s(lev) if prod == MIS else None, "exposure": _s(exposure), "margin": _s(cost) if prod == MIS else None,
            "autoSquareOff": settings.INTRADAY_CUTOFF_HHMM if prod == MIS else None,
            "openedAt": p.opened_at.isoformat(), "stopLoss": None if p.stop_loss is None else _s(p.stop_loss),
            "takeProfit": None if p.take_profit is None else _s(p.take_profit), "_mv": mv, "_cost": cost, "_unreal": unreal,
        })
    return out, complete


def public_positions(db: Session, user_id: int, market: str | None = None) -> list[dict]:
    rows: list[dict] = []
    for acct in ensure_accounts(db, user_id):
        if market and acct.market != market:
            continue
        ps, _ = positions_view(db, acct)
        rows += [{k: v for k, v in p.items() if not k.startswith("_")} for p in ps]
    db.commit()
    return rows


def close_position(db: Session, user_id: int, *, symbol: str, client_request_id: str) -> tuple[Order, bool]:
    sym, mkt = registry.canonical_symbol(symbol)
    acct = get_or_create_account(db, user_id, mkt)
    pos = _position(db, acct.id, sym)
    if not pos:
        raise NotFound("You have no open position in that instrument.")
    return place_order(db, user_id, symbol=sym, side="BUY" if pos.quantity < 0 else "SELL", order_type="MARKET", quantity=abs(pos.quantity),
                       client_request_id=client_request_id, market=mkt, product=_product(pos.product))


def reset_account(db: Session, user_id: int, market: str) -> TradingAccount:
    if market not in MARKETS:
        raise ValidationFailed("Market must be STOCK, US or CRYPTO.")
    lock_for_write(db)
    acct = get_or_create_account(db, user_id, market)
    for o in db.scalars(select(Order).where(Order.account_id == acct.id)):
        db.delete(o)  # fills cascade
    for p in db.scalars(select(Position).where(Position.account_id == acct.id)):
        db.delete(p)
    acct.cash_balance, acct.realized_pnl, acct.total_fees = acct.initial_balance, ledger.ZERO, ledger.ZERO
    acct.reset_count += 1
    db.commit()
    return acct


def list_history(db: Session, user_id: int, *, market: str | None = None, side: str | None = None, result: str | None = None,
                 q: str | None = None, sort: str = "newest", page: int = 1, page_size: int = 15) -> tuple[list[dict], int]:
    """Trade History = the user's executed PAPER trades only (one row per fill of the ledger).

    The trading journal is a separate record and never appears here. `result` (WIN / LOSS / BREAKEVEN) applies to fills that
    closed a position, since only those realise a profit or loss."""
    from .serializers import d, t

    stmt = select(Fill, Order).join(Order, Order.id == Fill.order_id).where(Fill.user_id == user_id)
    if market:
        stmt = stmt.where(Order.market == market)
    if side:
        stmt = stmt.where(Fill.side == side.upper())
    if q:
        stmt = stmt.where(Fill.symbol.ilike(f"%{q.strip()}%"))
    stmt = stmt.order_by(Fill.id.asc() if sort == "oldest" else Fill.id.desc())
    rows = []
    for f, o in db.execute(stmt).all():
        closes = (f.closed_qty is not None and f.closed_qty > 0) or (f.closed_qty is None and f.realized_pnl != 0)
        pnl = f.realized_pnl
        res = None if not closes else "WIN" if pnl > 0 else "LOSS" if pnl < 0 else "BREAKEVEN"
        if result and res != result.upper():
            continue
        rows.append({"id": o.id, "market": o.market, "symbol": f.symbol, "side": f.side, "orderType": o.order_type, "trigger": o.trigger, "product": _product(o.product),
                     "quantity": d(f.quantity), "price": d(f.price), "value": d(f.value), "fee": d(f.fee),
                     "realizedPnl": d(pnl) if closes else None, "result": res, "cashAfter": d(f.cash_after), "executedAt": t(f.executed_at)})
    total = len(rows)
    return rows[(page - 1) * page_size: page * page_size], total


def export_fills(db: Session, user_id: int, market: str | None = None):
    """(rows, market) of the user's executed fills, newest first, shaped for the export module."""
    from . import orders_export

    q = select(Fill, Order).join(Order, Order.id == Fill.order_id).where(Fill.user_id == user_id)
    if market:
        q = q.where(Order.market == market)
    return orders_export.rows_for(db.execute(q.order_by(Fill.id.desc())).all())


def export_fills_csv(db: Session, user_id: int, market: str | None = None) -> str:
    from . import orders_export

    return orders_export.to_csv(export_fills(db, user_id, market), market)
