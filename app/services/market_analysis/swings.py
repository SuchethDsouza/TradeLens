# Ported unchanged (logic) from the original TradeLens project; only imports adapted.
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

from .models import Candle


@dataclass(frozen=True)
class Swing:
    index: int  # position in the analysed candle list
    timestamp: int  # candle open time, ms
    price: float
    kind: Literal["HIGH", "LOW"]


def find_swings(candles: Sequence[Candle], window: int) -> list[Swing]:
    """
    Fractal swing points. A candle is a swing HIGH when its high is
    strictly above the `window` highs before it and at least the
    `window` highs after it (and mirrored for LOWs). Because a swing
    needs `window` candles on its right, the newest `window` candles can
    never be swings yet — that is inherent to confirmed swings, not a bug.
    """
    swings: list[Swing] = []
    n = len(candles)
    for i in range(window, n - window):
        left = candles[i - window : i]
        right = candles[i + 1 : i + window + 1]
        high = candles[i].high
        low = candles[i].low
        if high > max(c.high for c in left) and high >= max(c.high for c in right):
            swings.append(Swing(i, candles[i].timestamp, high, "HIGH"))
        if low < min(c.low for c in left) and low <= min(c.low for c in right):
            swings.append(Swing(i, candles[i].timestamp, low, "LOW"))
    return swings


def to_zigzag(swings: Sequence[Swing], min_move_pct: float) -> list[Swing]:
    """
    Reduces raw swings to a strictly alternating HIGH/LOW pivot
    sequence. Consecutive same-kind swings collapse into the most
    extreme one; an opposite swing that moves less than `min_move_pct`
    from the previous pivot is treated as noise and ignored.
    """
    pivots: list[Swing] = []
    for s in swings:
        if not pivots:
            pivots.append(s)
            continue
        last = pivots[-1]
        if s.kind == last.kind:
            more_extreme = s.price > last.price if s.kind == "HIGH" else s.price < last.price
            if more_extreme:
                pivots[-1] = s
            continue
        move_pct = abs(s.price - last.price) / last.price * 100
        if move_pct >= min_move_pct:
            pivots.append(s)
    return pivots
