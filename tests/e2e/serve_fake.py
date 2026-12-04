"""Starts the REAL TradeLens app on :8765 with FAKE market data, for browser end-to-end tests.

    python -m tests.e2e.serve_fake

Fake prices can be moved while it runs:  POST /__fake/price {"symbol": "BTCUSDT", "price": 55000}
This harness is for verifying the UI/server logic only — it says nothing about live Yahoo/Binance connectivity.
"""
import math
import os
import random
import sys
import tempfile
from datetime import datetime, timezone

tmp = tempfile.mkdtemp(prefix="tl-e2e-")
os.environ.update({"DATABASE_URL": f"sqlite:///{tmp}/e2e.db", "SECRET_KEY": "e2e-secret-key-e2e-secret-key-e2e", "ENVIRONMENT": "test",
                   "ADMIN_EMAIL": "admin@example.com", "ADMIN_PASSWORD": "BootstrapPass1!", "SCHEDULER_INTERVAL_SECONDS": "2", "RESEARCH_PROVIDER": "fixture"})  # SYNTHETIC research data

import uvicorn  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from app.main import app  # noqa: E402
from app.services.market_data import registry  # noqa: E402
from app.services.market_data.base import Candle, HistoryResult  # noqa: E402
from tests.fakes import FakeProvider  # noqa: E402


class Walk(FakeProvider):
    """Random-walk candles so charts look like charts (seeded, so identical each run)."""

    def history(self, symbol, timeframe, limit=500):
        p = float(self._price(symbol))
        step = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1D": 86400, "1W": 604800, "1M": 2592000}[timeframe]
        rnd = random.Random(f"{symbol}{timeframe}")
        end = (int(datetime.now(timezone.utc).timestamp()) // step) * step - step
        n, price, out = min(limit, 300), p * 0.9, []
        for i in range(n):
            o = price; price = max(0.01, price * (1 + rnd.gauss(0.0004, 0.01) + 0.003 * math.sin(i / 15)))
            h, l = max(o, price) * (1 + abs(rnd.gauss(0, .004))), min(o, price) * (1 - abs(rnd.gauss(0, .004)))
            out.append(Candle(end - step * (n - 1 - i), o, h, l, price, rnd.uniform(50, 500)))
        return HistoryResult(symbol, timeframe, out, "fake", None, {"currency": self.currency})

    def overview(self, *a, **k):
        if self.market == "CRYPTO":
            row = lambda s, c: {"symbol": s, "display": s[:-4] + "/USDT", "price": str(self.prices[s]), "changePercent": c, "quoteVolume": "1000000000"}
            return {"majors": [row("BTCUSDT", "1.2"), row("ETHUSDT", "-0.8")], "gainers": [row("BTCUSDT", "1.2")], "losers": [row("ETHUSDT", "-0.8")], "criteria": "fake data", "source": "fake"}
        return {}

    def movers(self, limit=5):
        r = lambda s, n, c: {"symbol": s, "name": n, "price": float(self.prices[s]), "change": 1, "changePercent": c, "asOf": None}
        return {"gainers": [r("RELIANCE.NS", "Reliance", 1.4)], "losers": [r("TCS.NS", "TCS", -0.9)], "universe": "fake list", "count": 2, "source": "fake"}

    def fundamentals(self, s):
        return {"symbol": s}

    def overview_stock(self, s):
        return {}


class StockWalk(Walk):
    def overview(self, symbol):
        return {"symbol": symbol, "currency": "INR", "company": {"name": "Fake Industries Ltd", "sector": "Energy", "industry": "Oil & Gas"},
                "stats": {"marketCap": 1.7e13, "peRatio": 24.5, "priceToBook": 2.1, "eps": 101.2, "beta": 0.9, "fiftyTwoWeekHigh": 3000, "fiftyTwoWeekLow": 2100},
                "returns": {"1M": 2.4, "6M": -1.1}, "analyst": {"recommendation": "buy", "target": {"mean": 2800}, "upsidePercent": 12.0}}


stock, crypto = StockWalk("STOCK", "INR"), Walk("CRYPTO", "USDT")
for s, p in (("RELIANCE.NS", 2500), ("TESTCO.NS", 1500), ("TCS.NS", 4000), ("HDFCBANK.NS", 1600), ("^NSEI", 24000), ("^BSESN", 79000), ("^NSEBANK", 52000), ("^GSPC", 5800), ("^IXIC", 18000), ("^DJI", 42000)):
    stock.set(s, p)
for s, p in (("BTCUSDT", 60000), ("ETHUSDT", 3000), ("SOLUSDT", 150)):
    crypto.set(s, p)
registry.set_providers(stock, crypto)


class P(BaseModel):
    symbol: str | None = None
    price: float | None = None
    stock_open: bool | None = None


@app.post("/__fake/price")
def set_price(b: P):
    for prov in (stock, crypto):
        if b.symbol and b.symbol in prov.prices and b.price is not None:
            prov.set(b.symbol, b.price)
    if b.stock_open is not None:
        stock.market_open = b.stock_open
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
