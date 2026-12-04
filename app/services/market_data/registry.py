"""Single entry point that routes a symbol to the provider that owns it.

Tests (and offline demos) replace the providers with `set_providers(...)`, so no
automated test ever needs the internet.
"""
from __future__ import annotations

from .base import Instrument, MarketProvider, Quote, infer_market
from .binance import BinanceProvider, normalize_pair
from .us_market import USProvider, normalize_us_symbol
from .yahoo_finance import YahooFinanceProvider, normalize_symbol

_providers: dict[str, MarketProvider] = {}


def _ensure() -> None:
    if not _providers:
        _providers["STOCK"] = YahooFinanceProvider()
        _providers["US"] = USProvider()
        _providers["CRYPTO"] = BinanceProvider()


def set_providers(stock: MarketProvider | None = None, crypto: MarketProvider | None = None, us: MarketProvider | None = None) -> None:
    _ensure()
    if stock is not None:
        _providers["STOCK"] = stock
    if crypto is not None:
        _providers["CRYPTO"] = crypto
    if us is not None:
        _providers["US"] = us


def reset_providers() -> None:
    _providers.clear()


def provider_for_market(market: str) -> MarketProvider:
    _ensure()
    return _providers[market]


def canonical_symbol(symbol: str, market: str | None = None) -> tuple[str, str]:
    """Returns (canonical_symbol, market). Raises SymbolNotFound for junk input."""
    m = market or infer_market(symbol)
    if m == "CRYPTO":
        return normalize_pair(symbol), m
    return (normalize_us_symbol(symbol) if m == "US" else normalize_symbol(symbol)), m


def get_quote(symbol: str, market: str | None = None) -> Quote:
    sym, m = canonical_symbol(symbol, market)
    return provider_for_market(m).quote(sym)


def search(query: str, market: str | None = None, limit: int = 10) -> list[Instrument]:
    _ensure()
    markets = [market] if market in ("STOCK", "US", "CRYPTO") else ["STOCK", "US", "CRYPTO"]
    out: list[Instrument] = []
    for m in markets:
        try:
            out += _providers[m].search(query, limit)
        except Exception:
            if len(markets) == 1:
                raise
    return out[: limit * len(markets)]
