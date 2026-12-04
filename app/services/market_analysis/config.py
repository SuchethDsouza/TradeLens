# Ported unchanged (logic) from the original TradeLens project; only imports adapted.
"""
Single home for every tunable in the 15m analysis layer — no magic
numbers scattered through the algorithms. All percentages are in
percent units (0.4 means 0.4%).
"""

# ---- Scope (hard project requirement) -------------------------------
ANALYSIS_TIMEFRAME = "15m"          # Trend & Pattern detection ALWAYS use this
ANALYSIS_INTERVAL_MS = 15 * 60 * 1000
ANALYSIS_HISTORY_CANDLES = 300      # how many 15m candles the service fetches (~75h)

# ---- Trend detection ------------------------------------------------
TREND_LOOKBACK_CANDLES = 96         # 24h of 15m candles
TREND_MIN_CANDLES = 60              # below this -> INSUFFICIENT_DATA
TREND_SWING_WINDOW = 4              # a swing needs 4 lower/higher bars on each side (1h)
TREND_MAX_SWINGS_PER_SIDE = 4       # compare the most recent N swing highs / N swing lows
TREND_EQUAL_TOLERANCE_PCT = 0.05    # swings within this are "equal", not higher/lower
TREND_SMA_PERIOD = 20
TREND_SLOPE_SPAN = 20               # SMA now vs SMA this many candles ago
TREND_MIN_SLOPE_PCT = 0.10          # SMA must move at least this much to confirm direction
TREND_MIN_DRIFT_PCT = 1.0           # fallback (no swings): minimum net move over the window

# ---- Pattern detection ----------------------------------------------
PATTERN_LOOKBACK_CANDLES = 200      # ~50h
PATTERN_MIN_CANDLES = 60
PATTERN_SWING_WINDOW = 3
PATTERN_MIN_SWING_MOVE_PCT = 0.4    # zig-zag filter: ignore opposite swings smaller than this
PATTERN_RECENCY_CANDLES = 40        # last pivot must be this recent to be reported (~10h)
PATTERN_MIN_DEPTH_PCT = 0.6         # trough/peak between the two extremes must be this deep
PATTERN_MIN_PRIOR_MOVE_PCT = 0.6    # double top/bottom needs a prior advance/decline
PATTERN_MIN_PIVOT_SEPARATION = 4    # candles between consecutive structural pivots
PATTERN_BREAK_BUFFER_PCT = 0.05     # close must be this far beyond the neckline to CONFIRM

DOUBLE_EXTREME_TOLERANCE_PCT = 0.4  # the two tops/bottoms must be within this of each other
HNS_SHOULDER_TOLERANCE_PCT = 1.0    # shoulders within this of each other
HNS_HEAD_MIN_PROMINENCE_PCT = 0.5   # head must exceed the higher shoulder by this
HNS_NECKLINE_MAX_DIFF_PCT = 1.5     # the two neckline troughs may differ by at most this

# Match-quality bands: ratio of (measured deviation / allowed tolerance).
QUALITY_STRONG_MAX_RATIO = 0.33
QUALITY_MODERATE_MAX_RATIO = 0.66
