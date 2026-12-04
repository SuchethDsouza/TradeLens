"""Application settings, read from environment variables / a local .env file.

Nothing secret has a usable default: SECRET_KEY is generated per-process in
development if missing (sessions then reset on restart), and there is NO
default admin account — see ADMIN_EMAIL / ADMIN_PASSWORD in README.
"""
from __future__ import annotations

import secrets
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(BASE_DIR / ".env"), extra="ignore")

    APP_NAME: str = "TradeLens"
    ENVIRONMENT: str = "development"

    # --- security ---
    SECRET_KEY: str = ""  # used to HMAC session tokens; auto-generated if empty (dev only)
    SESSION_DAYS: int = 14
    COOKIE_SECURE: bool = False  # set true when served over HTTPS
    CORS_ORIGINS: str = ""  # comma-separated; empty = same-origin only
    MIN_PASSWORD_LENGTH: int = 8
    RATE_LIMIT_ATTEMPTS: int = 10
    RATE_LIMIT_WINDOW_SECONDS: int = 300

    # --- first administrator (explicit bootstrap, no default password) ---
    ADMIN_EMAIL: str = ""
    ADMIN_PASSWORD: str = ""

    # --- database ---
    DATABASE_URL: str = f"sqlite:///{BASE_DIR / 'data' / 'tradelens.db'}"

    # --- virtual money ---
    STOCK_STARTING_BALANCE: Decimal = Decimal("1000000")  # INR
    CRYPTO_STARTING_BALANCE: Decimal = Decimal("10000")  # USDT
    STOCK_FEE_RATE: Decimal = Decimal("0.0005")  # 0.05% of order value
    US_STARTING_BALANCE: Decimal = Decimal("10000")  # USD
    US_FEE_RATE: Decimal = Decimal("0.0005")  # 0.05% of order value
    CRYPTO_FEE_RATE: Decimal = Decimal("0.001")  # 0.10% of order value
    # "allow": Indian-stock market orders placed while NSE is closed fill at the
    # last close and are flagged. "reject": refuse them.
    # Hard per-order size caps (sanity limits; cash/collateral is always checked as well). Whole shares for stocks.
    STOCK_MAX_ORDER_QTY: Decimal = Decimal("100000")
    # ---- Intraday (MIS) for the Indian market, modelled on Zerodha: margin, cheaper brokerage, 15:20 IST auto square-off
    INTRADAY_LEVERAGE: Decimal = Decimal("5")            # 5x: Rs 100 share, qty 5 -> Rs 500 exposure, Rs 100 margin
    INTRADAY_FEE_RATE: Decimal = Decimal("0.0003")        # 0.03% of order value ...
    INTRADAY_FEE_CAP: Decimal = Decimal("20")             # ... or Rs 20 per order, whichever is lower
    INTRADAY_CUTOFF_HHMM: str = "15:20"                   # no new intraday orders from here; open positions are squared off
    INTRADAY_MARGIN_CALL_PCT: Decimal = Decimal("90")     # auto-exit when the loss reaches this % of the margin used
    US_MAX_ORDER_QTY: Decimal = Decimal("100000")
    CRYPTO_MAX_ORDER_QTY: Decimal = Decimal("1000000")
    PRICE_STALE_SECONDS: float = 30.0  # crypto: reject quotes older than this

    # --- background scheduler (pending orders + price alerts) ---
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_INTERVAL_SECONDS: float = 15.0

    # --- market data ---
    BINANCE_REST_BASE_URL: str = "https://data-api.binance.vision"
    BINANCE_WS_BASE_URL: str = "wss://data-stream.binance.vision"
    PROVIDER_TIMEOUT_SECONDS: float = 10.0
    QUOTE_CACHE_SECONDS: float = 15.0
    HISTORY_CACHE_SECONDS: float = 120.0

    # --- company research (yfinance statements, ratios, risks, reports) ---
    # "fixture" serves clearly-labelled SYNTHETIC data for tests/demos; it is refused when ENVIRONMENT=production.
    RESEARCH_PROVIDER: str = "yfinance"
    RESEARCH_PROVIDER_TIMEOUT_SECONDS: float = 25.0
    RESEARCH_CACHE_TTL_INFO_SECONDS: int = 900
    RESEARCH_CACHE_TTL_HISTORY_SECONDS: int = 3600
    RESEARCH_CACHE_TTL_FINANCIALS_SECONDS: int = 86400
    RESEARCH_CACHE_TTL_SEARCH_SECONDS: int = 3600
    RESEARCH_MAX_PEERS: int = 5
    RESEARCH_MAX_SAVED_REPORTS: int = 200  # per user
    RESEARCH_RATE_LIMIT_PER_MINUTE: int = 120  # per user; protects the shared (unofficial) Yahoo endpoint
    RESEARCH_AI_TIMEOUT_SECONDS: float = 45.0
    RESEARCH_DIAGNOSTICS_SYMBOL: str = "TCS.NS"  # used by GET /api/research/diagnostics (admin only)

    # --- AI: Google Gemini only (optional; the app works without it) ---
    # The administrator normally adds the key in Admin > AI Settings (stored encrypted in the database). GEMINI_API_KEY is only a fallback
    # used when no key has been saved there; GEMINI_MODEL is the model used until the admin picks one (a free-tier model).
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    AI_MAX_IMAGE_BYTES: int = 4_000_000

    # --- password-reset email (optional; falls back to logging the link in dev) ---
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    EMAIL_FROM: str = "noreply@tradelens.local"
    APP_BASE_URL: str = "http://127.0.0.1:8000"
    # --- Sign in with Google (optional): OAuth 2.0 Web client ID from Google Cloud Console (no secret needed for this flow) ---
    GOOGLE_CLIENT_ID: str = ""
    RESET_TOKEN_MINUTES: int = 30

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.SECRET_KEY:
        # Dev convenience only: sessions become invalid whenever the process restarts.
        object.__setattr__(s, "SECRET_KEY", secrets.token_urlsafe(48))
    return s


settings = get_settings()
