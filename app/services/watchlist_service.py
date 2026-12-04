"""Watchlist, recently-viewed instruments and price alerts."""
from __future__ import annotations

import logging
import threading
from decimal import Decimal
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import SessionLocal, utcnow
from ..models.tables import PriceAlert, RecentInstrument, User, WatchlistItem
from . import alert_email, ledger
from .errors import Conflict, NotFound, ValidationFailed
from .market_data import registry
from .market_data.base import MarketDataError
from .serializers import d, t

log = logging.getLogger(__name__)
MAX_WATCHLIST = 100
MAX_ACTIVE_ALERTS = 50


def _shown(d) -> str:
    """Price for a message: 2 decimals normally, up to 8 (trailing zeros trimmed) for sub-1 crypto prices."""
    from decimal import Decimal
    d = Decimal(str(d))
    return f"{d:,.2f}" if abs(d) >= 1 else (f"{d:f}".rstrip("0").rstrip(".") or "0")


def _canon(symbol: str, market: str | None):
    try:
        return registry.canonical_symbol(symbol, market)
    except MarketDataError as e:
        raise ValidationFailed(e.message) from e


def add_watch(db: Session, user_id: int, symbol: str, market: str | None, name: str | None) -> WatchlistItem:
    sym, mkt = _canon(symbol, market)
    if db.scalar(select(WatchlistItem).where(WatchlistItem.user_id == user_id, WatchlistItem.symbol == sym)):
        raise Conflict(f"{sym} is already on your watchlist.")
    if len(db.scalars(select(WatchlistItem.id).where(WatchlistItem.user_id == user_id)).all()) >= MAX_WATCHLIST:
        raise ValidationFailed(f"Watchlist limit of {MAX_WATCHLIST} instruments reached.")
    item = WatchlistItem(user_id=user_id, symbol=sym, market=mkt, name=(name or "")[:120] or None)
    db.add(item)
    db.commit()
    return item


def remove_watch(db: Session, user_id: int, symbol: str) -> None:
    sym, _ = _canon(symbol, None)
    item = db.scalar(select(WatchlistItem).where(WatchlistItem.user_id == user_id, WatchlistItem.symbol == sym))
    if not item:
        raise NotFound("That instrument is not on your watchlist.")
    db.delete(item)
    db.commit()


def watchlist_with_quotes(db: Session, user_id: int, sort: str = "added", market: str | None = None) -> list[dict]:
    rows = []
    q = select(WatchlistItem).where(WatchlistItem.user_id == user_id)
    if market:  # optional filter: only this market's items are listed (and only their quotes fetched)
        q = q.where(WatchlistItem.market == market)
    for it in db.scalars(q.order_by(WatchlistItem.id.desc())):
        row = {"symbol": it.symbol, "market": it.market, "name": it.name, "addedAt": t(it.created_at), "price": None, "changePercent": None,
               "asOf": None, "isDelayed": None, "currency": None, "error": None}
        try:
            q = registry.provider_for_market(it.market).quote(it.symbol)
            row.update(price=d(q.price), changePercent=d(q.change_percent), asOf=q.as_of.isoformat(), isDelayed=q.is_delayed, currency=q.currency)
        except MarketDataError as e:
            row["error"] = e.message
        rows.append(row)
    keyfn = {"symbol": lambda r: r["symbol"], "change": lambda r: -(Decimal(r["changePercent"]) if r["changePercent"] else Decimal("-1e9")),
             "price": lambda r: -(Decimal(r["price"]) if r["price"] else Decimal(0))}.get(sort)
    return sorted(rows, key=keyfn) if keyfn else rows


def touch_recent(db: Session, user_id: int, symbol: str, market: str | None, name: str | None) -> None:
    sym, mkt = _canon(symbol, market)
    row = db.scalar(select(RecentInstrument).where(RecentInstrument.user_id == user_id, RecentInstrument.symbol == sym))
    if row:
        row.viewed_at = utcnow()
    else:
        db.add(RecentInstrument(user_id=user_id, symbol=sym, market=mkt, name=(name or "")[:120] or None))
    db.commit()
    old = db.scalars(select(RecentInstrument).where(RecentInstrument.user_id == user_id).order_by(RecentInstrument.viewed_at.desc()).offset(12)).all()
    for r in old:
        db.delete(r)
    db.commit()


def recent_list(db: Session, user_id: int, limit: int = 8) -> list[dict]:
    rows = db.scalars(select(RecentInstrument).where(RecentInstrument.user_id == user_id).order_by(RecentInstrument.viewed_at.desc()).limit(limit))
    return [{"symbol": r.symbol, "market": r.market, "name": r.name, "viewedAt": t(r.viewed_at)} for r in rows]


# ---------------------------------------------------------------------- alerts
def alert_dict(a: PriceAlert) -> dict:
    return {"id": a.id, "symbol": a.symbol, "market": a.market, "direction": a.direction, "targetPrice": d(a.target_price), "status": a.status,
            "createdAt": t(a.created_at), "triggeredAt": t(a.triggered_at), "triggeredPrice": d(a.triggered_price), "seen": a.seen, "emailStatus": a.email_status}


def create_alert(db: Session, user_id: int, symbol: str, market: str | None, direction: str, target) -> PriceAlert:
    sym, mkt = _canon(symbol, market)
    direction = direction.upper()
    if direction not in ("ABOVE", "BELOW"):
        raise ValidationFailed("Direction must be ABOVE or BELOW.")
    target = ledger.normalize_price(target, "Target price")
    active = db.scalars(select(PriceAlert.id).where(PriceAlert.user_id == user_id, PriceAlert.status == "ACTIVE")).all()
    if len(active) >= MAX_ACTIVE_ALERTS:
        raise ValidationFailed(f"You can have at most {MAX_ACTIVE_ALERTS} active alerts.")
    try:
        price = registry.provider_for_market(mkt).quote(sym).price
    except MarketDataError as e:
        raise ValidationFailed(f"Could not verify {sym} right now: {e.message}") from e
    if (direction == "ABOVE" and target <= price) or (direction == "BELOW" and target >= price):
        raise ValidationFailed(f"Current price is {_shown(price)}; an alert {direction.lower()} {_shown(target)} would already be true.")
    a = PriceAlert(user_id=user_id, symbol=sym, market=mkt, direction=direction, target_price=target)
    db.add(a)
    db.commit()
    return a


def delete_alert(db: Session, user_id: int, alert_id: int) -> None:
    a = db.scalar(select(PriceAlert).where(PriceAlert.id == alert_id, PriceAlert.user_id == user_id))
    if not a:
        raise NotFound("Alert not found.")
    db.delete(a)
    db.commit()


def process_alerts(session_factory: Callable[[], Session] = SessionLocal) -> list[dict]:
    """Scheduler job: evaluates every ACTIVE alert against a fresh provider quote."""
    with session_factory() as db:
        active = [(a.id, a.symbol, a.market) for a in db.scalars(select(PriceAlert).where(PriceAlert.status == "ACTIVE"))]
    prices: dict = {}
    for sym, mkt in {(s, m) for _, s, m in active}:
        try:
            q = registry.provider_for_market(mkt).quote(sym)
            if mkt == "CRYPTO" or (q.market_open and not q.is_delayed):  # don't fire on stale after-hours prices
                prices[(sym, mkt)] = q.price
        except Exception as e:  # noqa: BLE001
            log.info("Alert check skipped for %s: %s", sym, e)
    fired = []
    with session_factory() as db:
        for aid, sym, mkt in active:
            price = prices.get((sym, mkt))
            a = db.get(PriceAlert, aid)
            if price is None or not a or a.status != "ACTIVE":
                continue
            if (a.direction == "ABOVE" and price >= a.target_price) or (a.direction == "BELOW" and price <= a.target_price):
                a.status, a.triggered_at, a.triggered_price = "TRIGGERED", utcnow(), price
                fired.append(alert_dict(a))
        db.commit()
    for item in fired:  # email goes out in the background so a slow mail server never stalls the scheduler
        threading.Thread(target=alert_email.notify, args=(item, session_factory), daemon=True).start()
    return fired
