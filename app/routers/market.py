from __future__ import annotations

import asyncio
import logging
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal, get_db
from ..dependencies import COOKIE_NAME, current_user
from ..models.tables import User
from ..services import auth_service, watchlist_service
from ..services.errors import ValidationFailed
from ..services.market_analysis import service as analysis
from ..services.market_data import binance, registry
from ..services.market_data.base import TIMEFRAMES, MarketDataError, SymbolNotFound, UnsupportedTimeframe
from ..services.market_data.yahoo_finance import INDEX_SYMBOLS, YahooFinanceProvider, is_market_open
from ..services.market_data.us_market import is_us_market_open
from ..services.market_analysis.validation import InvalidAnalysisInputError
from pydantic import BaseModel

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/market", tags=["market"])


def _stock() -> YahooFinanceProvider:
    return registry.provider_for_market("STOCK")  # type: ignore[return-value]


def _us():
    return registry.provider_for_market("US")


def _crypto() -> binance.BinanceProvider:
    return registry.provider_for_market("CRYPTO")  # type: ignore[return-value]


@router.get("/status")
def market_status(user: User = Depends(current_user)):
    from datetime import datetime, timezone

    return {"now": datetime.now(timezone.utc).isoformat(), "timeframes": TIMEFRAMES,
            "stock": {"provider": "yfinance", "exchange": "NSE/BSE", "open": is_market_open(), "hours": "Mon–Fri 09:15–15:30 IST (exchange holidays not tracked)",
                      "note": "Yahoo data can be delayed (~15 min) — each quote carries its own timestamp."},
            "us": {"provider": "yfinance", "exchange": "NYSE/Nasdaq", "open": is_us_market_open(), "hours": "Mon–Fri 09:30–16:00 New York time (exchange holidays not tracked)",
                   "note": "Yahoo data can be delayed (~15 min) — each quote carries its own timestamp."},
            "crypto": {"provider": "binance", "open": True, "hours": "24/7"}}


@router.get("/search")
def search(q: str = Query("", max_length=40), market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), limit: int = Query(8, ge=1, le=25),
           user: User = Depends(current_user)):
    items = registry.search(q, market, limit)
    fallback = False
    if market in (None, "CRYPTO"):
        try:
            fallback = _crypto().instruments()[1]
        except Exception:
            fallback = True
    return {"results": [i.as_dict() for i in items], "cryptoListIsFallback": fallback}


@router.get("/quote/{symbol}")
def quote(symbol: str, market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), user: User = Depends(current_user)):
    return registry.get_quote(symbol, market).as_dict()


@router.get("/history/{symbol}")
def history(symbol: str, timeframe: str = "1D", limit: int = Query(500, ge=10, le=1000), market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"),
            user: User = Depends(current_user)):
    sym, mkt = registry.canonical_symbol(symbol, market)
    h = registry.provider_for_market(mkt).history(sym, timeframe, limit)
    return {"symbol": h.symbol, "market": mkt, "timeframe": h.timeframe, "source": h.source, "note": h.note, "currency": h.meta.get("currency"),
            "candles": [c.as_dict() for c in h.candles]}


@router.get("/indices")
def indices(region: str = Query("ALL", pattern="^(ALL|IN|US)$"), user: User = Depends(current_user)):
    out = []
    if region in ("ALL", "IN"):
        out += _stock().indices("IN")
    if region in ("ALL", "US"):
        out += _us().indices()   # US index symbols carry the .US suffix so they open in the US market
    return {"items": out, "source": "yfinance"}


@router.get("/stocks/movers")
def stock_movers(limit: int = Query(5, ge=1, le=15), user: User = Depends(current_user)):
    return _stock().movers(limit)


@router.get("/us/movers")
def us_movers(limit: int = Query(5, ge=1, le=15), user: User = Depends(current_user)):
    return _us().movers(limit)


def _equity_provider(symbol: str):
    """Indian symbols (TCS.NS, ^NSEI) -> NSE/BSE provider; AAPL.US / ^GSPC.US -> US provider."""
    from ..services.market_data.base import infer_market
    return _us() if infer_market(symbol) == "US" else _stock()


@router.get("/stocks/fundamentals/{symbol}")
def fundamentals(symbol: str, user: User = Depends(current_user)):
    return _equity_provider(symbol).fundamentals(symbol)


@router.get("/stocks/overview/{symbol}")
def overview(symbol: str, user: User = Depends(current_user)):
    return _equity_provider(symbol).overview(symbol)


@router.get("/crypto/overview")
def crypto_overview(top: int = Query(6, ge=1, le=15), user: User = Depends(current_user)):
    return _crypto().overview(top)


@router.get("/analysis/{symbol}")
def analysis_for(symbol: str, market: str | None = Query(None, pattern="^(STOCK|US|CRYPTO)$"), user: User = Depends(current_user)):
    """Trend + pattern detection. No timeframe parameter by design: always 15m candles."""
    try:
        return analysis.analyze(symbol, market)
    except InvalidAnalysisInputError as e:
        raise ValidationFailed(str(e))


@router.get("/compare")
def compare(symbols: str = Query(..., max_length=200), timeframe: str = "1D", user: User = Depends(current_user)):
    """% performance of up to 4 instruments, rebased to 0 at the first candle they share."""
    syms = [s.strip() for s in symbols.split(",") if s.strip()][:4]
    if len(syms) < 2:
        raise ValidationFailed("Pick at least two instruments to compare.")
    series, errors = {}, {}
    for s in syms:
        try:
            sym, mkt = registry.canonical_symbol(s)
            series[sym] = registry.provider_for_market(mkt).history(sym, timeframe, 300).candles
        except MarketDataError as e:
            errors[s] = e.message
    out = []
    # Align on the first timestamp present in *every* series so the lines start together.
    # (Crypto trades 24/7 and stocks don't, so for mixed comparisons use the daily timeframe.)
    common = set.intersection(*[{c.time for c in cs} for cs in series.values()]) if len(series) >= 2 else set()
    for sym, cs in series.items():
        pts = [c for c in cs if c.time in common]
        if pts:
            base = pts[0].close
            out.append({"symbol": sym, "points": [{"time": c.time, "value": round((c.close / base - 1) * 100, 4)} for c in pts]})
    return {"timeframe": timeframe, "series": out, "errors": errors, "note": None if common else "These instruments share no common candle times at this timeframe (try 1D)."}


class RecentBody(BaseModel):
    symbol: str
    market: str | None = None
    name: str | None = None


@router.post("/recent", status_code=204)
def add_recent(body: RecentBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    watchlist_service.touch_recent(db, user.id, body.symbol, body.market, body.name)


@router.get("/recent")
def recent(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return watchlist_service.recent_list(db, user.id)


# ------------------------------------------------------------------ websocket
def _origin_ok(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:
        return True  # non-browser client
    host = ws.headers.get("host", "")
    return urlparse(origin).netloc == host or origin in settings.cors_origin_list


@router.websocket("/crypto/stream")
async def crypto_stream(ws: WebSocket, symbol: str, timeframe: str = "1m"):
    """Relays Binance's public kline WebSocket to the logged-in browser (no keys involved)."""
    with SessionLocal() as db:
        user = auth_service.user_from_token(db, ws.cookies.get(COOKIE_NAME))
    if not user or user.must_change_password or not _origin_ok(ws):
        await ws.close(code=4401)
        return
    try:
        sym = binance.normalize_pair(symbol)
        gen = binance.stream_klines(sym, timeframe)
    except (SymbolNotFound, UnsupportedTimeframe):
        await ws.close(code=4400)
        return
    await ws.accept()
    try:
        async for event in gen:
            await ws.send_json(event)
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    except Exception:  # noqa: BLE001
        log.exception("crypto stream relay failed")
    finally:
        await gen.aclose()
