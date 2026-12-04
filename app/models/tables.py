"""The single TradeLens SQLite schema (replaces both original databases)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base, DecimalText, UTCDateTime, utcnow

ZERO = Decimal("0")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(10), default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)

    profile: Mapped["UserProfile"] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan")


class UserProfile(Base):
    __tablename__ = "user_profiles"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    onboarding_skipped: Mapped[bool] = mapped_column(Boolean, default=False)
    primary_market: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # STOCK | CRYPTO
    experience_level: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)
    default_timeframe: Mapped[str] = mapped_column(String(5), default="1D")
    theme: Mapped[str] = mapped_column(String(5), default="dark")
    risk_per_trade_pct: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    user: Mapped[User] = relationship(back_populates="profile")


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # HMAC of the cookie token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)


class PasswordResetOtp(Base):
    """A 6-digit one-time code emailed for password reset. Only an HMAC of the code is stored; wrong guesses are counted."""

    __tablename__ = "password_reset_otps"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)


# ---------------------------------------------------------------- paper trading
class TradingAccount(Base):
    """One virtual wallet per (user, market): INR for stocks, USDT for crypto."""

    __tablename__ = "trading_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "market", name="uq_account_user_market"),
        CheckConstraint("CAST(cash_balance AS REAL) >= 0", name="ck_cash_non_negative"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    market: Mapped[str] = mapped_column(String(10))
    currency: Mapped[str] = mapped_column(String(5))
    initial_balance: Mapped[Decimal] = mapped_column(DecimalText)
    cash_balance: Mapped[Decimal] = mapped_column(DecimalText)
    realized_pnl: Mapped[Decimal] = mapped_column(DecimalText, default=ZERO)
    total_fees: Mapped[Decimal] = mapped_column(DecimalText, default=ZERO)
    reset_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (UniqueConstraint("account_id", "symbol", name="uq_position_account_symbol"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("trading_accounts.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(30))
    quantity: Mapped[Decimal] = mapped_column(DecimalText)
    avg_entry_price: Mapped[Decimal] = mapped_column(DecimalText)
    realized_pnl: Mapped[Decimal] = mapped_column(DecimalText, default=ZERO)
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    stop_loss: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # auto-sell the whole position at/below this price
    take_profit: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # auto-sell the whole position at/above this price
    product: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)  # NULL / "CNC" = delivery, "MIS" = intraday (margin, auto square-off)
    leverage: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # MIS only: exposure / margin (e.g. 5)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("user_id", "client_request_id", name="uq_order_idempotency"),
        Index("ix_orders_status", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("trading_accounts.id", ondelete="CASCADE"))
    market: Mapped[str] = mapped_column(String(10))
    symbol: Mapped[str] = mapped_column(String(30))
    side: Mapped[str] = mapped_column(String(4))
    order_type: Mapped[str] = mapped_column(String(6))
    quantity: Mapped[Decimal] = mapped_column(DecimalText)
    limit_price: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # limit price OR stop trigger
    status: Mapped[str] = mapped_column(String(10))
    executed_price: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    value: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    fee: Mapped[Decimal] = mapped_column(DecimalText, default=ZERO)
    realized_pnl: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    entry_price_at_close: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # reject reason / price caveat
    stop_loss: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # BUY only: attached to the position when this order fills
    take_profit: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    trigger: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)  # STOP_LOSS / TAKE_PROFIT on automatic exits
    closed_qty: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # part of this order that closed an opposite position
    product: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)  # NULL / "CNC" = delivery, "MIS" = intraday
    client_request_id: Mapped[str] = mapped_column(String(64))
    journal_trade_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("journal_trades.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    executed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)


class Fill(Base):
    """Immutable ledger line written in the same transaction as the cash/position change."""

    __tablename__ = "fills"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("trading_accounts.id", ondelete="CASCADE"))
    symbol: Mapped[str] = mapped_column(String(30))
    side: Mapped[str] = mapped_column(String(4))
    quantity: Mapped[Decimal] = mapped_column(DecimalText)
    price: Mapped[Decimal] = mapped_column(DecimalText)
    value: Mapped[Decimal] = mapped_column(DecimalText)
    fee: Mapped[Decimal] = mapped_column(DecimalText)
    realized_pnl: Mapped[Decimal] = mapped_column(DecimalText, default=ZERO)
    cash_after: Mapped[Decimal] = mapped_column(DecimalText)
    closed_qty: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # >0 when this fill closed (part of) a position, 0 when it only opened/added; NULL = recorded before shorting existed
    executed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_watch_user_symbol"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(30))
    market: Mapped[str] = mapped_column(String(10))
    name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class RecentInstrument(Base):
    __tablename__ = "recent_instruments"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_recent_user_symbol"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(30))
    market: Mapped[str] = mapped_column(String(10))
    name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    viewed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PriceAlert(Base):
    __tablename__ = "price_alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(30))
    market: Mapped[str] = mapped_column(String(10))
    direction: Mapped[str] = mapped_column(String(5))
    target_price: Mapped[Decimal] = mapped_column(DecimalText)
    status: Mapped[str] = mapped_column(String(10), default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    triggered_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    triggered_price: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    seen: Mapped[bool] = mapped_column(Boolean, default=False)  # toast shown in the browser
    email_status: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)  # SENT | FAILED: <reason> | SKIPPED: <reason>


# --------------------------------------------------------------------- journal
class Strategy(Base):
    __tablename__ = "strategies"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_strategy_user_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)  # NULL = built-in
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)


class JournalTrade(Base):
    """A *journal* record. Never touches virtual cash; linked to the paper engine only
    when the user explicitly exports a closed order (source_order_id)."""

    __tablename__ = "journal_trades"
    __table_args__ = (Index("ix_journal_user_status", "user_id", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    strategy_id: Mapped[Optional[int]] = mapped_column(ForeignKey("strategies.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="PLANNED")
    market: Mapped[str] = mapped_column(String(10))
    symbol: Mapped[str] = mapped_column(String(30))
    direction: Mapped[str] = mapped_column(String(4))
    market_condition: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    confirmations: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON list
    motivation: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)  # free text (was a fixed list)
    rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    entry_price: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # PLANNED entry
    actual_entry_price: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)  # set on activation
    quantity: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    stop_loss: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    target_price: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    risk_amount: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    potential_reward: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    risk_reward_ratio: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    checklist_setup_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    checklist_risk_acceptable: Mapped[bool] = mapped_column(Boolean, default=False)
    checklist_stop_loss_defined: Mapped[bool] = mapped_column(Boolean, default=False)
    checklist_target_defined: Mapped[bool] = mapped_column(Boolean, default=False)
    exit_price: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    exit_reason: Mapped[Optional[str]] = mapped_column(String(15), nullable=True)
    fees: Mapped[Decimal] = mapped_column(DecimalText, default=ZERO)
    other_costs: Mapped[Decimal] = mapped_column(DecimalText, default=ZERO)
    gross_pnl: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    net_pnl: Mapped[Optional[Decimal]] = mapped_column(DecimalText, nullable=True)
    result: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    plan_adherence: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    reflection: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)  # created from a paper-trading order
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    activated_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)

    strategy: Mapped[Optional[Strategy]] = relationship()


# ------------------------------------------------------------------------- AI
class AIInsight(Base):
    __tablename__ = "ai_insights"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # TRADE | WEEKLY | MONTHLY | CHART
    journal_trade_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_trades.id", ondelete="CASCADE"), nullable=True)
    period_start: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    period_end: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    content: Mapped[str] = mapped_column(Text)  # JSON
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AIConversation(Base):
    """One chat thread of the AI assistant. Created by the first message (an empty New chat exists only in the browser)."""

    __tablename__ = "ai_conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    market: Mapped[Optional[str]] = mapped_column(String(6), nullable=True)  # STOCK | US | CRYPTO; NULL = chats from before markets were separated
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class AIMessage(Base):
    __tablename__ = "ai_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[Optional[int]] = mapped_column(ForeignKey("ai_conversations.id", ondelete="CASCADE"), nullable=True, index=True)  # NULL only for rows written before conversations existed
    role: Mapped[str] = mapped_column(String(10))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    images: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON list of data: URLs the user attached (already validated)
    kind: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # NULL = normal chat; "chart" = a chart analysis (cannot be edited or regenerated: it is built from verified data)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AIPreference(Base):
    """Per-user chat settings. A missing row (or NULL model) means: use the administrator's model, balanced answers, share account figures."""

    __tablename__ = "ai_preferences"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    model: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    reply_length: Mapped[str] = mapped_column(String(10), default="balanced")  # concise | balanced | detailed
    use_context: Mapped[bool] = mapped_column(Boolean, default=True)  # send the user's paper-account and journal figures with chat questions


# -------------------------------------------------------------- company research
class ProviderCache(Base):
    """Shared (non-private) cache of Yahoo Finance research data, so many users don't multiply upstream requests."""

    __tablename__ = "provider_cache"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[str] = mapped_column(String(40))
    fetched_epoch: Mapped[float] = mapped_column(Float)


class ResearchReport(Base):
    """A saved company research report. PRIVATE to its owner (user_id), like every other user record."""

    __tablename__ = "research_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(30))
    company_name: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    title: Mapped[str] = mapped_column(String(220))
    mode: Mapped[str] = mapped_column(String(15))  # deterministic | ai
    content_json: Mapped[str] = mapped_column(Text)
    generated_at: Mapped[str] = mapped_column(String(40))
    data_retrieved_at: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)


# ----------------------------------------------------------------------- admin
class Announcement(Base):
    __tablename__ = "announcements"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    message: Mapped[str] = mapped_column(String(500))
    level: Mapped[str] = mapped_column(String(10), default="info")  # priority: info (normal) | warning (high) | critical (urgent)
    updated_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class UserNotification(Base):
    """A message an administrator sent to one user (one row per recipient; rows of one send share a batch_id)."""
    __tablename__ = "user_notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    batch_id: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(120))
    message: Mapped[str] = mapped_column(String(1000))
    category: Mapped[str] = mapped_column(String(20), default="general")
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    read_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime, nullable=True)


class AdminAuditEvent(Base):
    __tablename__ = "admin_audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    admin_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(50))
    target_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    detail: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
