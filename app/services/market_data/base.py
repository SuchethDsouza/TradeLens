"""Provider-neutral market-data types and the interface both providers implement.

Indian equities  -> YahooFinanceProvider (yfinance)
Cryptocurrency   -> BinanceProvider (public REST + WebSocket)

Prices that can become money (quotes used by the trading engine) are Decimal.
Chart candles are floats because they are display-only.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Callable, Protocol, TypeVar

T = TypeVar("T")


# ------------------------------------------------------------------- errors
class MarketDataError(Exception):
    """Base class; `message` is safe to show to end users."""

    status_code = 502

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class SymbolNotFound(MarketDataError):
    status_code = 404


class ProviderUnavailable(MarketDataError):
    status_code = 503


class UnsupportedTimeframe(MarketDataError):
    status_code = 400


class StaleOrClosedMarket(MarketDataError):
    """Raised by the trading layer when an order cannot be priced safely."""

    status_code = 409


# -------------------------------------------------------------------- types
@dataclass(frozen=True)
class Instrument:
    symbol: str  # canonical: "RELIANCE.NS", "TCS.BO", "BTCUSDT"
    name: str
    market: str  # STOCK | CRYPTO
    exchange: str = ""
    currency: str = ""
    display: str = ""  # human label, e.g. "BTC/USDT"

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "market": self.market,
            "exchange": self.exchange,
            "currency": self.currency,
            "display": self.display or self.symbol,
        }


@dataclass(frozen=True)
class Quote:
    symbol: str
    market: str
    price: Decimal
    previous_close: Decimal | None
    change: Decimal | None
    change_percent: Decimal | None
    high: Decimal | None
    low: Decimal | None
    volume: Decimal | None
    currency: str
    as_of: datetime  # timestamp of the underlying price observation
    source: str  # "yfinance" | "binance"
    market_open: bool | None = None  # None = not applicable / unknown
    is_delayed: bool = False  # True => last-known value, NOT live
    note: str | None = None

    def as_dict(self) -> dict:
        d = lambda v: None if v is None else str(v)  # noqa: E731
        return {
            "symbol": self.symbol,
            "market": self.market,
            "price": d(self.price),
            "previousClose": d(self.previous_close),
            "change": d(self.change),
            "changePercent": d(self.change_percent),
            "high": d(self.high),
            "low": d(self.low),
            "volume": d(self.volume),
            "currency": self.currency,
            "asOf": self.as_of.isoformat(),
            "source": self.source,
            "marketOpen": self.market_open,
            "isDelayed": self.is_delayed,
            "note": self.note,
        }


@dataclass(frozen=True)
class Candle:
    time: int  # UTC epoch seconds (open time)
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    def as_dict(self) -> dict:
        return {"time": self.time, "open": self.open, "high": self.high, "low": self.low, "close": self.close, "volume": self.volume}


@dataclass
class HistoryResult:
    symbol: str
    timeframe: str
    candles: list[Candle]
    source: str
    note: str | None = None
    meta: dict = field(default_factory=dict)


# Canonical UI timeframes shared by both markets.
TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h", "1D", "1W", "1M"]


class MarketProvider(Protocol):
    market: str

    def search(self, query: str, limit: int = 10) -> list[Instrument]: ...
    def quote(self, symbol: str) -> Quote: ...
    def history(self, symbol: str, timeframe: str, limit: int = 500) -> HistoryResult: ...


# ------------------------------------------------------------- symbol helpers
_CRYPTO_RE = re.compile(r"^[A-Z0-9]{2,15}USDT$")


def infer_market(symbol: str) -> str:
    """Decides which provider owns a symbol (never guesses silently: raises on junk)."""
    s = symbol.strip().upper().replace("/", "")
    if s.endswith(".US"):  # US equities/ETFs/indices carry an internal .US suffix: AAPL.US, ^GSPC.US
        return "US"
    if s.endswith((".NS", ".BO")) or s.startswith("^"):
        return "STOCK"
    if _CRYPTO_RE.match(s):
        return "CRYPTO"
    # A bare ticker such as "RELIANCE" is treated as an NSE stock.
    if re.match(r"^[A-Z0-9&\-]{1,20}$", s):
        return "STOCK"
    raise SymbolNotFound(f"'{symbol}' is not a recognisable stock or crypto symbol.")


# --------------------------------------------------------------------- cache
class TTLCache:
    """Tiny thread-safe-enough TTL cache (values are replaced atomically)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._d: dict = {}
        self._clock = clock

    def get_or_fetch(self, key, ttl: float, fetch: Callable[[], T]) -> T:
        now = self._clock()
        hit = self._d.get(key)
        if hit is not None and now - hit[0] < ttl:
            return hit[1]
        value = fetch()
        self._d[key] = (self._clock(), value)
        return value

    def clear(self) -> None:
        self._d.clear()
