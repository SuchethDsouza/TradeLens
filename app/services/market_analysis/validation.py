# Ported unchanged (logic) from the original TradeLens project; only imports adapted.
from __future__ import annotations

from typing import Sequence

from .models import Candle
from .config import ANALYSIS_INTERVAL_MS


class InvalidAnalysisInputError(ValueError):
    """Candles are unsorted, duplicated or otherwise unusable."""


class InvalidAnalysisTimeframeError(InvalidAnalysisInputError):
    """The candle series is not a 15-minute series."""


def prepare_analysis_series(candles: Sequence[Candle]) -> list[Candle]:
    """
    The single gate every analysis engine passes its input through.

    1. Keeps CLOSED candles only — a still-forming candle has no
       settled high/low, so it must never create or move a swing point.
    2. Verifies the series really is 15m: strictly ascending, 15m-aligned
       open times, and a smallest spacing of exactly 15 minutes. A 1m, 5m,
       1h, 4h or 1D series is REJECTED here (not silently analysed), which
       is what makes the 15m-only rule enforceable in code and in tests.
    """
    closed = [c for c in candles if c.is_closed]
    if len(closed) < 2:
        return closed

    deltas = [b.timestamp - a.timestamp for a, b in zip(closed, closed[1:])]
    if any(d <= 0 for d in deltas):
        raise InvalidAnalysisInputError("Candles must be strictly ascending with no duplicates.")
    if min(deltas) != ANALYSIS_INTERVAL_MS:
        raise InvalidAnalysisTimeframeError(
            f"Analysis requires 15m candles; smallest candle spacing was {min(deltas) / 60000:g} minutes."
        )
    if any(c.timestamp % ANALYSIS_INTERVAL_MS for c in closed):
        raise InvalidAnalysisTimeframeError("Candle open times are not aligned to 15-minute boundaries.")
    return closed
