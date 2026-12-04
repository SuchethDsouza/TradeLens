"""Market-data provider abstraction, yfinance provider, normalisation and caching.

Layers
------
* ``MarketDataProvider`` - interface. Providers return plain JSON-serialisable dicts
  in the normalised shapes documented below (so results can be cached in SQLite).
* ``YFinanceProvider`` - real data from Yahoo Finance via the ``yfinance`` package.
* ``MarketDataService`` - async facade used by the rest of the app. It runs the
  blocking provider calls in a worker thread with a timeout (never blocking the
  event loop), caches results with per-dataset TTLs, falls back to stale cache when
  the provider fails, and attaches source / timestamp / cache-status metadata.

Normalised shapes
-----------------
info       : dict with snake_case keys (see ``INFO_FIELD_MAP``); missing values are None
history    : list of {"time": "YYYY-MM-DD", open, high, low, close, volume}
statements : {"income": S, "balance": S, "cashflow": S} where
             S = {"periods": [ISO dates ascending], "rows": {field_key: [float|None,...]}}
Missing values stay ``None`` - they are never replaced by zero.
"""
from __future__ import annotations

import asyncio
import logging
import math
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from ...config import settings
from .errors import AppError, ProviderUnavailableError, SymbolNotFoundError
from .store import cache_get, cache_set

# --------------------------------------------------------------------------
# Field maps (Yahoo label -> our key). Several labels may map to one key; the
# first one present in the data frame wins.
# --------------------------------------------------------------------------
INFO_FIELD_MAP = {
    "name": ["longName", "shortName"],
    "exchange": ["fullExchangeName", "exchange"],
    "sector": ["sector"],
    "industry": ["industry"],
    "summary": ["longBusinessSummary"],
    "website": ["website"],
    "country": ["country"],
    "employees": ["fullTimeEmployees"],
    "price": ["currentPrice", "regularMarketPrice"],
    "previous_close": ["previousClose", "regularMarketPreviousClose"],
    "market_cap": ["marketCap"],
    "fifty_two_week_high": ["fiftyTwoWeekHigh"],
    "fifty_two_week_low": ["fiftyTwoWeekLow"],
    "volume": ["volume", "regularMarketVolume"],
    "average_volume": ["averageVolume"],
    "dividend_rate": ["dividendRate"],
    "currency": ["currency"],
    "financial_currency": ["financialCurrency"],
    "shares_outstanding": ["sharesOutstanding"],
    "insiders_percent": ["heldPercentInsiders"],
    "institutions_percent": ["heldPercentInstitutions"],
    "quote_type": ["quoteType"],
}

STATEMENT_FIELD_MAP: Dict[str, Dict[str, List[str]]] = {
    "income": {
        "revenue": ["Total Revenue", "Operating Revenue"],
        "cost_of_revenue": ["Cost Of Revenue"],
        "gross_profit": ["Gross Profit"],
        "operating_expense": ["Operating Expense", "Total Expenses"],
        "operating_income": ["Operating Income", "Total Operating Income As Reported"],
        "ebitda": ["EBITDA"],
        "depreciation": ["Reconciled Depreciation", "Depreciation And Amortization In Income Statement"],
        "interest_expense": ["Interest Expense", "Interest Expense Non Operating"],
        "pretax_income": ["Pretax Income"],
        "tax_provision": ["Tax Provision"],
        "net_income": ["Net Income", "Net Income Common Stockholders"],
        "basic_eps": ["Basic EPS"],
        "diluted_eps": ["Diluted EPS"],
    },
    "balance": {
        "total_assets": ["Total Assets"],
        "current_assets": ["Current Assets"],
        "non_current_assets": ["Total Non Current Assets"],
        "cash": ["Cash And Cash Equivalents"],
        "inventory": ["Inventory"],
        "total_liabilities": ["Total Liabilities Net Minority Interest"],
        "current_liabilities": ["Current Liabilities"],
        "non_current_liabilities": ["Total Non Current Liabilities Net Minority Interest"],
        "short_term_debt": ["Current Debt", "Current Debt And Capital Lease Obligation"],
        "long_term_debt": ["Long Term Debt", "Long Term Debt And Capital Lease Obligation"],
        "total_debt": ["Total Debt"],
        "total_equity": ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"],
    },
    "cashflow": {
        "operating_cash_flow": ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"],
        "investing_cash_flow": ["Investing Cash Flow", "Cash Flow From Continuing Investing Activities"],
        "financing_cash_flow": ["Financing Cash Flow", "Cash Flow From Continuing Financing Activities"],
        "capex": ["Capital Expenditure"],
        "free_cash_flow": ["Free Cash Flow"],
        "beginning_cash": ["Beginning Cash Position"],
        "ending_cash": ["End Cash Position"],
        "change_in_cash": ["Changes In Cash"],
    },
}

logger = logging.getLogger("tradelens.research.provider")

def classify_provider_error(exc: BaseException) -> str:
    """Turn an unpredictable provider exception into a specific, user-readable reason."""
    text = f"{type(exc).__name__} {exc}".lower()
    tech = f" (technical: {type(exc).__name__})"
    if isinstance(exc, ImportError) or "importerror" in text or "modulenotfounderror" in text or "numpy" in text \
            or "has no attribute 'ticker'" in text:
        return ("A Python package in this app's environment is broken or incompatible (for example NumPy or pandas), so "
                "yfinance cannot run. This is a local installation problem, not a Yahoo Finance problem. Delete the "
                "virtual environment (.venv), recreate it with the same Python version, and run "
                "'pip install -r requirements.txt' again. See README, Troubleshooting." + tech)
    if "429" in text or "too many requests" in text or "rate limit" in text or "ratelimit" in text:
        return "Yahoo Finance is rate-limiting requests (too many requests). Wait a few minutes and try again." + tech
    if "timeout" in text or "timed out" in text:
        return "The request to Yahoo Finance timed out. Check your internet connection and try again." + tech
    if any(k in text for k in ("connection", "resolve", "dns", "ssl", "certificate", "proxy", "unreachable", "network")):
        return ("Cannot reach Yahoo Finance from this computer. Check your internet, VPN, proxy or firewall "
                "(finance.yahoo.com and query1/query2.finance.yahoo.com must be reachable)." + tech)
    if any(k in text for k in ("401", "403", "unauthorized", "forbidden", "crumb", "cookie", "blocked")):
        return ("Yahoo Finance refused the request (blocked or needs a fresh session). Run 'pip install -U yfinance', "
                "restart the server, and try again later." + tech)
    if any(k in text for k in ("json", "expecting value", "keyerror", "decode", "unreadable", "nonetype")):
        return ("Yahoo Finance returned a response the app could not read. This usually means yfinance is out of date: "
                "run 'pip install -U yfinance' and restart." + tech)
    return "The data provider failed with an unexpected error. See the server console for details." + tech


EMPTY_STATEMENT: Dict[str, Any] = {"periods": [], "rows": {}}


def clean_number(value: Any) -> Optional[float]:
    """Convert to float; NaN/inf/non-numeric become None (never 0)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def normalize_info(raw: Dict[str, Any]) -> Dict[str, Any]:
    info: Dict[str, Any] = {}
    for key, candidates in INFO_FIELD_MAP.items():
        value = None
        for cand in candidates:
            if raw.get(cand) not in (None, "", "N/A"):
                value = raw.get(cand)
                break
        if key in {"price", "previous_close", "market_cap", "fifty_two_week_high", "fifty_two_week_low",
                   "volume", "average_volume", "dividend_rate", "shares_outstanding",
                   "insiders_percent", "institutions_percent", "employees"}:
            value = clean_number(value)
        info[key] = value
    officers = []
    for officer in raw.get("companyOfficers") or []:
        if isinstance(officer, dict) and officer.get("name"):
            officers.append({
                "name": str(officer.get("name"))[:120],
                "title": str(officer.get("title") or "")[:160] or None,
                "age": clean_number(officer.get("age")),
            })
    info["officers"] = officers[:15]
    market_time = clean_number(raw.get("regularMarketTime"))
    info["price_time"] = (
        datetime.fromtimestamp(market_time, tz=timezone.utc).replace(microsecond=0).isoformat()
        if market_time else None
    )
    return info


def normalize_statement(frame: Any, kind: str) -> Dict[str, Any]:
    """Turn a yfinance statement DataFrame (rows=line items, columns=period ends) into
    the normalised shape. Pure function - unit-tested without network access."""
    if frame is None or getattr(frame, "empty", True):
        return {"periods": [], "rows": {}}
    columns = list(frame.columns)
    order = sorted(range(len(columns)), key=lambda i: columns[i])
    periods = []
    for i in order:
        col = columns[i]
        periods.append(col.date().isoformat() if hasattr(col, "date") else str(col)[:10])
    rows: Dict[str, List[Optional[float]]] = {}
    for key, labels in STATEMENT_FIELD_MAP[kind].items():
        for label in labels:
            if label in frame.index:
                series = frame.loc[label]
                if getattr(series, "ndim", 1) > 1:  # duplicate labels
                    series = series.iloc[0]
                rows[key] = [clean_number(series.iloc[i]) for i in order]
                break
    return {"periods": periods, "rows": rows}


# --------------------------------------------------------------------------
# Provider interface
# --------------------------------------------------------------------------
class MarketDataProvider(ABC):
    name: str = "provider"

    @abstractmethod
    def fetch_info(self, symbol: str) -> Dict[str, Any]: ...

    @abstractmethod
    def fetch_history(self, symbol: str) -> List[Dict[str, Any]]:
        """Daily bars covering up to five years."""

    @abstractmethod
    def fetch_statements(self, symbol: str, period: str) -> Dict[str, Any]: ...

    @abstractmethod
    def fetch_dividends(self, symbol: str) -> Dict[str, Any]:
        """{"dividends": [{"date","amount"}], "splits": [{"date","ratio"}]}"""

    @abstractmethod
    def fetch_news(self, symbol: str) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def search(self, query: str) -> List[Dict[str, Any]]: ...


class YFinanceProvider(MarketDataProvider):
    name = "Yahoo Finance via yfinance (delayed/end-of-day, unofficial)"

    @staticmethod
    def _ticker(symbol: str):
        import yfinance as yf  # imported lazily so tests never need the network stack

        return yf.Ticker(symbol)

    def fetch_info(self, symbol: str) -> Dict[str, Any]:
        """Full profile from ``Ticker.info``. That endpoint is the most fragile part of yfinance (it needs a
        Yahoo cookie/crumb and is often blocked or rate-limited), so when it fails or comes back empty we fall
        back to ``fast_info`` (price, market cap, 52-week range, currency) and leave profile fields missing."""
        ticker = self._ticker(symbol)
        raw: Dict[str, Any] = {}
        info_error: Optional[Exception] = None
        try:
            raw = ticker.info or {}
        except Exception as exc:  # noqa: BLE001 - provider errors are unpredictable
            info_error = exc
            logger.warning("Ticker.info failed for %s (%s: %s); trying fast_info", symbol, type(exc).__name__, exc)
        has_identity = raw.get("longName") or raw.get("shortName")
        has_price = raw.get("currentPrice") is not None or raw.get("regularMarketPrice") is not None
        if has_identity or has_price:
            return normalize_info(raw)
        return self._info_from_fast(ticker, symbol, info_error)

    @staticmethod
    def _info_from_fast(ticker: Any, symbol: str, info_error: Optional[Exception]) -> Dict[str, Any]:
        try:
            fast = ticker.fast_info
            def get(*keys: str) -> Any:
                for key in keys:
                    try:
                        value = fast[key]
                    except Exception:  # noqa: BLE001 - key missing or lazy fetch failed
                        continue
                    if value is not None:
                        return value
                return None
            price = clean_number(get("lastPrice", "last_price"))
            partial = {
                "currentPrice": price, "previousClose": get("previousClose", "previous_close"),
                "marketCap": get("marketCap", "market_cap"), "fiftyTwoWeekHigh": get("yearHigh", "year_high"),
                "fiftyTwoWeekLow": get("yearLow", "year_low"), "volume": get("lastVolume", "last_volume"),
                "averageVolume": get("threeMonthAverageVolume", "three_month_average_volume"),
                "currency": get("currency"), "exchange": get("exchange"), "quoteType": get("quoteType", "quote_type"),
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("fast_info also failed for %s (%s: %s)", symbol, type(exc).__name__, exc)
            raise (info_error or exc)
        if price is None:
            if info_error is not None:
                raise info_error  # provider problem, not "symbol does not exist"
            raise SymbolNotFoundError(f"No data found for symbol {symbol}. Check the ticker and exchange suffix.")
        return normalize_info(partial)

    def fetch_history(self, symbol: str) -> List[Dict[str, Any]]:
        frame = self._ticker(symbol).history(period="5y", interval="1d", auto_adjust=False)
        if frame is None or frame.empty:
            raise SymbolNotFoundError(f"No price history found for {symbol}.")
        bars = []
        for ts, row in frame.iterrows():
            close = clean_number(row.get("Close"))
            if close is None:
                continue
            bars.append({
                "time": ts.date().isoformat(),
                "open": clean_number(row.get("Open")),
                "high": clean_number(row.get("High")),
                "low": clean_number(row.get("Low")),
                "close": close,
                "volume": clean_number(row.get("Volume")),
            })
        if not bars:
            raise SymbolNotFoundError(f"No usable price history found for {symbol}.")
        return bars

    def fetch_statements(self, symbol: str, period: str) -> Dict[str, Any]:
        t = self._ticker(symbol)
        if period == "annual":
            frames = {"income": t.income_stmt, "balance": t.balance_sheet, "cashflow": t.cashflow}
        else:
            frames = {"income": t.quarterly_income_stmt, "balance": t.quarterly_balance_sheet,
                      "cashflow": t.quarterly_cashflow}
        return {kind: normalize_statement(frame, kind) for kind, frame in frames.items()}

    def fetch_dividends(self, symbol: str) -> Dict[str, Any]:
        t = self._ticker(symbol)
        dividends = [
            {"date": ts.date().isoformat(), "amount": clean_number(v)}
            for ts, v in t.dividends.items() if clean_number(v) is not None
        ]
        splits = [
            {"date": ts.date().isoformat(), "ratio": clean_number(v)}
            for ts, v in t.splits.items() if clean_number(v) is not None
        ]
        return {"dividends": dividends, "splits": splits}

    def fetch_news(self, symbol: str) -> List[Dict[str, Any]]:
        items = []
        for entry in (self._ticker(symbol).news or [])[:15]:
            if not isinstance(entry, dict):
                continue
            content = entry.get("content") if isinstance(entry.get("content"), dict) else None
            if content:  # newer yfinance format
                url = ((content.get("canonicalUrl") or {}).get("url")
                       or (content.get("clickThroughUrl") or {}).get("url"))
                items.append({
                    "title": content.get("title"),
                    "publisher": (content.get("provider") or {}).get("displayName"),
                    "date": (content.get("pubDate") or "")[:10] or None,
                    "url": url,
                    "summary": content.get("summary"),
                })
            else:  # older format
                ts = clean_number(entry.get("providerPublishTime"))
                items.append({
                    "title": entry.get("title"),
                    "publisher": entry.get("publisher"),
                    "date": datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat() if ts else None,
                    "url": entry.get("link"),
                    "summary": None,
                })
        return [i for i in items if i.get("title") and i.get("url")]

    @staticmethod
    def _parse_quotes(quotes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        results = []
        for q in quotes or []:
            symbol = str(q.get("symbol") or "")
            if q.get("quoteType") not in (None, "EQUITY") or not symbol.endswith((".NS", ".BO")):
                continue
            results.append({
                "symbol": symbol,
                "name": q.get("longname") or q.get("shortname") or symbol,
                "exchange": "NSE" if symbol.endswith(".NS") else "BSE",
                "sector": q.get("sectorDisp") or q.get("sector"),
            })
        return results

    def _search_once(self, query: str) -> List[Dict[str, Any]]:
        import yfinance as yf

        try:
            return self._parse_quotes(yf.Search(query, max_results=20, news_count=0).quotes)
        except Exception as exc:  # noqa: BLE001
            logger.warning("yfinance Search failed for %r (%s: %s); trying Yahoo's search endpoint directly",
                           query, type(exc).__name__, exc)
        import httpx

        resp = httpx.get("https://query2.finance.yahoo.com/v1/finance/search",
                         params={"q": query, "quotesCount": 20, "newsCount": 0, "lang": "en-IN", "region": "IN"},
                         headers={"User-Agent": "Mozilla/5.0 (compatible; TradeLensResearch/1.0)"},
                         timeout=10.0, follow_redirects=True)
        resp.raise_for_status()
        return self._parse_quotes(resp.json().get("quotes", []))


    def search(self, query: str) -> List[Dict[str, Any]]:
        """Yahoo returns only a handful of worldwide matches per query, so for short names the Indian listing can be
        pushed out (e.g. "ACC"). We therefore also ask for the exact NSE/BSE ticker forms and merge the results."""
        variants = [query]
        compact = query.strip()
        if compact and " " not in compact and "." not in compact:
            variants += [f"{compact}.NS", f"{compact}.BO"]
        merged: Dict[str, Dict[str, Any]] = {}
        last_error: Optional[Exception] = None
        for variant in variants:
            try:
                for item in self._search_once(variant):
                    merged.setdefault(item["symbol"], item)
            except Exception as exc:  # noqa: BLE001 - try the remaining variants
                last_error = exc
        if not merged and last_error is not None:
            raise last_error
        # exact ticker matches first, then NSE before BSE
        up = query.strip().upper()
        return sorted(merged.values(), key=lambda r: (r["symbol"].split(".")[0] != up, r["exchange"] != "NSE"))

# --------------------------------------------------------------------------
# Service
# --------------------------------------------------------------------------
class MarketDataService:
    def __init__(self, provider: MarketDataProvider):
        self.provider = provider

    # -- generic cached call ------------------------------------------------
    async def _cached(self, key: str, ttl: int, fn: Callable[..., Any], *args: Any) -> Dict[str, Any]:
        hit = cache_get(key, max_age=ttl)
        if hit:
            return {"data": hit["payload"], "meta": self._meta(hit["fetched_at"], "cached", hit["age_seconds"])}
        timeout = settings.RESEARCH_PROVIDER_TIMEOUT_SECONDS
        try:
            data = await asyncio.wait_for(asyncio.to_thread(fn, *args), timeout=timeout)
        except AppError:
            raise  # e.g. SymbolNotFoundError - not cached, not masked by stale data
        except asyncio.TimeoutError:
            return self._stale_or_raise(key, f"The data provider timed out after {int(timeout)}s.")
        except Exception as exc:  # provider/network errors are unpredictable
            # The user-facing message is generic; the real cause goes to the server console.
            logger.warning("Provider call failed (%s): %s: %s", key, type(exc).__name__, exc)
            reason = classify_provider_error(exc)
            return self._stale_or_raise(key, reason)
        fetched_at = cache_set(key, data)
        return {"data": data, "meta": self._meta(fetched_at, "fresh", 0)}

    def _stale_or_raise(self, key: str, reason: str) -> Dict[str, Any]:
        stale = cache_get(key)  # any age
        if stale:
            meta = self._meta(stale["fetched_at"], "stale_cache", stale["age_seconds"])
            meta["notice"] = f"{reason} Showing older cached data from {stale['fetched_at']}."
            return {"data": stale["payload"], "meta": meta}
        raise ProviderUnavailableError(reason)

    def _meta(self, retrieved_at: str, status: str, age: int) -> Dict[str, Any]:
        return {"source": self.provider.name, "retrieved_at": retrieved_at, "cache_status": status,
                "age_seconds": age, "notice": None}

    # -- datasets -----------------------------------------------------------
    async def get_info(self, symbol: str) -> Dict[str, Any]:
        return await self._cached(f"info:{symbol}", settings.RESEARCH_CACHE_TTL_INFO_SECONDS,
                                  self.provider.fetch_info, symbol)

    async def get_history(self, symbol: str) -> Dict[str, Any]:
        return await self._cached(f"history:{symbol}", settings.RESEARCH_CACHE_TTL_HISTORY_SECONDS,
                                  self.provider.fetch_history, symbol)

    async def get_statements(self, symbol: str, period: str) -> Dict[str, Any]:
        return await self._cached(f"statements:{symbol}:{period}", settings.RESEARCH_CACHE_TTL_FINANCIALS_SECONDS,
                                  self.provider.fetch_statements, symbol, period)

    async def get_dividends(self, symbol: str) -> Dict[str, Any]:
        return await self._cached(f"dividends:{symbol}", settings.RESEARCH_CACHE_TTL_FINANCIALS_SECONDS,
                                  self.provider.fetch_dividends, symbol)

    async def get_news(self, symbol: str) -> Dict[str, Any]:
        return await self._cached(f"news:{symbol}", settings.RESEARCH_CACHE_TTL_INFO_SECONDS,
                                  self.provider.fetch_news, symbol)

    async def search(self, query: str) -> Dict[str, Any]:
        return await self._cached(f"search:{query.lower()}", settings.RESEARCH_CACHE_TTL_SEARCH_SECONDS,
                                  self.provider.search, query)


# --------------------------------------------------------------------------
# Dependency wiring (swap the provider in tests via set_market_data_service)
# --------------------------------------------------------------------------
_service: Optional[MarketDataService] = None


def build_provider() -> MarketDataProvider:
    if settings.RESEARCH_PROVIDER == "fixture":
        if settings.ENVIRONMENT == "production":
            raise ProviderUnavailableError("The synthetic fixture provider is disabled when ENVIRONMENT=production.")
        from .fixture_provider import FixtureProvider

        return FixtureProvider()
    return YFinanceProvider()


def get_market_data_service() -> MarketDataService:
    global _service
    if _service is None:
        _service = MarketDataService(build_provider())
    return _service


def set_market_data_service(service: Optional[MarketDataService]) -> None:
    global _service
    _service = service
