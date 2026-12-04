"""Trend + pattern analysis. ALWAYS 15m candles, whatever timeframe the chart shows.

`analyze` takes only a symbol: there is deliberately no timeframe parameter, so no
caller or query string can steer the analysis onto another interval (project rule).
"""
from __future__ import annotations

import time

from ...schemas.market_analysis import MarketAnalysisResponse
from ..market_data import registry
from ..market_data.base import infer_market
from .config import ANALYSIS_HISTORY_CANDLES, ANALYSIS_INTERVAL_MS, ANALYSIS_TIMEFRAME
from .models import Candle
from .patterns import detect_pattern
from .trend import detect_trend
from .validation import prepare_analysis_series


def to_analysis_candles(candles, now: float | None = None) -> list[Candle]:
    now = now if now is not None else time.time()
    out = []
    for c in candles:
        ts = c.time * 1000
        out.append(Candle(ts, c.open, c.high, c.low, c.close, c.volume, is_closed=(ts + ANALYSIS_INTERVAL_MS) / 1000 <= now))
    return out


def analyze(symbol: str, market: str | None = None) -> MarketAnalysisResponse:
    sym, mkt = registry.canonical_symbol(symbol, market)
    hist = registry.provider_for_market(mkt).history(sym, ANALYSIS_TIMEFRAME, ANALYSIS_HISTORY_CANDLES)
    series = prepare_analysis_series(to_analysis_candles(hist.candles))
    return MarketAnalysisResponse(
        pair=sym, as_of=series[-1].timestamp if series else None, candles_analyzed=len(series),
        trend=detect_trend(series), pattern=detect_pattern(series),
    )
