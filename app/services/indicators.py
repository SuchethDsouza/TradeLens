"""Python-side technical indicators. Used to give the AI assistant VERIFIED numbers
(the chart's overlays are computed separately in the browser for interactivity)."""
from __future__ import annotations

from statistics import pstdev


def sma(values: list[float], period: int) -> float | None:
    return sum(values[-period:]) / period if len(values) >= period else None


def ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    k = 2 / (period + 1)
    e = sum(values[:period]) / period
    for v in values[period:]:
        e = v * k + e * (1 - k)
    return e


def rsi(values: list[float], period: int = 14) -> float | None:
    if len(values) <= period:
        return None
    gains = losses = 0.0
    for i in range(1, period + 1):
        ch = values[i] - values[i - 1]
        gains, losses = gains + max(ch, 0), losses + max(-ch, 0)
    ag, al = gains / period, losses / period
    for i in range(period + 1, len(values)):
        ch = values[i] - values[i - 1]
        ag, al = (ag * (period - 1) + max(ch, 0)) / period, (al * (period - 1) + max(-ch, 0)) / period
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def bollinger(values: list[float], period: int = 20, k: float = 2.0):
    if len(values) < period:
        return None
    w = values[-period:]
    mid = sum(w) / period
    sd = pstdev(w)
    return {"upper": mid + k * sd, "middle": mid, "lower": mid - k * sd}


def snapshot(closes: list[float]) -> dict:
    r = lambda v: None if v is None else round(v, 4)  # noqa: E731
    bb = bollinger(closes)
    return {"lastClose": r(closes[-1]) if closes else None, "sma20": r(sma(closes, 20)), "sma50": r(sma(closes, 50)), "ema20": r(ema(closes, 20)),
            "ema50": r(ema(closes, 50)), "rsi14": r(rsi(closes)), "bollinger20": {k: r(v) for k, v in bb.items()} if bb else None}
