"""String enums shared by models, schemas and services."""
import enum


class Role(str, enum.Enum):
    USER = "user"
    ADMIN = "admin"


class Market(str, enum.Enum):
    STOCK = "STOCK"  # Indian equities, via yfinance, INR wallet
    US = "US"  # US equities & ETFs, via yfinance (symbols carry a .US suffix internally, e.g. AAPL.US), USD wallet
    CRYPTO = "CRYPTO"  # Binance spot pairs, USDT wallet


class Side(str, enum.Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, enum.Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"  # stop-loss: becomes a market order once the trigger is crossed


class OrderStatus(str, enum.Enum):
    PENDING = "PENDING"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class TradeStatus(str, enum.Enum):
    PLANNED = "PLANNED"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"


class TradeDirection(str, enum.Enum):
    BUY = "BUY"  # long
    SELL = "SELL"  # short (journal records only; the paper engine is long-only)


class MarketCondition(str, enum.Enum):
    TRENDING = "TRENDING"
    RANGING = "RANGING"
    VOLATILE = "VOLATILE"


class Motivation(str, enum.Enum):
    FOLLOWING_MY_PLAN = "FOLLOWING_MY_PLAN"
    VALID_OPPORTUNITY = "VALID_OPPORTUNITY"
    FOMO = "FOMO"
    REVENGE_TRADING = "REVENGE_TRADING"
    RECOVERING_LOSSES = "RECOVERING_LOSSES"
    OTHER = "OTHER"


class ExitReason(str, enum.Enum):
    TARGET_HIT = "TARGET_HIT"
    STOP_LOSS = "STOP_LOSS"
    MANUAL_EXIT = "MANUAL_EXIT"
    TRAILING_STOP = "TRAILING_STOP"
    PARTIAL_EXIT = "PARTIAL_EXIT"
    OTHER = "OTHER"


class TradeResult(str, enum.Enum):
    WIN = "WIN"
    LOSS = "LOSS"
    BREAKEVEN = "BREAKEVEN"


class PlanAdherence(str, enum.Enum):
    YES = "YES"
    PARTIALLY = "PARTIALLY"
    NO = "NO"


class ExperienceLevel(str, enum.Enum):
    BEGINNER = "BEGINNER"
    INTERMEDIATE = "INTERMEDIATE"
    ADVANCED = "ADVANCED"


class AlertDirection(str, enum.Enum):
    ABOVE = "ABOVE"
    BELOW = "BELOW"


class AlertStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    TRIGGERED = "TRIGGERED"
