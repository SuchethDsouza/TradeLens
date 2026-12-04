"""US equities, ETFs and indices via yfinance.

Internal symbol convention: every US instrument carries a ``.US`` suffix (``AAPL.US``, ``BRK-B.US``, ``^GSPC.US``). That keeps the
market unambiguous everywhere (orders, positions, watchlists, journal) because a bare ``TCS`` already means an NSE stock. The suffix is
stripped before talking to Yahoo and re-added to everything that comes back. The wallet is in USD; hours are NYSE/Nasdaq regular
session (Mon–Fri 09:30–16:00 America/New_York — exchange holidays are NOT known, the quote's own bar timestamp covers that case).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .base import Instrument, ProviderUnavailable, SymbolNotFound
from .yahoo_finance import YahooFinanceProvider

NY = ZoneInfo("America/New_York")

US_INDEX_SYMBOLS = [
    {"symbol": "^GSPC.US", "name": "S&P 500", "currency": "USD", "region": "US"},
    {"symbol": "^IXIC.US", "name": "Nasdaq Composite", "currency": "USD", "region": "US"},
    {"symbol": "^DJI.US", "name": "Dow Jones", "currency": "USD", "region": "US"},
]

# Universe for gainers/losers (and a labelled search fallback): 30 large, liquid US companies.
US_UNIVERSE = [
    ("AAPL.US", "Apple"), ("MSFT.US", "Microsoft"), ("NVDA.US", "NVIDIA"), ("AMZN.US", "Amazon"), ("GOOGL.US", "Alphabet"),
    ("META.US", "Meta Platforms"), ("TSLA.US", "Tesla"), ("BRK-B.US", "Berkshire Hathaway"), ("JPM.US", "JPMorgan Chase"),
    ("V.US", "Visa"), ("UNH.US", "UnitedHealth"), ("XOM.US", "Exxon Mobil"), ("JNJ.US", "Johnson & Johnson"), ("WMT.US", "Walmart"),
    ("MA.US", "Mastercard"), ("PG.US", "Procter & Gamble"), ("HD.US", "Home Depot"), ("COST.US", "Costco"), ("AVGO.US", "Broadcom"),
    ("LLY.US", "Eli Lilly"), ("KO.US", "Coca-Cola"), ("PEP.US", "PepsiCo"), ("NFLX.US", "Netflix"), ("AMD.US", "AMD"),
    ("DIS.US", "Disney"), ("BAC.US", "Bank of America"), ("ORCL.US", "Oracle"), ("CRM.US", "Salesforce"), ("INTC.US", "Intel"),
    ("CSCO.US", "Cisco"),
]


def normalize_us_symbol(raw: str) -> str:
    """AAPL / aapl / NASDAQ:AAPL / AAPL.US -> AAPL.US ; BRK.B / BRK-B -> BRK-B.US ; ^GSPC -> ^GSPC.US."""
    s = (raw or "").strip().upper()
    if not s:
        raise SymbolNotFound("Enter a US stock symbol.")
    if ":" in s:
        s = s.split(":", 1)[1]
    if s.endswith((".NS", ".BO")):
        raise SymbolNotFound(f"'{raw}' is an Indian symbol. Use the Indian Market for NSE/BSE stocks.")
    if s.endswith(".US"):
        s = s[:-3]
    if s.startswith("^"):
        if not re.match(r"^\^[A-Z0-9]{1,8}$", s):
            raise SymbolNotFound(f"'{raw}' is not a valid index symbol.")
        return s + ".US"
    s = s.replace(".", "-")  # share classes: BRK.B -> BRK-B (Yahoo style)
    if not re.match(r"^[A-Z0-9]{1,6}(-[A-Z0-9]{1,2})?$", s):
        raise SymbolNotFound(f"'{raw}' is not a valid US ticker (examples: AAPL, MSFT, BRK-B).")
    return s + ".US"


def is_us_market_open(now: datetime | None = None) -> bool:
    now = (now or datetime.now(timezone.utc)).astimezone(NY)
    if now.weekday() >= 5:
        return False
    minutes = now.hour * 60 + now.minute
    return 9 * 60 + 30 <= minutes < 16 * 60


class USProvider(YahooFinanceProvider):
    market = "US"
    currency = "USD"

    def norm(self, raw: str) -> str:
        return normalize_us_symbol(raw)

    def yh(self, symbol: str) -> str:
        return symbol[:-3] if symbol.upper().endswith(".US") else symbol

    def is_open(self) -> bool:
        return is_us_market_open()

    def search(self, query: str, limit: int = 10) -> list[Instrument]:
        q = (query or "").strip()
        if not q:
            return []
        out: list[Instrument] = []
        try:
            res = self.cache.get_or_fetch(("us-search", q.lower()), 600, lambda: self._retry(lambda: self.yf.Search(q, max_results=15).quotes, 1))
            for item in res:
                sym = item.get("symbol") or ""
                # US tickers have no exchange suffix ('.') and are not futures/FX ('=') — that filters out RELIANCE.NS, SHEL.L, EURUSD=X …
                if item.get("quoteType") in ("EQUITY", "ETF") and sym and "." not in sym and "=" not in sym and not sym.startswith("^"):
                    out.append(Instrument(sym + ".US", item.get("shortname") or item.get("longname") or sym, "US",
                                          item.get("exchDisp") or item.get("exchange") or "US", "USD", sym))
        except ProviderUnavailable:
            out = []
        if out:
            return out[:limit]
        ql = q.lower()  # labelled offline fallback
        return [Instrument(s, n, "US", "US", "USD", s[:-3]) for s, n in US_UNIVERSE if ql in s.lower() or ql in n.lower()][:limit]

    def indices(self, region: str | None = None) -> list[dict]:  # noqa: ARG002 - same signature as the Indian provider
        out = []
        for idx in US_INDEX_SYMBOLS:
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
        """Gainers/losers from real daily closes of a fixed list of 30 US large caps."""
        def fetch():
            symbols = [self.yh(s) for s, _ in US_UNIVERSE]
            df = self._retry(lambda: self.yf.download(symbols, period="5d", interval="1d", group_by="ticker", progress=False, threads=True), 1)
            rows = []
            for sym, name in US_UNIVERSE:
                try:
                    closes = df[self.yh(sym)]["Close"].dropna()
                    if len(closes) < 2:
                        continue
                    last, prev = float(closes.iloc[-1]), float(closes.iloc[-2])
                    rows.append({"symbol": sym, "name": name, "price": round(last, 2), "change": round(last - prev, 2),
                                 "changePercent": round((last - prev) / prev * 100, 2), "asOf": self._ts(closes.index[-1]).isoformat()})
                except Exception:
                    continue
            return rows

        rows = self.cache.get_or_fetch(("us-movers",), 120, fetch)
        ranked = sorted(rows, key=lambda r: r["changePercent"], reverse=True)
        return {"gainers": ranked[:limit], "losers": ranked[-limit:][::-1] if ranked else [], "universe": "30 US large-caps", "count": len(ranked), "source": self.source}
