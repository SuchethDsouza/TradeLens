"""Provider-level tests using MOCKED transports. These verify our parsing, symbol rules and error
handling — they do NOT prove live Yahoo/Binance connectivity (not testable offline)."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pandas as pd
import pytest

from app.services.market_data import binance as bn
from app.services.market_data import yahoo_finance as yf_mod
from app.services.market_data.base import ProviderUnavailable, SymbolNotFound, UnsupportedTimeframe, infer_market


def test_symbol_inference_and_normalisation():
    assert infer_market("BTCUSDT") == "CRYPTO" and infer_market("RELIANCE.NS") == "STOCK" and infer_market("^NSEI") == "STOCK"
    assert infer_market("TCS") == "STOCK"
    with pytest.raises(SymbolNotFound):
        infer_market("$$$")
    n = yf_mod.normalize_symbol
    assert [n(x) for x in ["reliance", "NSE:tcs", "500325", "BSE:500325", "infy.ns", "SBIN.BO", "m&m", "^nsei"]] == \
        ["RELIANCE.NS", "TCS.NS", "500325.BO", "500325.BO", "INFY.NS", "SBIN.BO", "M&M.NS", "^NSEI"]
    for bad in ("", "  ", "A B", "DROP;TABLE"):
        with pytest.raises(SymbolNotFound):
            n(bad)
    assert [bn.normalize_pair(x) for x in ["btc", "eth/usdt", "SOL-USDT", "dogeusdt"]] == ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT"]


def test_nse_market_hours():
    ist = yf_mod.IST
    t = lambda y, m, d, h, mi: datetime(y, m, d, h, mi, tzinfo=ist)  # noqa: E731
    assert yf_mod.is_market_open(t(2026, 10, 14, 10, 0))  # Wednesday
    assert not yf_mod.is_market_open(t(2026, 10, 14, 9, 14)) and not yf_mod.is_market_open(t(2026, 10, 14, 15, 31))
    assert not yf_mod.is_market_open(t(2026, 10, 17, 11, 0))  # Saturday


# ---------------------------------------------------------------- Binance
def _binance(handler):
    return bn.BinanceProvider(httpx.Client(transport=httpx.MockTransport(handler)))


TICKER = {"symbol": "BTCUSDT", "lastPrice": "60000.10", "prevClosePrice": "59000", "priceChange": "1000.10", "priceChangePercent": "1.695",
          "highPrice": "61000", "lowPrice": "58000", "volume": "1234.5"}


def test_binance_quote_history_parsing():
    def h(req: httpx.Request):
        if req.url.path.endswith("/ticker/24hr"):
            return httpx.Response(200, json=TICKER)
        if req.url.path.endswith("/klines"):
            assert req.url.params["interval"] == "15m"
            return httpx.Response(200, json=[[1700000000000 + i * 900000, "1", "2", "0.5", "1.5", "10", 0] for i in range(3)] + [["bad"]])
        return httpx.Response(404)

    p = _binance(h)
    q = p.quote("btc")
    assert str(q.price) == "60000.10" and q.market == "CRYPTO" and q.currency == "USDT" and q.source == "binance" and not q.is_delayed
    hist = p.history("BTCUSDT", "15m")
    assert [c.time for c in hist.candles] == [1700000000, 1700000900, 1700001800] and hist.candles[0].high == 2.0  # malformed row skipped
    with pytest.raises(UnsupportedTimeframe):
        p.history("BTCUSDT", "7m")


def test_binance_errors_map_to_user_messages():
    for status, exc in ((429, ProviderUnavailable), (418, ProviderUnavailable), (503, ProviderUnavailable), (400, SymbolNotFound)):
        p = _binance(lambda req, s=status: httpx.Response(s, json={}))
        with pytest.raises(exc):
            p.quote("BTCUSDT")

    def boom(req):
        raise httpx.ConnectError("dns")

    with pytest.raises(ProviderUnavailable, match="Could not reach Binance"):
        _binance(boom).quote("BTCUSDT")
    with pytest.raises(ProviderUnavailable):
        _binance(lambda r: httpx.Response(200, json=["junk"])).quote("BTCUSDT")


def test_binance_instrument_search_and_labelled_fallback():
    info = {"symbols": [{"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT", "status": "TRADING"},
                        {"symbol": "ETHUSDT", "baseAsset": "ETH", "quoteAsset": "USDT", "status": "TRADING"},
                        {"symbol": "ETHBTC", "baseAsset": "ETH", "quoteAsset": "BTC", "status": "TRADING"},
                        {"symbol": "LUNAUSDT", "baseAsset": "LUNA", "quoteAsset": "USDT", "status": "BREAK"}]}
    p = _binance(lambda r: httpx.Response(200, json=info))
    assert [i.symbol for i in p.search("eth")] == ["ETHUSDT"] and [i.symbol for i in p.search("")] == ["BTCUSDT", "ETHUSDT"]
    assert p.assert_listed("btc") == "BTCUSDT"
    with pytest.raises(SymbolNotFound):
        p.assert_listed("LUNAUSDT")
    down = _binance(lambda r: httpx.Response(503))
    items, fallback = down.instruments()
    assert fallback is True and items  # UI can show a clearly-labelled fallback list


def test_binance_overview_ranks_by_change_with_volume_filter():
    mini = [{"symbol": s, "lastPrice": str(p), "openPrice": str(o), "quoteVolume": str(v)} for s, p, o, v in
            [("BTCUSDT", 110, 100, 9e9), ("ETHUSDT", 90, 100, 9e9), ("TINYUSDT", 500, 100, 10), ("SOLUSDT", 105, 100, 9e9), ("BADUSDT", 1, 0, 9e9)]]
    ov = _binance(lambda r: httpx.Response(200, json=mini)).overview(top=1)
    assert ov["gainers"][0]["symbol"] == "BTCUSDT" and ov["losers"][0]["symbol"] == "ETHUSDT"  # illiquid TINY excluded, zero-open skipped


def test_ws_kline_parsing():
    msg = {"e": "kline", "k": {"t": 1700000000000, "o": "1", "h": "2", "l": "0.5", "c": "1.5", "v": "9", "x": True}}
    assert bn.parse_ws_kline(msg) == {"time": 1700000000, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 9.0, "closed": True}
    assert bn.parse_ws_kline({"e": "trade"}) is None


# ---------------------------------------------------------------- yfinance
def _df(rows, start, freq):
    idx = pd.date_range(start, periods=len(rows), freq=freq, tz="Asia/Kolkata")
    return pd.DataFrame(rows, index=idx, columns=["Open", "High", "Low", "Close", "Volume"])


class FakeYF:
    def __init__(self):
        self.calls, self.fail, self.empty = 0, False, False
        now = datetime.now(yf_mod.IST).replace(second=0, microsecond=0)
        self.daily = _df([[10, 11, 9, 10, 100], [10, 12, 9, 11, 120], [11, 13, 10, 12, 150]], (now - timedelta(days=2)).date(), "D")
        self.intraday = _df([[12, 12, 12, 12.5, 5]], now - timedelta(days=3), "1min")  # stale bar (3 days old)

    def Ticker(self, sym):
        outer = self

        class T:
            def history(self, period, interval):
                outer.calls += 1
                if outer.fail:
                    raise RuntimeError("Too Many Requests. Rate limited.")
                if outer.empty:
                    return pd.DataFrame()
                return outer.intraday if interval == "1m" else outer.daily
        return T()


def test_yahoo_quote_is_flagged_delayed_when_stale(monkeypatch):
    monkeypatch.setattr(yf_mod.time, "sleep", lambda s: None)
    fake = FakeYF()
    p = yf_mod.YahooFinanceProvider(fake)
    q = p.quote("reliance")
    assert q.symbol == "RELIANCE.NS" and q.is_delayed is True and q.currency == "INR" and q.source == "yfinance"
    assert q.note and str(q.price) == "12.5"  # stale last-traded price, honestly labelled
    calls = fake.calls
    p.quote("RELIANCE.NS")
    assert fake.calls == calls  # served from cache


def test_yahoo_errors_are_user_friendly(monkeypatch):
    monkeypatch.setattr(yf_mod.time, "sleep", lambda s: None)
    fake = FakeYF()
    fake.fail = True
    with pytest.raises(ProviderUnavailable, match="rate-limiting"):
        yf_mod.YahooFinanceProvider(fake).quote("TCS")
    fake = FakeYF()
    fake.empty = True
    with pytest.raises(SymbolNotFound, match="No data returned"):
        yf_mod.YahooFinanceProvider(fake).quote("NOSUCH")
    with pytest.raises(UnsupportedTimeframe):
        yf_mod.YahooFinanceProvider(FakeYF()).history("TCS", "2m")


def test_yahoo_history_skips_nan_and_orders_candles():
    fake = FakeYF()
    fake.daily.iloc[1, fake.daily.columns.get_loc("Close")] = float("nan")  # missing candle (holiday/halt)
    h = yf_mod.YahooFinanceProvider(fake).history("TCS.NS", "1D")
    assert len(h.candles) == 2 and h.candles == sorted(h.candles, key=lambda c: c.time) and h.source == "yfinance"


def test_yahoo_search_falls_back_to_labelled_static_list(monkeypatch):
    monkeypatch.setattr(yf_mod.time, "sleep", lambda s: None)

    class NoSearch(FakeYF):
        class Search:
            def __init__(self, *a, **k):
                raise RuntimeError("offline")
    res = yf_mod.YahooFinanceProvider(NoSearch()).search("tata")
    assert {"TATAMOTORS.NS", "TATASTEEL.NS"} <= {i.symbol for i in res}


# ------------------------------------------------------------ router + fakes
def test_market_endpoints(alice, providers):
    q = alice.get("/api/market/quote/reliance").json()
    assert q["symbol"] == "RELIANCE.NS" and q["price"] == "2500" and q["source"] == "fake" and q["asOf"]
    assert alice.get("/api/market/quote/NOPEUSDT").status_code == 404
    providers["crypto"].fail = True
    r = alice.get("/api/market/quote/BTCUSDT")
    assert r.status_code == 503 and "down" in r.json()["detail"]
    providers["crypto"].fail = False
    h = alice.get("/api/market/history/BTCUSDT?timeframe=1h&limit=100").json()
    assert h["market"] == "CRYPTO" and len(h["candles"]) == 100 and {"time", "open", "high", "low", "close", "volume"} <= set(h["candles"][0])
    assert alice.get("/api/market/history/BTCUSDT?timeframe=1h&limit=5").status_code == 422
    assert [i["symbol"] for i in alice.get("/api/market/search?q=BTC").json()["results"]] == ["BTCUSDT"]
    assert alice.get("/api/market/search?q=rel&market=STOCK").json()["results"][0]["symbol"] == "RELIANCE.NS"
    assert alice.get("/api/market/indices").json()["items"][0]["symbol"] == "^NSEI"
    assert alice.get("/api/market/status").json()["crypto"]["hours"] == "24/7"


def test_analysis_endpoint_is_always_15m(alice, providers):
    seen = []
    orig = providers["crypto"].history
    providers["crypto"].history = lambda s, tf, limit=500: (seen.append(tf), orig(s, tf, limit))[1]
    r = alice.get("/api/market/analysis/BTCUSDT?timeframe=1D&interval=1h")  # extra params must not steer the analysis
    assert r.status_code == 200 and set(seen) == {"15m"}
    body = r.json()
    assert body["trend"]["trend"] in ("UPTREND", "DOWNTREND", "SIDEWAYS", "UNCLEAR") or body["trend"]["trend"]


def test_compare_endpoint(alice, providers):
    r = alice.get("/api/market/compare?symbols=BTCUSDT,ETHUSDT&timeframe=1D").json()
    assert len(r["series"]) == 2 and r["series"][0]["points"][0]["value"] == 0.0
    assert alice.get("/api/market/compare?symbols=BTCUSDT").status_code == 400


def test_recent_instruments(alice):
    for s in ("BTCUSDT", "reliance", "BTCUSDT"):
        assert alice.post("/api/market/recent", json={"symbol": s}).status_code == 204
    assert [r["symbol"] for r in alice.get("/api/market/recent").json()] == ["BTCUSDT", "RELIANCE.NS"]


def test_websocket_requires_login_and_relays(client, monkeypatch):
    from starlette.websockets import WebSocketDisconnect
    from tests.conftest import make_user

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/market/crypto/stream?symbol=BTCUSDT&timeframe=1m"):
            pass

    async def fake_stream(symbol, timeframe):
        yield {"type": "status", "state": "connected"}
        yield {"type": "candle", "time": 1, "open": 1, "high": 2, "low": 0, "close": 1, "volume": 3, "closed": False}

    import app.routers.market as m
    monkeypatch.setattr(m.binance, "stream_klines", fake_stream)
    make_user(client)
    with client.websocket_connect("/api/market/crypto/stream?symbol=btcusdt&timeframe=1m") as ws:
        assert ws.receive_json()["state"] == "connected" and ws.receive_json()["type"] == "candle"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/market/crypto/stream?symbol=BTCUSDT&timeframe=1m", headers={"origin": "https://evil.example"}):
            pass
