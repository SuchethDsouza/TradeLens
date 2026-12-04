"""Server-side execution prices. The browser NEVER supplies a price that is used to fill.

Rules (also documented in the README):
* CRYPTO: Binance 24h-ticker last price fetched by the server. Rejected if the
  provider fails.
* STOCK, market open and quote not delayed: filled at the latest traded price.
* STOCK / US, market closed / delayed:
    - NEW orders of every type (MARKET, LIMIT, STOP) are QUEUED as PENDING (trading_engine.place_order catches
      MarketClosed and validates against `reference_quote`).
    - Pending orders / SL / TP never trigger (`for_trigger=True` raises) until a live quote exists again; when the
      market opens the scheduler fills them at the live price.
"""
from __future__ import annotations

from decimal import Decimal

from .errors import MarketClosed, NotFound, PriceUnavailable
from .market_data import registry
from .market_data.base import MarketDataError, Quote, SymbolNotFound


def execution_quote(symbol: str, market: str, *, for_trigger: bool = False) -> tuple[Quote, str | None]:
    try:
        quote = registry.provider_for_market(market).quote(symbol)
    except SymbolNotFound as e:
        raise NotFound(e.message) from e
    except MarketDataError as e:
        raise PriceUnavailable(f"No market price is available right now ({e.message}). The order was not executed.") from e
    if quote.price is None or quote.price <= Decimal(0):
        raise PriceUnavailable("The market data provider returned no usable price. The order was not executed.")
    if market == "CRYPTO":
        return quote, None
    live = quote.market_open and not quote.is_delayed
    if live:
        return quote, None
    label = "US" if market == "US" else "Indian"
    if for_trigger:
        raise PriceUnavailable(f"The {label} stock market is closed; pending orders only trigger on live prices.")
    if quote.market_open:  # open, but the feed is stale
        raise MarketClosed(f"The {label} market price feed is delayed right now, so orders are not accepted. Please try again in a moment.")
    hours = "Mon–Fri 09:30–16:00 New York time" if market == "US" else "Mon–Fri 09:15–15:30 IST"
    raise MarketClosed(f"The {label} stock market is closed ({hours}). Orders can only be placed while it is open.")


def reference_quote(symbol: str, market: str) -> Quote:
    """Last known price, used only to validate and size an order that is QUEUED while the market is closed.
    It is never an execution price: queued orders fill at the first live price after the market opens."""
    try:
        quote = registry.provider_for_market(market).quote(symbol)
    except SymbolNotFound as e:
        raise NotFound(e.message) from e
    except MarketDataError as e:
        raise PriceUnavailable(f"No market price is available right now ({e.message}). The order was not queued.") from e
    if quote.price is None or quote.price <= Decimal(0):
        raise PriceUnavailable("The market data provider returned no usable price. The order was not queued.")
    return quote
