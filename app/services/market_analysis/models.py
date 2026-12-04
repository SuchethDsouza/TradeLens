from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Candle:
    """Analysis candle. `timestamp` is the OPEN time in MILLISECONDS (as in the original project)."""

    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    is_closed: bool = True
