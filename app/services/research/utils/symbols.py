"""Symbol validation helpers.

We accept Yahoo-style symbols for Indian exchanges: ``RELIANCE.NS`` (NSE),
``500325.BO`` (BSE) or a bare code such as ``RELIANCE`` that the company
service resolves. Anything else is rejected before it can reach a provider
or the database.
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

from ..errors import InvalidSymbolError

SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,19}(\.(NS|BO))?$")
SUFFIX_EXCHANGE = {"NS": "NSE", "BO": "BSE"}


def validate_symbol(raw: Optional[str]) -> str:
    symbol = (raw or "").strip().upper()
    if not symbol or not SYMBOL_RE.match(symbol):
        raise InvalidSymbolError(
            "Invalid symbol. Use an NSE/BSE ticker such as RELIANCE, RELIANCE.NS or 500325.BO "
            "(letters, digits, '&' and '-' only)."
        )
    return symbol


def split_symbol(symbol: str) -> Tuple[str, Optional[str]]:
    if "." in symbol:
        code, suffix = symbol.rsplit(".", 1)
        return code, suffix
    return symbol, None


def exchange_for(symbol: str) -> Optional[str]:
    _, suffix = split_symbol(symbol)
    return SUFFIX_EXCHANGE.get(suffix) if suffix else None
