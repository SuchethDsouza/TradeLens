# Ported unchanged (logic) from the original TradeLens project; only imports adapted.
from __future__ import annotations

from typing import Optional, Sequence

from .models import Candle
from ...schemas.market_analysis import Strength, SwingPoint, TrendResult, TrendStructure
from . import config as cfg
from .swings import Swing, find_swings
from .validation import prepare_analysis_series


def _compare(previous: float, current: float) -> int:
    """+1 higher, -1 lower, 0 equal (within tolerance)."""
    change_pct = (current - previous) / previous * 100
    if change_pct > cfg.TREND_EQUAL_TOLERANCE_PCT:
        return 1
    if change_pct < -cfg.TREND_EQUAL_TOLERANCE_PCT:
        return -1
    return 0


def _comparisons(swings: Sequence[Swing]) -> list[int]:
    return [_compare(a.price, b.price) for a, b in zip(swings, swings[1:])]


def _sma_slope_pct(closes: Sequence[float]) -> Optional[float]:
    need = cfg.TREND_SMA_PERIOD + cfg.TREND_SLOPE_SPAN
    if len(closes) < need:
        return None
    sma_now = sum(closes[-cfg.TREND_SMA_PERIOD :]) / cfg.TREND_SMA_PERIOD
    past = closes[-need : -cfg.TREND_SLOPE_SPAN]
    sma_then = sum(past) / len(past)
    return (sma_now - sma_then) / sma_then * 100


def _points(swings: Sequence[Swing]) -> list[SwingPoint]:
    return [SwingPoint(timestamp=s.timestamp, price=s.price) for s in swings]


def _strength(agreeing: int, total: int) -> Strength:
    consistency = agreeing / total if total else 0
    if consistency >= 0.99 and total >= 4:
        return "STRONG"
    if consistency >= 0.75:
        return "MODERATE"
    return "WEAK"


def detect_trend(candles: Sequence[Candle]) -> TrendResult:
    """
    Deterministic, explainable trend classification of the 15m candles.

    Method (no AI, no prediction):
      1. Take the last TREND_LOOKBACK_CANDLES closed 15m candles.
      2. Find confirmed swing highs/lows and compare consecutive swings
         (higher/lower/equal) on each side.
      3. UPTREND  = highs and lows both mostly rising, the latest step on
                    neither side falling, AND the 20-period average rising.
         DOWNTREND = the mirror image.
         Anything else = SIDEWAYS (with the reason stated).
      4. If the window has too few swings to compare (a smooth ramp with
         no pullbacks), fall back to net price drift + average slope.
    """
    series = prepare_analysis_series(candles)
    if len(series) < cfg.TREND_MIN_CANDLES:
        return TrendResult(
            trend="INSUFFICIENT_DATA",
            lookback=len(series),
            reason=(
                f"Only {len(series)} closed 15m candles available; "
                f"at least {cfg.TREND_MIN_CANDLES} are needed."
            ),
        )

    window = series[-cfg.TREND_LOOKBACK_CANDLES :]
    all_swings = find_swings(window, cfg.TREND_SWING_WINDOW)
    highs = [s for s in all_swings if s.kind == "HIGH"][-cfg.TREND_MAX_SWINGS_PER_SIDE :]
    lows = [s for s in all_swings if s.kind == "LOW"][-cfg.TREND_MAX_SWINGS_PER_SIDE :]
    closes = [c.close for c in window]
    slope = _sma_slope_pct(closes)
    lookback = len(window)

    def result(trend, reason, strength=None, structure=None) -> TrendResult:
        return TrendResult(
            trend=trend,
            lookback=lookback,
            reason=reason,
            strength=strength,
            swing_highs=_points(highs),
            swing_lows=_points(lows),
            structure=structure,
            ma_slope_pct=round(slope, 4) if slope is not None else None,
        )

    slope_txt = f"{slope:+.2f}%" if slope is not None else "n/a"

    # ---- Not enough swings to read structure: use drift + average slope.
    if len(highs) < 2 or len(lows) < 2:
        drift = (closes[-1] - closes[0]) / closes[0] * 100
        if slope is not None and drift >= cfg.TREND_MIN_DRIFT_PCT and slope >= cfg.TREND_MIN_SLOPE_PCT:
            return result(
                "UPTREND",
                f"Price drifted {drift:+.2f}% over {lookback} candles with a rising "
                f"{cfg.TREND_SMA_PERIOD}-period average ({slope_txt}); no pullbacks large enough "
                "to form swing points.",
                strength="MODERATE" if drift >= 2 * cfg.TREND_MIN_DRIFT_PCT else "WEAK",
            )
        if slope is not None and drift <= -cfg.TREND_MIN_DRIFT_PCT and slope <= -cfg.TREND_MIN_SLOPE_PCT:
            return result(
                "DOWNTREND",
                f"Price drifted {drift:+.2f}% over {lookback} candles with a falling "
                f"{cfg.TREND_SMA_PERIOD}-period average ({slope_txt}); no rallies large enough "
                "to form swing points.",
                strength="MODERATE" if drift <= -2 * cfg.TREND_MIN_DRIFT_PCT else "WEAK",
            )
        return result(
            "SIDEWAYS",
            "Too few swing points to show directional structure and no persistent price drift "
            f"({drift:+.2f}% over {lookback} candles).",
        )

    high_cmp = _comparisons(highs)
    low_cmp = _comparisons(lows)
    structure = TrendStructure(
        higher_highs=high_cmp.count(1),
        lower_highs=high_cmp.count(-1),
        higher_lows=low_cmp.count(1),
        lower_lows=low_cmp.count(-1),
    )
    summary = (
        f"HH {structure.higher_highs}, LH {structure.lower_highs}, "
        f"HL {structure.higher_lows}, LL {structure.lower_lows}"
    )
    total = len(high_cmp) + len(low_cmp)

    structure_up = (
        structure.higher_highs > structure.lower_highs
        and structure.higher_lows > structure.lower_lows
        and high_cmp[-1] >= 0
        and low_cmp[-1] >= 0
    )
    structure_down = (
        structure.lower_highs > structure.higher_highs
        and structure.lower_lows > structure.higher_lows
        and high_cmp[-1] <= 0
        and low_cmp[-1] <= 0
    )
    slope_up = slope is not None and slope >= cfg.TREND_MIN_SLOPE_PCT
    slope_down = slope is not None and slope <= -cfg.TREND_MIN_SLOPE_PCT

    if structure_up and slope_up:
        agreeing = structure.higher_highs + structure.higher_lows
        return result(
            "UPTREND",
            f"Higher highs and higher lows over the last {lookback} candles ({summary}), "
            f"with the {cfg.TREND_SMA_PERIOD}-period average rising ({slope_txt}).",
            strength=_strength(agreeing, total),
            structure=structure,
        )
    if structure_down and slope_down:
        agreeing = structure.lower_highs + structure.lower_lows
        return result(
            "DOWNTREND",
            f"Lower highs and lower lows over the last {lookback} candles ({summary}), "
            f"with the {cfg.TREND_SMA_PERIOD}-period average falling ({slope_txt}).",
            strength=_strength(agreeing, total),
            structure=structure,
        )
    if structure_up or structure_down:
        direction = "rising" if structure_up else "falling"
        return result(
            "SIDEWAYS",
            f"Swing structure leans {direction} ({summary}) but the "
            f"{cfg.TREND_SMA_PERIOD}-period average does not confirm it ({slope_txt}); "
            "no consistent directional structure.",
            structure=structure,
        )
    return result(
        "SIDEWAYS",
        f"No consistent directional structure over the last {lookback} candles ({summary}).",
        structure=structure,
    )
