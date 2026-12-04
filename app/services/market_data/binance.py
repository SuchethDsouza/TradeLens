"""Cryptocurrency market data from Binance's PUBLIC market-data endpoints.

`data-api.binance.vision` / `data-stream.binance.vision` serve market data only and
need no API key. Nothing in this module can place an order or read an account.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import AsyncIterator

import httpx

from ...config import settings
from .base import (
    Candle,
    HistoryResult,
    Instrument,
    ProviderUnavailable,
    Quote,
    SymbolNotFound,
    TTLCache,
    UnsupportedTimeframe,
)

log = logging.getLogger(__name__)

TF_TO_INTERVAL = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1D": "1d", "1W": "1w", "1M": "1M"}

# Shown (clearly labelled) only if Binance's exchangeInfo cannot be fetched.
FALLBACK_BASES = ["BTC", "ETH", "BNB", "SOL", "XRP", "DOGE", "ADA", "AVAX", "TRX", "LINK", "DOT", "MATIC", "LTC", "BCH", "ATOM", "NEAR", "UNI", "APT", "ARB", "OP"]


def normalize_pair(raw: str) -> str:
    """'btc/usdt' | 'BTC-USDT' | 'btcusdt' | 'BTC' -> 'BTCUSDT'."""
    s = (raw or "").upper().replace("/", "").replace("-", "").replace("_", "").strip()
    if not s:
        raise SymbolNotFound("Enter a crypto pair such as BTCUSDT.")
    if not s.endswith("USDT"):
        s += "USDT"
    if not s.isalnum() or len(s) > 20:
        raise SymbolNotFound(f"'{raw}' is not a valid Binance pair.")
    return s


def display_pair(symbol: str) -> str:
    return f"{symbol[:-4]}/USDT" if symbol.endswith("USDT") else symbol


def _dec(v) -> Decimal | None:
    try:
        return Decimal(str(v))
    except Exception:
        return None


class BinanceProvider:
    market = "CRYPTO"
    source = "binance"

    def __init__(self, client: httpx.Client | None = None):
        self._client = client
        self.cache = TTLCache()

    # -- plumbing ---------------------------------------------------------
    def _get(self, path: str, params: dict | None = None):
        url = f"{settings.BINANCE_REST_BASE_URL}{path}"
        try:
            if self._client is not None:
                r = self._client.get(url, params=params)
            else:
                with httpx.Client(timeout=settings.PROVIDER_TIMEOUT_SECONDS) as c:
                    r = c.get(url, params=params)
        except httpx.HTTPError as e:
            raise ProviderUnavailable("Could not reach Binance. Check your internet connection (or whether Binance is reachable from your network) and retry.") from e
        if r.status_code in (418, 429):
            raise ProviderUnavailable("Binance rate limit reached. Please wait a moment and retry.")
        if r.status_code == 400:
            raise SymbolNotFound("Binance does not list that pair.")
        if r.status_code >= 500:
            raise ProviderUnavailable("Binance is temporarily unavailable.")
        try:
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderUnavailable("Binance returned an unexpected response.") from e

    # -- instruments ------------------------------------------------------
    def instruments(self) -> tuple[list[Instrument], bool]:
        """All TRADING spot pairs quoted in USDT. Second value True => fallback list in use."""
        def fetch():
            try:
                data = self._get("/api/v3/exchangeInfo", {"permissions": "SPOT"})
                items = [
                    Instrument(s["symbol"], s["baseAsset"], "CRYPTO", "Binance", "USDT", f"{s['baseAsset']}/USDT")
                    for s in data.get("symbols", [])
                    if s.get("quoteAsset") == "USDT" and s.get("status") == "TRADING"
                ]
                if items:
                    return items, False
            except ProviderUnavailable:
                pass
            return [Instrument(f"{b}USDT", b, "CRYPTO", "Binance", "USDT", f"{b}/USDT") for b in FALLBACK_BASES], True

        items, fallback = self.cache.get_or_fetch(("instruments",), 6 * 3600, fetch)
        if fallback:  # never pin the fallback list for hours: retry the real one next call
            self.cache._d.pop(("instruments",), None)
        return items, fallback

    def search(self, query: str, limit: int = 10) -> list[Instrument]:
        q = (query or "").strip().upper().replace("/", "")
        items, _ = self.instruments()
        if not q:
            return items[:limit]
        starts = [i for i in items if i.symbol.startswith(q) or i.name.upper().startswith(q)]
        contains = [i for i in items if q in i.symbol and i not in starts]
        return (starts + contains)[:limit]

    def assert_listed(self, symbol: str) -> str:
        sym = normalize_pair(symbol)
        items, fallback = self.instruments()
        if not fallback and sym not in {i.symbol for i in items}:
            raise SymbolNotFound(f"'{display_pair(sym)}' is not a tradable USDT spot pair on Binance.")
        return sym

    # -- quote ------------------------------------------------------------
    def quote(self, symbol: str) -> Quote:
        sym = normalize_pair(symbol)
        return self.cache.get_or_fetch(("quote", sym), min(settings.QUOTE_CACHE_SECONDS, 3), lambda: self._quote(sym))

    def _quote(self, sym: str) -> Quote:
        raw = self._get("/api/v3/ticker/24hr", {"symbol": sym})
        if not isinstance(raw, dict) or "lastPrice" not in raw:
            raise ProviderUnavailable("Unexpected Binance ticker response.")
        return Quote(
            symbol=sym, market="CRYPTO", price=_dec(raw["lastPrice"]), previous_close=_dec(raw.get("prevClosePrice")),
            change=_dec(raw.get("priceChange")), change_percent=_dec(raw.get("priceChangePercent")),
            high=_dec(raw.get("highPrice")), low=_dec(raw.get("lowPrice")), volume=_dec(raw.get("volume")), currency="USDT",
            as_of=datetime.now(timezone.utc), source=self.source, market_open=True, is_delayed=False,
            note="24h rolling statistics",
        )

    # -- history ----------------------------------------------------------
    def history(self, symbol: str, timeframe: str, limit: int = 500) -> HistoryResult:
        if timeframe not in TF_TO_INTERVAL:
            raise UnsupportedTimeframe(f"Unsupported timeframe '{timeframe}'. Use one of: {', '.join(TF_TO_INTERVAL)}")
        sym = normalize_pair(symbol)
        rows = self.cache.get_or_fetch(
            ("kl", sym, timeframe, limit), 5 if timeframe in ("1m", "5m") else 30,
            lambda: self._get("/api/v3/klines", {"symbol": sym, "interval": TF_TO_INTERVAL[timeframe], "limit": min(max(limit, 1), 1000)}),
        )
        if not isinstance(rows, list) or not rows:
            raise SymbolNotFound(f"No candles returned for {display_pair(sym)}.")
        candles = parse_klines(rows)
        return HistoryResult(sym, timeframe, candles, self.source, None, {"currency": "USDT"})

    # -- bulk 24h stats (dashboard) ---------------------------------------
    def tickers_24h(self) -> list[dict]:
        def fetch():
            raw = self._get("/api/v3/ticker/24hr", {"type": "MINI"})
            out = []
            for t in raw if isinstance(raw, list) else []:
                s = t.get("symbol", "")
                if not s.endswith("USDT"):
                    continue
                try:
                    last, op = Decimal(t["lastPrice"]), Decimal(t["openPrice"])
                    qv = Decimal(t.get("quoteVolume", "0"))
                except Exception:
                    continue
                if op <= 0:
                    continue
                out.append({"symbol": s, "display": display_pair(s), "price": str(last), "changePercent": str(((last - op) / op * 100).quantize(Decimal("0.01"))),
                            "quoteVolume": str(qv)})
            return out

        return self.cache.get_or_fetch(("tickers",), 30, fetch)

    def overview(self, top: int = 8) -> dict:
        rows = self.tickers_24h()
        liquid = [r for r in rows if Decimal(r["quoteVolume"]) >= Decimal("5000000") and not any(x in r["symbol"] for x in ("UPUSDT", "DOWNUSDT", "BULL", "BEAR"))]
        ranked = sorted(liquid, key=lambda r: Decimal(r["changePercent"]), reverse=True)
        majors = [r for r in rows if r["symbol"] in ("BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT")]
        return {"majors": majors, "gainers": ranked[:top], "losers": ranked[-top:][::-1], "criteria": "USDT pairs with ≥ 5M USDT 24h volume", "source": self.source,
                "asOf": datetime.now(timezone.utc).isoformat()}


def parse_klines(rows: list) -> list[Candle]:
    out: dict[int, Candle] = {}
    for r in rows:
        try:
            out[int(r[0]) // 1000] = Candle(int(r[0]) // 1000, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]))
        except (IndexError, ValueError, TypeError):
            continue
    return [out[k] for k in sorted(out)]


def parse_ws_kline(msg: dict) -> dict | None:
    k = msg.get("k")
    if msg.get("e") != "kline" or not k:
        return None
    return {"time": int(k["t"]) // 1000, "open": float(k["o"]), "high": float(k["h"]), "low": float(k["l"]),
            "close": float(k["c"]), "volume": float(k["v"]), "closed": bool(k["x"])}


async def stream_klines(symbol: str, timeframe: str) -> AsyncIterator[dict]:
    """Yields {'type': 'status'|'candle', ...} with automatic reconnects (Binance drops every 24h)."""
    import websockets

    sym = normalize_pair(symbol)
    if timeframe not in TF_TO_INTERVAL:
        raise UnsupportedTimeframe(f"Unsupported timeframe '{timeframe}'.")
    url = f"{settings.BINANCE_WS_BASE_URL}/ws/{sym.lower()}@kline_{TF_TO_INTERVAL[timeframe]}"
    failures = 0
    while True:
        try:
            async with websockets.connect(url, ping_interval=20, ping_timeout=60) as ws:
                failures = 0
                yield {"type": "status", "state": "connected"}
                async for raw in ws:
                    try:
                        c = parse_ws_kline(json.loads(raw))
                    except (ValueError, KeyError, TypeError):
                        continue
                    if c:
                        yield {"type": "candle", **c}
        except (OSError, asyncio.TimeoutError, websockets.exceptions.WebSocketException) as e:
            failures += 1
            log.warning("Binance WS %s failed (%d): %s", sym, failures, e)
            if failures >= 5:
                yield {"type": "status", "state": "failed"}
                return
        yield {"type": "status", "state": "reconnecting"}
        await asyncio.sleep(min(3 * failures + 1, 15))
