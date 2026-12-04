"""Deterministic stand-ins for yfinance / Binance. These are test doubles, NOT live integrations."""
from datetime import datetime, timezone
from decimal import Decimal

from app.services.market_data.base import Candle, HistoryResult, Instrument, ProviderUnavailable, Quote, SymbolNotFound


class FakeProvider:
    """Deterministic stand-in for yfinance / Binance. Clearly NOT a live integration."""

    def __init__(self, market: str, currency: str):
        self.market, self.currency = market, currency
        self.prices: dict[str, Decimal] = {}
        self.market_open, self.delayed, self.fail = True, False, False

    def set(self, symbol: str, price) -> None:
        self.prices[symbol] = Decimal(str(price))

    def _price(self, symbol):
        if self.fail:
            raise ProviderUnavailable("fake provider is down")
        if symbol not in self.prices:
            raise SymbolNotFound(f"No data for {symbol}")
        return self.prices[symbol]

    def quote(self, symbol: str) -> Quote:
        p = self._price(symbol)
        return Quote(symbol, self.market, p, p - 1, Decimal(1), Decimal("1.5"), p + 2, p - 2, Decimal(1000), self.currency, datetime.now(timezone.utc),
                     "fake", self.market_open if self.market in ("STOCK", "US") else True, self.delayed, None)

    def history(self, symbol: str, timeframe: str, limit: int = 500) -> HistoryResult:
        p = float(self._price(symbol))
        step = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1D": 86400, "1W": 604800, "1M": 2592000}[timeframe]
        end = (int(datetime.now(timezone.utc).timestamp()) // step) * step - step
        cs = [Candle(end - step * (limit - 1 - i), p, p + 1, p - 1, p + (i % 3) * 0.1, 10.0) for i in range(min(limit, 200))]
        cs = [Candle(end - step * (len(cs) - 1 - i), c.open, c.high, c.low, c.close, c.volume) for i, c in enumerate(cs)]
        return HistoryResult(symbol, timeframe, cs, "fake", None, {"currency": self.currency})

    def search(self, query: str, limit: int = 10):
        q = query.upper()
        return [Instrument(s, s, self.market, "FAKE", self.currency, s) for s in self.prices if q in s][:limit]

    # extras used by routers
    def indices(self, region=None):
        if self.fail:
            raise ProviderUnavailable("fake provider is down")
        return [{"symbol": "^NSEI", "name": "Nifty 50", "currency": "INR", "region": "IN", "price": "100", "change": "1", "changePercent": "1", "asOf": None, "isDelayed": False, "spark": [1, 2], "error": None}]

    def movers(self, limit=5):
        return {"gainers": [], "losers": [], "universe": "fake", "count": 0, "source": "fake"}

    def fundamentals(self, symbol):
        return {"symbol": symbol}

    def overview(self, *a, **k):
        return {"gainers": [], "losers": [], "majors": []}

    def instruments(self):
        return [Instrument(s, s, "CRYPTO") for s in self.prices], False
