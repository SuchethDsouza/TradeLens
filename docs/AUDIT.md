# TradeLens merge audit

Both original archives were extracted and read from source (not from their READMEs).
They are left untouched; the merged project lives in this separate directory.

## Project A — PaperTrade (`papertrade-stockapp-fixed.zip`)
Python/FastAPI + SQLite (raw `sqlite3`) + vanilla JS (~2.2k backend LOC, ~5.9k frontend LOC).

| Area | What the code actually does | Verdict |
|---|---|---|
| Auth | Opaque session token in HttpOnly cookie, PBKDF2-SHA256 (stdlib), roles `user`/`admin` | Reuse the cookie-session model; switch hashing to argon2 |
| Default admin | Auto-creates `admin` / `admin123` and prints it | **Security issue** — replaced by explicit env-based bootstrap |
| Money | `REAL` columns, float arithmetic, `1e-6` fudge factors | **Replace** with Decimal |
| Market data | yfinance with 15 s cache + retry; indices, movers (curated list), fundamentals, overview (stats/returns/analyst/holders/financials/news), search with static fallback | Reuse logic, restructure into a provider service |
| Trading | Market buy/sell, limit, stop-loss (SL-M), alerts, CSV export, account reset | Reuse concepts; rewrite engine |
| Pending orders / alerts | Evaluated **only when a browser polls** `/api/portfolio` | **Reliability gap** — replaced with a server-side scheduler |
| Idempotency | None | Add `client_request_id` |
| Transactions | No `BEGIN IMMEDIATE`; read-modify-write races possible | Fix |
| Admin | Users CRUD, role change, password reset, stats, all-orders, notice banner, Gemini key stored in DB in plaintext | Reuse features; API keys move to env only; add audit log |
| AI | Gemini chat with image attachments + portfolio context | Reuse as provider-based assistant |
| Frontend | ~25 ES-module files: overview, chart, compare, indicators, palette, alerts, theme, toast, bottom-nav, market-status | Reuse structure/ideas; rebuild on Lightweight Charts |
| Tests | One Python test file + Playwright e2e | Replace with new suite |

## Project B — TradeLens (`TradeLens_DemoTrading.zip`)
FastAPI + async SQLAlchemy + **PostgreSQL** + Alembic, React/TS/Vite/Tailwind (~6.3k backend, ~7.1k frontend LOC).

| Area | What the code actually does | Verdict |
|---|---|---|
| Auth | JWT access/refresh, bcrypt, email reset tokens, onboarding profile | Port reset-token flow; email optional, dev falls back to logging |
| Journal | PLANNED→ACTIVE→COMPLETED, checklist, R:R, Decimal P&L, edit only while PLANNED, double-complete guard | **Port faithfully**, including `CalculationService` rules |
| Analytics | Shared `compute_performance_stats` (win rate, profit factor, drawdown, avg R:R), strategy / market-condition / behavioural splits, equity curve, calendar heat-map | **Port faithfully** |
| Demo trading | Pure-Decimal engine, market orders only, per-user USDT account (no margin, no shorting), idempotency key, stale-price rejection, "add to journal" for closed sells | Port engine; extend with limit/stop |
| Binance | Public `data-api.binance.vision` REST + WS with reconnect; **only 3 whitelisted pairs** | Port; widen to searchable USDT pairs |
| Market analysis | Pure functions: swings, zig-zag, trend, double top/bottom, (inverse) head & shoulders, **always on 15m** | Port logic (rule preserved) |
| Chart | Lightweight Charts, SMA/EMA, drawing primitives (trend, h-line, v-line, rect) | Port to vanilla JS |
| AI | Anthropic + Groq providers, JSON trade/weekly/monthly review | Port |
| Tests | ~20 backend test files, frontend vitest | Port the pure-logic ones |
| `.env` in zip | Template only (no real secrets) | Not copied |

## Shared by both
Auth + roles, order history, portfolio P&L, theme handling, AI helper, market charts.

## Unique
- **Only PaperTrade:** Indian equities + indices, fundamentals/overview, movers, compare, alerts, admin panel, notice banner, command palette, CSV export, limit/SL orders.
- **Only TradeLens:** journal lifecycle, behavioural analytics, onboarding, Binance, trend/pattern detection, chart drawings, reset-password, AI reviews, Decimal engine.

## Incompatible / removed
PostgreSQL + asyncpg + Alembic, React/TS/Vite/Tailwind/Recharts, JWT refresh flow (replaced by cookie sessions), Postgres `ARRAY`/`UUID`/native enums.

## Decisions made (documented in README)
- Two virtual wallets: **INR** (stocks) and **USDT** (crypto) — never mixed.
- Long-only spot trading (neither project supported shorting). The journal can still *record* short trades.
- Indian-stock market orders while the market is closed fill at the last close and are flagged; pending orders never trigger while the market is closed.
- No live network was available in the build sandbox, so yfinance / Binance code paths are tested against fakes only.
