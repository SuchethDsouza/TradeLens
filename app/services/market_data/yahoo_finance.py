"""Indian equities via yfinance (NSE `.NS`, BSE `.BO`).

yfinance scrapes Yahoo's unofficial endpoints: they are free but rate-limited, can
be delayed by ~15 minutes, and occasionally fail. Therefore every call is cached,
retried, time-boxed, and every quote says when it was observed and whether it is
live or merely the last available value.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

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
IST = ZoneInfo("Asia/Kolkata")

INDEX_SYMBOLS = [
    {"symbol": "^NSEI", "name": "Nifty 50", "currency": "INR", "region": "IN"},
    {"symbol": "^BSESN", "name": "Sensex", "currency": "INR", "region": "IN"},
    {"symbol": "^NSEBANK", "name": "Bank Nifty", "currency": "INR", "region": "IN"},
    {"symbol": "^GSPC", "name": "S&P 500", "currency": "USD", "region": "US"},
    {"symbol": "^IXIC", "name": "Nasdaq Composite", "currency": "USD", "region": "US"},
    {"symbol": "^DJI", "name": "Dow Jones", "currency": "USD", "region": "US"},
]

# Used (a) as the universe for gainers/losers and (b) as a labelled search fallback.
NSE_UNIVERSE = [
    ("RELIANCE.NS", "Reliance Industries"), ("TCS.NS", "Tata Consultancy Services"), ("INFY.NS", "Infosys"),
    ("HDFCBANK.NS", "HDFC Bank"), ("ICICIBANK.NS", "ICICI Bank"), ("SBIN.NS", "State Bank of India"),
    ("TATAMOTORS.NS", "Tata Motors"), ("ITC.NS", "ITC Limited"), ("WIPRO.NS", "Wipro"),
    ("BAJFINANCE.NS", "Bajaj Finance"), ("HINDUNILVR.NS", "Hindustan Unilever"), ("LT.NS", "Larsen & Toubro"),
    ("MARUTI.NS", "Maruti Suzuki"), ("SUNPHARMA.NS", "Sun Pharma"), ("BHARTIARTL.NS", "Bharti Airtel"),
    ("KOTAKBANK.NS", "Kotak Mahindra Bank"), ("AXISBANK.NS", "Axis Bank"), ("ASIANPAINT.NS", "Asian Paints"),
    ("TITAN.NS", "Titan Company"), ("ULTRACEMCO.NS", "UltraTech Cement"), ("NTPC.NS", "NTPC"),
    ("POWERGRID.NS", "Power Grid"), ("ONGC.NS", "ONGC"), ("COALINDIA.NS", "Coal India"),
    ("TATASTEEL.NS", "Tata Steel"), ("HCLTECH.NS", "HCL Technologies"), ("ADANIENT.NS", "Adani Enterprises"),
    ("M&M.NS", "Mahindra & Mahindra"), ("NESTLEIND.NS", "Nestle India"), ("TECHM.NS", "Tech Mahindra"),
]

# UI timeframe -> (yfinance interval, default period, resample rule or None)
_TF = {
    "1m": ("1m", "5d", None),
    "5m": ("5m", "1mo", None),
    "15m": ("15m", "1mo", None),
    "1h": ("1h", "6mo", None),
    "4h": ("1h", "1y", "4h"),  # Yahoo has no 4h bar: built from 1h, flagged in `note`
    "1D": ("1d", "2y", None),
    "1W": ("1wk", "5y", None),
    "1M": ("1mo", "max", None),
}


def normalize_symbol(raw: str, default_exchange: str = "NS") -> str:
    """Canonicalise user input to a Yahoo ticker.

    RELIANCE            -> RELIANCE.NS      (bare tickers default to NSE)
    nse:tcs / TCS.NS    -> TCS.NS
    BSE:500325 / 500325 -> 500325.BO        (all-digit codes are BSE scrip codes)
    RELIANCE.BO         -> RELIANCE.BO
    ^NSEI               -> ^NSEI            (indices untouched)
    """
    s = (raw or "").strip().upper()
    if not s:
        raise SymbolNotFound("Enter a stock symbol.")
    if s.startswith("^"):
        return s
    if ":" in s:
        ex, _, s = s.partition(":")
        default_exchange = "BO" if ex in ("BSE", "BO") else "NS"
    if s.endswith((".NS", ".BO")):
        base, ext = s[:-3], s[-2:]
    else:
        base, ext = s, ("BO" if s.isdigit() else default_exchange)
    if not re.match(r"^[A-Z0-9&\-]{1,20}$", base):
        raise SymbolNotFound(f"'{raw}' is not a valid NSE/BSE symbol.")
    return f"{base}.{ext}"


def is_market_open(now: datetime | None = None) -> bool:
    """NSE cash-market hours: Mon–Fri 09:15–15:30 IST. Exchange holidays are NOT known
    here; the quote's own bar timestamp (staleness check) covers that case."""
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute
    return 9 * 60 + 15 <= minutes <= 15 * 60 + 30


def _dec(v) -> Decimal | None:
    try:
        d = Decimal(str(float(v)))
    except (TypeError, ValueError, ArithmeticError):
        return None
    return d if d.is_finite() else None


class YahooFinanceProvider:
    market = "STOCK"
    source = "yfinance"
    currency = "INR"

    # Hooks a subclass (the US provider) overrides: symbol normalisation, the Yahoo ticker behind it, and trading hours.
    def norm(self, raw: str) -> str:
        return normalize_symbol(raw)

    def yh(self, symbol: str) -> str:
        return symbol

    def is_open(self) -> bool:
        return is_market_open()

    def __init__(self, yf_module=None):
        self._yf = yf_module  # injectable for tests; imported lazily otherwise
        self.cache = TTLCache()

    # -- plumbing ---------------------------------------------------------
    @property
    def yf(self):
        if self._yf is None:
            import yfinance as yf

            self._yf = yf
        return self._yf

    def _retry(self, fn, retries: int = 2):
        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                return fn()
            except Exception as e:  # yfinance raises many unrelated types
                last = e
                if attempt < retries:
                    time.sleep(0.6 * (attempt + 1))
        msg = str(last) or last.__class__.__name__
        if "Too Many Requests" in msg or "429" in msg:
            raise ProviderUnavailable("Yahoo Finance is rate-limiting requests. Please wait a minute and retry.") from last
        raise ProviderUnavailable(f"Could not reach Yahoo Finance ({msg[:120]}). Check your internet connection and retry.") from last

    def _frame(self, symbol: str, period: str, interval: str):
        return self.cache.get_or_fetch(
            ("hist", symbol, period, interval),
            settings.HISTORY_CACHE_SECONDS if interval not in ("1m",) else 20,
            lambda: self._retry(lambda: self.yf.Ticker(self.yh(symbol)).history(period=period, interval=interval)),
        )

    # -- search -----------------------------------------------------------
    def search(self, query: str, limit: int = 10) -> list[Instrument]:
        q = (query or "").strip()
        if not q:
            return []
        out: list[Instrument] = []
        try:
            res = self.cache.get_or_fetch(("search", q.lower()), 600, lambda: self._retry(lambda: self.yf.Search(q, max_results=15).quotes, 1))
            for item in res:
                sym = item.get("symbol") or ""
                if item.get("quoteType") in ("EQUITY", "ETF", "INDEX") and sym.endswith((".NS", ".BO")):
                    out.append(
                        Instrument(sym, item.get("shortname") or item.get("longname") or sym, "STOCK",
                                   "NSE" if sym.endswith(".NS") else "BSE", "INR", sym)
                    )
        except ProviderUnavailable:
            out = []
        if out:
            return out[:limit]
        # Labelled fallback so the UI still works offline; callers can tell via `source`.
        ql = q.lower()
        return [
            Instrument(s, n, "STOCK", "NSE", "INR", s)
            for s, n in NSE_UNIVERSE
            if ql in s.lower() or ql in n.lower()
        ][:limit]

    # -- quote ------------------------------------------------------------
    def quote(self, symbol: str) -> Quote:
        sym = self.norm(symbol)
        return self.cache.get_or_fetch(("quote", sym), settings.QUOTE_CACHE_SECONDS, lambda: self._build_quote(sym))

    def _build_quote(self, sym: str) -> Quote:
        daily = self._frame(sym, "5d", "1d")
        if daily is None or daily.empty:
            # yfinance swallows network errors and returns an EMPTY table, so "wrong ticker" and
            # "Yahoo unreachable / rate-limited" look identical here. Say so instead of guessing.
            raise SymbolNotFound(
                f"No data returned for '{sym}'. Either the ticker is wrong (NSE stocks end in .NS, BSE in .BO) "
                "or Yahoo Finance could not be reached / is rate-limiting — check your connection and try again."
            )
        closes = daily["Close"].dropna()
        last_close = _dec(closes.iloc[-1])
        prev_close = _dec(closes.iloc[-2]) if len(closes) > 1 else None
        price, as_of, delayed, note = last_close, self._ts(daily.index[-1]), True, "Last available daily close"

        # Prefer the freshest 1-minute bar when the session is (or just was) open.
        try:
            intraday = self._frame(sym, "1d", "1m")
            if intraday is not None and not intraday.empty:
                bar_ts = self._ts(intraday.index[-1])
                age = (datetime.now(timezone.utc) - bar_ts).total_seconds()
                price = _dec(intraday["Close"].dropna().iloc[-1]) or price
                as_of = bar_ts
                if age <= 20 * 60 and self.is_open():
                    delayed, note = False, None
                else:
                    note = "Market closed — last traded price"
                # previous close for the *session* is the daily bar before today's
                if len(closes) > 1 and daily.index[-1].date() == intraday.index[-1].date():
                    prev_close = _dec(closes.iloc[-2])
        except ProviderUnavailable:
            pass

        change = (price - prev_close) if price is not None and prev_close else None
        pct = (change / prev_close * 100).quantize(Decimal("0.01")) if change is not None and prev_close else None
        vol = daily["Volume"].iloc[-1] if "Volume" in daily else None
        return Quote(
            symbol=sym, market=self.market, price=price, previous_close=prev_close, change=change, change_percent=pct,
            high=_dec(daily["High"].iloc[-1]), low=_dec(daily["Low"].iloc[-1]),
            volume=_dec(vol) if vol == vol else None,
            currency=self.currency if self.market != "STOCK" else ("INR" if sym.endswith((".NS", ".BO")) or sym in ("^NSEI", "^BSESN", "^NSEBANK") else "USD"),
            as_of=as_of, source=self.source, market_open=self.is_open(), is_delayed=delayed, note=note,
        )

    @staticmethod
    def _ts(idx) -> datetime:
        ts = idx.to_pydatetime()
        return ts.astimezone(timezone.utc) if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

    # -- history ----------------------------------------------------------
    def history(self, symbol: str, timeframe: str, limit: int = 500) -> HistoryResult:
        if timeframe not in _TF:
            raise UnsupportedTimeframe(f"Unsupported timeframe '{timeframe}'. Use one of: {', '.join(_TF)}")
        sym = self.norm(symbol)
        interval, period, resample = _TF[timeframe]
        df = self._frame(sym, period, interval)
        if df is None or df.empty:
            raise SymbolNotFound(f"No historical candles returned for '{sym}' at {timeframe}. The symbol may be wrong, Yahoo Finance may be unreachable, or there may be no data for this timeframe.")
        note = None
        if resample:
            df = df.resample(resample).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
            note = "4h candles are aggregated from 1h data (Yahoo has no native 4h interval)."
        candles: list[Candle] = []
        for idx, row in df.iterrows():
            o, h, l, c = (row.get("Open"), row.get("High"), row.get("Low"), row.get("Close"))
            if any(v != v or v is None for v in (o, h, l, c)):  # skip NaN holes (halts/holidays)
                continue
            v = row.get("Volume")
            candles.append(Candle(int(self._ts(idx).timestamp()), float(o), float(h), float(l), float(c), float(v) if v == v and v is not None else 0.0))
        candles = sorted({c.time: c for c in candles}.values(), key=lambda c: c.time)[-limit:]
        if not candles:
            raise SymbolNotFound(f"No valid candles for '{sym}' at {timeframe}.")
        if timeframe in ("1m", "5m", "15m", "1h", "4h") and not self.is_open():
            note = ((note + " ") if note else "") + "Market is closed — showing the most recent session."
        return HistoryResult(sym, timeframe, candles, self.source, note, {"currency": self.currency})

    # -- extras (stocks only) ---------------------------------------------
    def indices(self, region: str | None = "IN") -> list[dict]:
        out = []
        for idx in INDEX_SYMBOLS:
            if region not in (None, "ALL") and idx["region"] != region:
                continue
            try:
                q = self.quote(idx["symbol"])
                spark_df = self._frame(idx["symbol"], "1mo", "1d")
                spark = [round(float(c), 2) for c in spark_df["Close"].dropna().tolist()] if spark_df is not None and not spark_df.empty else []
                out.append({**idx, "price": str(q.price), "change": None if q.change is None else str(q.change),
                            "changePercent": None if q.change_percent is None else str(q.change_percent),
                            "asOf": q.as_of.isoformat(), "isDelayed": q.is_delayed, "spark": spark, "error": None})
            except Exception as e:  # one failing index must not blank the strip
                out.append({**idx, "price": None, "change": None, "changePercent": None, "asOf": None, "isDelayed": True, "spark": [],
                            "error": getattr(e, "message", "unavailable")})
        return out

    def movers(self, limit: int = 5) -> dict:
        """Gainers/losers computed from real daily closes of a fixed NSE large-cap list."""
        def fetch():
            symbols = [s for s, _ in NSE_UNIVERSE]
            df = self._retry(lambda: self.yf.download(symbols, period="5d", interval="1d", group_by="ticker", progress=False, threads=True), 1)
            rows = []
            for sym, name in NSE_UNIVERSE:
                try:
                    closes = df[sym]["Close"].dropna()
                    if len(closes) < 2:
                        continue
                    last, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
                    rows.append({"symbol": sym, "name": name, "price": round(last, 2), "change": round(last - prev, 2),
                                 "changePercent": round((last - prev) / prev * 100, 2), "asOf": self._ts(closes.index[-1]).isoformat()})
                except Exception:
                    continue
            return rows

        rows = self.cache.get_or_fetch(("movers",), 120, fetch)
        ranked = sorted(rows, key=lambda r: r["changePercent"], reverse=True)
        return {"gainers": ranked[:limit], "losers": ranked[-limit:][::-1] if ranked else [], "universe": "30 NSE large-caps", "count": len(ranked), "source": self.source}

    def fundamentals(self, symbol: str) -> dict:
        sym = self.norm(symbol)
        info = self.cache.get_or_fetch(("info", sym), 3600, lambda: self._retry(lambda: self.yf.Ticker(self.yh(sym)).info, 1))
        if not info:
            raise SymbolNotFound(f"No fundamentals available for {sym}.")
        summary = info.get("longBusinessSummary") or ""
        if len(summary) > 420:
            summary = summary[:420].rsplit(" ", 1)[0] + "…"
        return {
            "symbol": sym, "name": info.get("longName") or info.get("shortName"), "marketCap": info.get("marketCap"),
            "peRatio": info.get("trailingPE"), "fiftyTwoWeekHigh": info.get("fiftyTwoWeekHigh"),
            "fiftyTwoWeekLow": info.get("fiftyTwoWeekLow"), "sector": info.get("sector"), "industry": info.get("industry"),
            "dividendYield": info.get("dividendYield"), "summary": summary or None, "currency": self.currency, "source": self.source,
        }

    def overview(self, symbol: str) -> dict:
        from .yahoo_overview import build_overview

        sym = self.norm(symbol)

        def fetch():
            t = self.yf.Ticker(self.yh(sym))
            info = self.cache.get_or_fetch(("info", sym), 3600, lambda: self._retry(lambda: t.info, 1)) or {}
            hist = self._frame(sym, "1y", "1d")
            if (hist is None or hist.empty) and not info:
                raise SymbolNotFound(f"No data for {sym}.")
            ok = hist is not None and not hist.empty
            return build_overview(sym, t, info, hist["Close"].dropna().tolist() if ok else [], hist["High"].dropna().tolist() if ok else [],
                                  hist["Low"].dropna().tolist() if ok else [], self.currency)

        return self.cache.get_or_fetch(("overview", sym), 3600, fetch)
