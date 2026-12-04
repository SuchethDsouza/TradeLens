from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel

# NOTE: `timeframe` is a Literal["15m"] on purpose — the analysis layer is
# 15-minute-only by project scope, and the type says so.

TrendType = Literal["UPTREND", "DOWNTREND", "SIDEWAYS", "INSUFFICIENT_DATA"]
Strength = Literal["WEAK", "MODERATE", "STRONG"]
PatternType = Literal[
    "DOUBLE_TOP",
    "DOUBLE_BOTTOM",
    "HEAD_AND_SHOULDERS",
    "INVERSE_HEAD_AND_SHOULDERS",
    "NO_PATTERN",
    "INSUFFICIENT_DATA",
]
PatternStatus = Literal["FORMING", "CONFIRMED"]
MatchQuality = Literal["WEAK", "MODERATE", "STRONG"]


class SwingPoint(BaseModel):
    timestamp: int  # candle OPEN time, ms since epoch
    price: float


class TrendStructure(BaseModel):
    """Counts of consecutive swing comparisons inside the lookback window."""

    higher_highs: int
    lower_highs: int
    higher_lows: int
    lower_lows: int


class TrendResult(BaseModel):
    trend: TrendType
    timeframe: Literal["15m"] = "15m"
    lookback: int  # number of closed 15m candles actually analysed
    reason: str
    # Strength of the HISTORICAL structure only — not a probability of
    # any future price movement.
    strength: Optional[Strength] = None
    swing_highs: List[SwingPoint] = []
    swing_lows: List[SwingPoint] = []
    structure: Optional[TrendStructure] = None
    ma_slope_pct: Optional[float] = None


class PatternPoint(BaseModel):
    label: str  # e.g. "PEAK_1", "HEAD", "RIGHT_SHOULDER"
    timestamp: int
    price: float


class Neckline(BaseModel):
    start_time: int
    start_price: float
    end_time: int
    end_price: float


class PatternResult(BaseModel):
    pattern: PatternType
    timeframe: Literal["15m"] = "15m"
    status: Optional[PatternStatus] = None
    # Structural similarity to the textbook shape — not a success probability.
    match_quality: Optional[MatchQuality] = None
    start_time: Optional[int] = None
    end_time: Optional[int] = None
    description: str
    supporting_points: List[PatternPoint] = []
    neckline: Optional[Neckline] = None
    lookback: int = 0


class MarketAnalysisResponse(BaseModel):
    pair: str
    timeframe: Literal["15m"] = "15m"
    as_of: Optional[int] = None  # open time (ms) of the last closed 15m candle analysed
    candles_analyzed: int
    trend: TrendResult
    pattern: PatternResult
    disclaimer: str = (
        "Descriptive technical analysis of past 15m price structure only. "
        "Not a trading signal, recommendation, or price prediction."
    )
