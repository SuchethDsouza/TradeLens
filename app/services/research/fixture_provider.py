"""SYNTHETIC test provider - NOT real market data.

Enabled only with ``RESEARCH_PROVIDER=fixture`` (refused when ENVIRONMENT=production). It exists so that pytest and Playwright can run
offline and deterministically. Every response is labelled with a provider name that says the data is
synthetic; the app never uses this provider unless explicitly configured.

Test symbols
  TESTCO.NS    profitable non-financial company, dividends, news
  TESTBANK.NS  financial-sector company (bank-style statements)
  LOSSCO.NS    loss-making, declining, rising debt (exercises N/M and risk flags)
  NODATA.NS    quote only: no statements, no dividends, thin history (missing-data handling)
  FAIL.NS      every call raises (provider outage handling)
Any other symbol -> SymbolNotFoundError.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Dict, List

from .errors import SymbolNotFoundError
from .market_data import MarketDataProvider

FIXTURE_NAME = "Test fixture - SYNTHETIC data, NOT real market data"
KNOWN = {"TESTCO.NS", "TESTBANK.NS", "LOSSCO.NS", "NODATA.NS", "FAIL.NS"}


def _fy_ends(n: int, today: date) -> List[str]:
    year = today.year if date(today.year, 3, 31) <= today - timedelta(days=60) else today.year - 1
    return [date(year - i, 3, 31).isoformat() for i in range(n - 1, -1, -1)]


def _quarter_ends(n: int, today: date) -> List[str]:
    ends = []
    y, m = today.year, ((today.month - 1) // 3) * 3
    cursor = date(y, m, 1) - timedelta(days=1) if m else date(y - 1, 12, 31)
    if cursor > today - timedelta(days=30):
        cursor = date(cursor.year, cursor.month, 1) - timedelta(days=1)
        while cursor.month not in (3, 6, 9, 12):
            cursor = date(cursor.year, cursor.month, 1) - timedelta(days=1)
    for _ in range(n):
        ends.append(cursor.isoformat())
        first = date(cursor.year, cursor.month, 1)
        for _ in range(3):
            first = (first - timedelta(days=1)).replace(day=1)
        cursor = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return list(reversed(ends))


def _company_rows(symbol: str, periods: List[str], scale: float) -> Dict[str, Dict[str, Any]]:
    n = len(periods)

    def series(start: float, step: float, mult: float = 1.0) -> List[float]:
        return [(start + step * i) * mult for i in range(n)]

    if symbol == "TESTCO.NS":
        rev = series(80e9, 11.5e9, scale)
        ni = [r * 0.14 for r in rev]
        op = [r * 0.20 for r in rev]
        income = {
            "revenue": rev, "cost_of_revenue": [r * 0.58 for r in rev], "gross_profit": [r * 0.42 for r in rev],
            "operating_expense": [r * 0.22 for r in rev], "operating_income": op, "ebitda": [o + r * 0.03 for o, r in zip(op, rev)],
            "depreciation": [r * 0.03 for r in rev], "interest_expense": [r * 0.01 for r in rev],
            "pretax_income": [r * 0.185 for r in rev], "tax_provision": [r * 0.045 for r in rev], "net_income": ni,
            "basic_eps": [x / 1e9 for x in ni], "diluted_eps": [x / 1.02e9 for x in ni],
        }
        balance = {
            "total_assets": series(120e9, 13e9, scale), "current_assets": series(45e9, 4e9, scale),
            "non_current_assets": series(75e9, 9e9, scale), "cash": series(12e9, 2e9, scale),
            "inventory": series(9e9, 1e9, scale), "total_liabilities": series(50e9, 3e9, scale),
            "current_liabilities": series(25e9, 2e9, scale), "non_current_liabilities": series(25e9, 1e9, scale),
            "short_term_debt": series(6e9, 0.3e9, scale), "long_term_debt": series(14e9, 0.8e9, scale),
            "total_debt": series(20e9, 1.1e9, scale), "total_equity": series(70e9, 11e9, scale),
        }
        cash = {
            "operating_cash_flow": [x * 1.2 for x in ni], "investing_cash_flow": series(-12e9, -1e9, scale),
            "financing_cash_flow": series(-4e9, -0.5e9, scale), "capex": series(-9e9, -0.8e9, scale),
            "free_cash_flow": [x * 1.2 + (-9e9 - 0.8e9 * i) * scale for i, x in enumerate(ni)],
            "beginning_cash": series(10e9, 2e9, scale), "ending_cash": series(12e9, 2e9, scale),
            "change_in_cash": [2e9 * scale] * n,
        }
    elif symbol == "TESTBANK.NS":
        rev = series(60e9, 8e9, scale)
        ni = [r * 0.22 for r in rev]
        income = {"revenue": rev, "operating_income": [r * 0.35 for r in rev], "interest_expense": [r * 0.45 for r in rev],
                  "pretax_income": [r * 0.30 for r in rev], "tax_provision": [r * 0.08 for r in rev], "net_income": ni,
                  "basic_eps": [x / 2e9 for x in ni], "diluted_eps": [x / 2.02e9 for x in ni]}
        balance = {"total_assets": series(900e9, 110e9, scale), "total_liabilities": series(820e9, 98e9, scale),
                   "total_debt": series(150e9, 15e9, scale), "total_equity": series(80e9, 12e9, scale),
                   "cash": series(40e9, 4e9, scale)}
        cash = {"operating_cash_flow": series(30e9, 5e9, scale), "investing_cash_flow": series(-20e9, -3e9, scale),
                "financing_cash_flow": series(10e9, 2e9, scale)}
    elif symbol == "LOSSCO.NS":
        rev = [x * scale for x in [50e9, 46e9, 41e9, 37e9, 34e9, 31e9, 28e9, 26e9][:n]]
        ni = [x * scale for x in [2e9, -1e9, -4e9, -6e9, -7e9, -7.5e9, -8e9, -8.5e9][:n]]
        op = [x * scale for x in [3e9, 0.5e9, -2e9, -3e9, -3.5e9, -3.8e9, -4e9, -4.2e9][:n]]
        income = {"revenue": rev, "operating_income": op, "interest_expense": [3e9 * scale] * n,
                  "pretax_income": ni, "net_income": ni, "basic_eps": [x / 1e9 for x in ni], "diluted_eps": [x / 1e9 for x in ni]}
        balance = {"total_assets": series(60e9, -1e9, scale), "current_assets": series(20e9, -1e9, scale),
                   "current_liabilities": series(25e9, 2e9, scale), "total_debt": series(30e9, 12e9, scale),
                   "total_equity": [x * scale for x in [20e9, 19e9, 15e9, 9e9, 5e9, 2e9, -1e9, -3e9][:n]],
                   "cash": series(4e9, -0.5e9, scale), "short_term_debt": series(8e9, 3e9, scale),
                   "long_term_debt": series(22e9, 9e9, scale)}
        cash = {"operating_cash_flow": series(1e9, -1.5e9, scale), "capex": series(-3e9, 0, scale),
                "investing_cash_flow": series(-3e9, 0, scale), "financing_cash_flow": series(2e9, 3e9, scale)}
    else:
        return {"income": {}, "balance": {}, "cashflow": {}}
    return {"income": income, "balance": balance, "cashflow": cash}


class FixtureProvider(MarketDataProvider):
    name = FIXTURE_NAME
    fail_all = False  # tests can flip this to simulate an outage

    def _check(self, symbol: str) -> None:
        if self.fail_all or symbol == "FAIL.NS":
            raise RuntimeError("simulated provider outage")
        if symbol not in KNOWN:
            raise SymbolNotFoundError(f"No data found for symbol {symbol}.")

    def fetch_info(self, symbol: str) -> Dict[str, Any]:
        self._check(symbol)
        base = {
            "TESTCO.NS": ("Testco Industries Limited (synthetic)", "Industrials", "Specialty Industrial Machinery", 400.0, 4.0e11),
            "TESTBANK.NS": ("Testbank Limited (synthetic)", "Financial Services", "Banks - Regional", 900.0, 1.8e12),
            "LOSSCO.NS": ("Lossco Limited (synthetic)", "Consumer Cyclical", "Apparel Retail", 35.0, 3.5e10),
            "NODATA.NS": ("Nodata Limited (synthetic)", None, None, 120.0, None),
        }[symbol]
        return {
            "name": base[0], "exchange": "NSE", "sector": base[1], "industry": base[2],
            "summary": "Synthetic company used only for automated tests. Not a real business.",
            "website": "https://example.com/" + symbol.split(".")[0].lower() if symbol != "NODATA.NS" else None,
            "country": "India", "employees": 1000.0, "price": base[3], "previous_close": base[3] * 0.99,
            "market_cap": base[4], "fifty_two_week_high": base[3] * 1.2, "fifty_two_week_low": base[3] * 0.7,
            "volume": 1.2e6, "average_volume": 1.0e6, "dividend_rate": 9.0 if symbol == "TESTCO.NS" else None,
            "currency": "INR", "financial_currency": "INR", "shares_outstanding": 1.0e9,
            "insiders_percent": 0.5 if symbol == "TESTCO.NS" else None,
            "institutions_percent": 0.3 if symbol == "TESTCO.NS" else None, "quote_type": "EQUITY",
            "officers": [{"name": "Test Officer", "title": "Chief Executive Officer (synthetic)", "age": 50.0}]
            if symbol == "TESTCO.NS" else [],
            "price_time": None,
        }

    def fetch_history(self, symbol: str) -> List[Dict[str, Any]]:
        self._check(symbol)
        today = date.today()
        days = 25 if symbol == "NODATA.NS" else 5 * 365 + 20
        rng = random.Random(symbol)
        price = 100.0 if symbol != "LOSSCO.NS" else 150.0
        bars = []
        start = today - timedelta(days=days)
        d = start
        while d <= today:
            if d.weekday() < 5:
                drift = 0.0004 if symbol != "LOSSCO.NS" else -0.0008
                o = price
                price = max(1.0, price * (1 + drift + rng.uniform(-0.015, 0.015)))
                bars.append({"time": d.isoformat(), "open": round(o, 2), "high": round(max(o, price) * 1.005, 2),
                             "low": round(min(o, price) * 0.995, 2), "close": round(price, 2),
                             "volume": float(rng.randint(500_000, 2_000_000))})
            d += timedelta(days=1)
        return bars

    def fetch_statements(self, symbol: str, period: str) -> Dict[str, Any]:
        self._check(symbol)
        today = date.today()
        periods = _fy_ends(4, today) if period == "annual" else _quarter_ends(8, today)
        scale = 1.0 if period == "annual" else 0.25
        data = _company_rows(symbol, periods, scale)
        out: Dict[str, Any] = {}
        for kind in ("income", "balance", "cashflow"):
            rows = data[kind]
            out[kind] = {"periods": periods if rows else [], "rows": {k: [float(v) for v in vals] for k, vals in rows.items()}}
        return out

    def fetch_dividends(self, symbol: str) -> Dict[str, Any]:
        self._check(symbol)
        if symbol != "TESTCO.NS":
            return {"dividends": [], "splits": []}
        today = date.today()
        divs = [{"date": (today - timedelta(days=d)).isoformat(), "amount": a}
                for d, a in ((100, 5.0), (280, 4.0), (470, 4.0), (650, 3.0), (840, 3.0))]
        return {"dividends": sorted(divs, key=lambda x: x["date"]),
                "splits": [{"date": (today - timedelta(days=900)).isoformat(), "ratio": 2.0}]}

    def fetch_news(self, symbol: str) -> List[Dict[str, Any]]:
        self._check(symbol)
        if symbol != "TESTCO.NS":
            return []
        return [{"title": "Testco reports results (synthetic headline)", "publisher": "Fixture Publisher",
                 "date": date.today().isoformat(), "url": "https://example.com/news/testco-results",
                 "summary": "Synthetic news item for tests."}]

    def search(self, query: str) -> List[Dict[str, Any]]:
        if self.fail_all:
            raise RuntimeError("simulated provider outage")
        q = query.lower()
        names = {"TESTCO.NS": "Testco Industries Limited (synthetic)", "TESTBANK.NS": "Testbank Limited (synthetic)",
                 "LOSSCO.NS": "Lossco Limited (synthetic)", "NODATA.NS": "Nodata Limited (synthetic)"}
        return [{"symbol": s, "name": n, "exchange": "NSE", "sector": None} for s, n in names.items()
                if q in s.lower() or q in n.lower()]
