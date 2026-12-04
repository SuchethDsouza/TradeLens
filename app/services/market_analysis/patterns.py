# Ported unchanged (logic) from the original TradeLens project; only imports adapted.
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from .models import Candle
from ...schemas.market_analysis import MatchQuality, Neckline, PatternPoint, PatternResult
from . import config as cfg
from .swings import Swing, find_swings, to_zigzag
from .validation import prepare_analysis_series


@dataclass
class _Match:
    pattern: str
    status: str  # FORMING | CONFIRMED
    quality: MatchQuality
    points: list[tuple[str, Swing]]
    neckline_start: tuple[int, float]  # (candle index, price)
    neckline_end: tuple[int, float]
    description: str
    end_index: int
    extras: dict = field(default_factory=dict)


def _quality_from_ratio(ratio: float) -> MatchQuality:
    if ratio <= cfg.QUALITY_STRONG_MAX_RATIO:
        return "STRONG"
    if ratio <= cfg.QUALITY_MODERATE_MAX_RATIO:
        return "MODERATE"
    return "WEAK"


def _first_close_beyond(
    series: Sequence[Candle], after_index: int, level_at: Callable[[int], float], below: bool
) -> Optional[int]:
    buf = cfg.PATTERN_BREAK_BUFFER_PCT / 100
    for i in range(after_index + 1, len(series)):
        level = level_at(i)
        close = series[i].close
        if below and close < level * (1 - buf):
            return i
        if not below and close > level * (1 + buf):
            return i
    return None


def _price(p: float) -> str:
    return f"{p:,.2f}"


# ---------------------------------------------------------------------
# Double Top / Double Bottom
# ---------------------------------------------------------------------


def _detect_double(pivots: Sequence[Swing], series: Sequence[Candle], top: bool) -> list[_Match]:
    matches: list[_Match] = []
    extreme_kind = "HIGH" if top else "LOW"
    tol = cfg.DOUBLE_EXTREME_TOLERANCE_PCT

    for i in range(1, len(pivots) - 2):
        prior, e1, mid, e2 = pivots[i - 1], pivots[i], pivots[i + 1], pivots[i + 2]
        if e1.kind != extreme_kind or e2.kind != extreme_kind:
            continue

        diff_pct = abs(e1.price - e2.price) / ((e1.price + e2.price) / 2) * 100
        if diff_pct > tol:
            continue

        if top:
            lesser = min(e1.price, e2.price)
            depth_pct = (lesser - mid.price) / lesser * 100
            prior_move_pct = (e1.price - prior.price) / prior.price * 100
        else:
            greater = max(e1.price, e2.price)
            depth_pct = (mid.price - greater) / mid.price * 100
            prior_move_pct = (prior.price - e1.price) / prior.price * 100
        if depth_pct < cfg.PATTERN_MIN_DEPTH_PCT or prior_move_pct < cfg.PATTERN_MIN_PRIOR_MOVE_PCT:
            continue
        if (
            mid.index - e1.index < cfg.PATTERN_MIN_PIVOT_SEPARATION
            or e2.index - mid.index < cfg.PATTERN_MIN_PIVOT_SEPARATION
        ):
            continue

        neckline = mid.price
        later = series[e2.index + 1 :]
        if top:
            if any(c.high > max(e1.price, e2.price) * (1 + tol / 100) for c in later):
                continue  # price made a new high above the pattern: invalidated
        else:
            if any(c.low < min(e1.price, e2.price) * (1 - tol / 100) for c in later):
                continue

        break_index = _first_close_beyond(series, e2.index, lambda _i: neckline, below=top)
        status = "CONFIRMED" if break_index is not None else "FORMING"
        last = len(series) - 1
        name = "DOUBLE_TOP" if top else "DOUBLE_BOTTOM"
        word, side, neck_side = ("peaks", "top", "below") if top else ("troughs", "bottom", "above")
        description = (
            f"Double {side}: two {word} at {_price(e1.price)} and {_price(e2.price)} "
            f"({diff_pct:.2f}% apart) around a {'pullback' if top else 'recovery'} to {_price(mid.price)} "
            f"(neckline). "
            + (
                f"Price has closed {neck_side} the neckline, so the structure is confirmed."
                if break_index is not None
                else f"Price has not yet closed {neck_side} the neckline, so it is still forming."
            )
        )
        matches.append(
            _Match(
                pattern=name,
                status=status,
                quality=_quality_from_ratio(diff_pct / tol),
                points=[
                    ("PEAK_1" if top else "TROUGH_1", e1),
                    ("TROUGH" if top else "PEAK", mid),
                    ("PEAK_2" if top else "TROUGH_2", e2),
                ],
                neckline_start=(mid.index, neckline),
                neckline_end=(last, neckline),
                description=description,
                end_index=e2.index,
            )
        )
    return matches


def detect_double_top(pivots, series):
    return _detect_double(pivots, series, top=True)


def detect_double_bottom(pivots, series):
    return _detect_double(pivots, series, top=False)


# ---------------------------------------------------------------------
# Head and Shoulders / Inverse Head and Shoulders
# ---------------------------------------------------------------------


def _detect_head_and_shoulders(
    pivots: Sequence[Swing], series: Sequence[Candle], top: bool
) -> list[_Match]:
    matches: list[_Match] = []
    outer_kind = "HIGH" if top else "LOW"

    for i in range(0, len(pivots) - 4):
        ls, t1, head, t2, rs = pivots[i : i + 5]
        if ls.kind != outer_kind or head.kind != outer_kind or rs.kind != outer_kind:
            continue

        gaps = [b.index - a.index for a, b in zip(pivots[i : i + 4], pivots[i + 1 : i + 5])]
        if min(gaps) < cfg.PATTERN_MIN_PIVOT_SEPARATION:
            continue

        shoulder_diff_pct = abs(ls.price - rs.price) / ((ls.price + rs.price) / 2) * 100
        if shoulder_diff_pct > cfg.HNS_SHOULDER_TOLERANCE_PCT:
            continue

        if top:
            ref = max(ls.price, rs.price)
            head_excess_pct = (head.price - ref) / ref * 100
        else:
            ref = min(ls.price, rs.price)
            head_excess_pct = (ref - head.price) / ref * 100
        if head_excess_pct < cfg.HNS_HEAD_MIN_PROMINENCE_PCT:
            continue

        neck_diff_pct = abs(t1.price - t2.price) / ((t1.price + t2.price) / 2) * 100
        if neck_diff_pct > cfg.HNS_NECKLINE_MAX_DIFF_PCT:
            continue

        def neckline_at(idx: int, _t1=t1, _t2=t2) -> float:
            return _t1.price + (_t2.price - _t1.price) * (idx - _t1.index) / (_t2.index - _t1.index)

        neck_at_head = neckline_at(head.index)
        depth_pct = (
            (head.price - neck_at_head) / head.price * 100
            if top
            else (neck_at_head - head.price) / neck_at_head * 100
        )
        if depth_pct < cfg.PATTERN_MIN_DEPTH_PCT:
            continue

        later = series[rs.index + 1 :]
        if top and any(c.high > head.price for c in later):
            continue  # price exceeded the head: invalidated
        if not top and any(c.low < head.price for c in later):
            continue

        break_index = _first_close_beyond(series, rs.index, neckline_at, below=top)
        status = "CONFIRMED" if break_index is not None else "FORMING"

        shoulder_ratio = shoulder_diff_pct / cfg.HNS_SHOULDER_TOLERANCE_PCT
        if shoulder_ratio <= cfg.QUALITY_STRONG_MAX_RATIO and head_excess_pct >= 2 * cfg.HNS_HEAD_MIN_PROMINENCE_PCT:
            quality: MatchQuality = "STRONG"
        elif shoulder_ratio <= cfg.QUALITY_MODERATE_MAX_RATIO:
            quality = "MODERATE"
        else:
            quality = "WEAK"

        last = len(series) - 1
        name = "HEAD_AND_SHOULDERS" if top else "INVERSE_HEAD_AND_SHOULDERS"
        title = "Head and shoulders" if top else "Inverse head and shoulders"
        beyond = "below" if top else "above"
        description = (
            f"{title}: shoulders at {_price(ls.price)} and {_price(rs.price)} "
            f"({shoulder_diff_pct:.2f}% apart) with the head at {_price(head.price)} "
            f"({head_excess_pct:.2f}% {'above' if top else 'below'} the nearer shoulder). "
            + (
                f"Price has closed {beyond} the neckline, so the structure is confirmed."
                if break_index is not None
                else f"Price has not yet closed {beyond} the neckline, so it is still forming."
            )
        )
        matches.append(
            _Match(
                pattern=name,
                status=status,
                quality=quality,
                points=[
                    ("LEFT_SHOULDER", ls),
                    ("LEFT_TROUGH" if top else "LEFT_PEAK", t1),
                    ("HEAD", head),
                    ("RIGHT_TROUGH" if top else "RIGHT_PEAK", t2),
                    ("RIGHT_SHOULDER", rs),
                ],
                neckline_start=(t1.index, t1.price),
                neckline_end=(last, neckline_at(last)),
                description=description,
                end_index=rs.index,
            )
        )
    return matches


def detect_head_and_shoulders(pivots, series):
    return _detect_head_and_shoulders(pivots, series, top=True)


def detect_inverse_head_and_shoulders(pivots, series):
    return _detect_head_and_shoulders(pivots, series, top=False)


# ---------------------------------------------------------------------
# Registry — the extension point.
# Triangles (ascending/descending/symmetrical) are deliberately NOT
# implemented: reliable triangle detection needs trendline fitting with
# touch-count and convergence rules, and a poor implementation would
# produce false positives. To add one later, write
# `detect_xxx(pivots, series) -> list[_Match]` and append it here.
# ---------------------------------------------------------------------
PATTERN_DETECTORS: list[Callable[[Sequence[Swing], Sequence[Candle]], list[_Match]]] = [
    detect_double_top,
    detect_double_bottom,
    detect_head_and_shoulders,
    detect_inverse_head_and_shoulders,
]

_QUALITY_RANK = {"WEAK": 0, "MODERATE": 1, "STRONG": 2}


def _rank(m: _Match) -> tuple:
    # Most recently completed first; then confirmed over forming; then
    # better structural match; then the larger structure.
    return (m.end_index, m.status == "CONFIRMED", _QUALITY_RANK[m.quality], len(m.points))


def detect_pattern(candles: Sequence[Candle]) -> PatternResult:
    """
    Deterministic chart-pattern detection on the 15m candles.
    Returns the single most recent structurally valid pattern, or
    NO_PATTERN / INSUFFICIENT_DATA. Descriptive only — no signals.
    """
    series = prepare_analysis_series(candles)
    if len(series) < cfg.PATTERN_MIN_CANDLES:
        return PatternResult(
            pattern="INSUFFICIENT_DATA",
            lookback=len(series),
            description=(
                f"Only {len(series)} closed 15m candles available; "
                f"at least {cfg.PATTERN_MIN_CANDLES} are needed."
            ),
        )

    window = series[-cfg.PATTERN_LOOKBACK_CANDLES :]
    pivots = to_zigzag(find_swings(window, cfg.PATTERN_SWING_WINDOW), cfg.PATTERN_MIN_SWING_MOVE_PCT)
    last_index = len(window) - 1

    matches: list[_Match] = []
    for detector in PATTERN_DETECTORS:
        matches.extend(detector(pivots, window))
    matches = [m for m in matches if last_index - m.end_index <= cfg.PATTERN_RECENCY_CANDLES]

    if not matches:
        return PatternResult(
            pattern="NO_PATTERN",
            lookback=len(window),
            description="No double top/bottom or head-and-shoulders structure detected in the recent 15m candles.",
        )

    best = max(matches, key=_rank)
    return PatternResult(
        pattern=best.pattern,
        status=best.status,
        match_quality=best.quality,
        start_time=best.points[0][1].timestamp,
        end_time=best.points[-1][1].timestamp,
        description=best.description,
        supporting_points=[
            PatternPoint(label=label, timestamp=s.timestamp, price=s.price) for label, s in best.points
        ],
        neckline=Neckline(
            start_time=window[best.neckline_start[0]].timestamp,
            start_price=best.neckline_start[1],
            end_time=window[best.neckline_end[0]].timestamp,
            end_price=best.neckline_end[1],
        ),
        lookback=len(window),
    )
