# TradeLens
------------------------------------------------------------
Available at primary URL https://tradelens-yslv.onrender.com
------------------------------------------------------------

**Paper trading · trading journal · market analysis · company research — with virtual money only.**

TradeLens merges three earlier projects (*PaperTrade*: Indian-stock paper trading; *TradeLens*: crypto trading journal; *Company Research*: fundamentals, ratios and risk checklists for NSE/BSE companies) into one web application built on a deliberately small stack:

| Layer | Technology |
|---|---|
| Frontend | HTML5, CSS3, **vanilla JavaScript (ES modules)** — no framework, no build step |
| Charts | **TradingView Lightweight Charts** (financial charts), Chart.js (doughnut / equity curve) — both vendored in `static/vendor/` |
| Backend | **Python, FastAPI, Uvicorn**, Pydantic |
| Database | **SQLite** via SQLAlchemy (decimal-safe money columns) |
| Indian stocks | **yfinance** (NSE `.NS` / BSE `.BO`) |
| Crypto | **Binance** public REST + WebSocket (no API key needed) |

> ⚠️ TradeLens is an educational **simulator**. Every order uses virtual money; nothing is ever sent to Yahoo Finance or Binance, and no broker is involved. It is not financial advice.

---

## Quick start

Requires Python 3.11+.

```bash
py -3.11 -m venv .venv
# Windows:  .venv\Scripts\activate        macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # optional but recommended (see "Configuration")
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000** — register an account and follow the onboarding.
Interactive API docs (useful for the viva): **http://127.0.0.1:8000/docs**

The SQLite database (`data/tradelens.db`) is created automatically at first start. To (re)initialise it explicitly: `python -m scripts.init_db` (safe to repeat).

### First administrator
There is **no default admin account.** Either set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in `.env` before the first start, or run:

```bash
python -m scripts.create_admin admin@example.com      # prompts for the password
```

The admin must change the password at first login (enforced server-side). Use a real-looking email domain — addresses like `admin@localhost` are rejected by the login form, and the bootstrap refuses them with a log message.

### Test data for the admin dashboard
```bash
python -m scripts.seed_testing_data --admin-password 'YourAdminPass1!'    # 20 test users + 4 months of data for suchethdza@gmail.com
python -m scripts.seed_testing_data --reset --yes                          # delete what it created and seed again
```
Creates 20 users (`firstname.lastname@example.com`, password `Test@12345` unless `--user-password` is given): 15 with trading history, 3 who never traded, 2 deactivated. The admin gets 122 days of data in every feature (paper trading in all wallets, journal, alerts, watchlist, AI chats/insights, research reports, notifications, announcements, activity log). Prices are synthetic; AI text and reports are templated; no secrets are seeded. If the admin already exists its password is kept and it is promoted to admin.

### Run the tests
```bash
pip install -r requirements-dev.txt
python -m pytest tests -q          # 165 backend tests, no internet needed
```
Browser end-to-end test: see [Testing](#testing).

---

## Features

**Account & security** — registration/login/logout (HttpOnly cookie sessions, argon2 password hashes), password change & reset (email link; logged in dev when no SMTP), session list + "sign out other devices", role-based access enforced on the server, per-user data isolation, rate limiting on auth endpoints, CSRF origin check, security headers + CSP.
**Onboarding** — welcome, primary market, experience level, default timeframe and risk %, all skippable; saved to the profile and used as defaults.
**Dashboard / Markets** — Nifty 50, Sensex, Bank Nifty, S&P 500, Nasdaq, Dow (with sparklines); NSE gainers/losers; Binance majors and 24h gainers/losers; searchable instruments; watchlist & recently-viewed; portfolio summary; recent orders and journal activity. Every card has its own loading / error / empty state and says where the data came from and when.
**Market Analysis** — candlestick / line / area charts, 8 timeframes, OHLCV legend, volume, SMA 20/50, EMA 20/50, Bollinger Bands, **drawing tools** (trend line, horizontal line, vertical line, box; saved per symbol+timeframe), instrument comparison (% performance), rule-based **trend & pattern detection** (double top/bottom, head & shoulders — ported from the original project, always on 15-minute candles), stock fundamentals/returns/analyst data, live crypto candles over a server-relayed Binance WebSocket.
**Paper trading** — two separate wallets (₹ for stocks, USDT for crypto); market, limit and stop-loss orders; pending orders & cancellation; positions with average entry; realized/unrealized P&L; fees; idempotent submissions; CSV export; wallet reset.
**Watchlist & price alerts** — evaluated by a server-side scheduler, not by an open browser tab.
**Company Research** — search NSE/BSE companies, then: overview & price performance, income statement / balance sheet / cash flow (annual or quarterly, YoY, CSV export), ratio analysis with formulas and limitations ("N/M" for banks and loss-makers, never a guess), growth/profitability charts, price history (1M–5Y), peer comparison, business background & governance, official-source directory + news + corporate actions, an evidence-backed **risk checklist** ("not assessed" is shown explicitly), and a **research report** (deterministic, optionally AI-narrated, saveable per user). Hand-offs to Chart, Paper Trade, Journal plan and Price alert. Research is read-only: no orders, no predictions, no advice.
**Journal** — `PLANNED → ACTIVE → COMPLETED` lifecycle, rule checklist, risk/reward, plan-vs-actual comparison, edit/delete rules by status, notes, strategies.
**Analytics** — win/loss rate, net P&L, average win/loss, largest win/loss, profit factor, max drawdown, average R:R, equity curve, daily heat-map, by strategy / market condition, behavioural analysis (only shown with ≥ 10 trades) — for the journal and, separately, for the paper account.
**AI assistant (optional)** — a ChatGPT-style chat (mobile-first, dark/light): conversations you can search, rename and delete; **edit any earlier question** (the answer is regenerated and what came after it is dropped) and regenerate the last answer; Markdown answers with copy-able code blocks; image attachments and voice dictation (where the browser supports it); a model picker (the free Gemini models the server's key offers); reply-length and "use my trading data" settings; **chart analysis** from the + menu, delivered inside the chat; saved insights (journal trade reviews, chart analyses). Powered by **Google Gemini only** (free-tier models). Python computes every number; the model only explains them. The Gemini key itself stays administrator-managed (Admin → AI Settings).
**Admin** — platform stats, user create/disable/promote/demote/reset-password/delete (typed confirmation, last-admin protection), all-orders audit view, notice banners, audit log, **AI Settings** (Gemini API key, key test, free-model picker). **Google Login** (Client ID, client secret, redirect URI, on/off switch, and a "Test connection" check that asks Google whether the credentials are accepted).
**UI** — premium dark-navy/violet design system in `static/css/theme.css` (see `docs/REDESIGN.md`); visual test harness in `tests/visual/`.
**UI utilities** — dark (default) / light theme, command palette (`Ctrl+K`), toasts, responsive layout (desktop → mobile), keyboard focus styles, skip link.

---

## Architecture

```
Browser ─ HTML/CSS/vanilla JS (ES modules, hash router)
   │  fetch /api/*   +   WebSocket /api/market/crypto/stream
FastAPI (app/main.py) ── routers/ ── services/ ── SQLite (SQLAlchemy)
                                        │
                                        ├─ market_data/yahoo_finance.py → yfinance   (Indian stocks)
                                        └─ market_data/binance.py       → Binance    (crypto, public endpoints)
Background task (lifespan): every SCHEDULER_INTERVAL_SECONDS → pending orders + price alerts
```

```
app/
  main.py  config.py  database.py  security.py  dependencies.py
  models/        tables.py (single SQLite schema), enums.py
  schemas/       Pydantic request models (auth, journal, market analysis)
  routers/       auth users admin market research portfolio trading orders watchlist alerts journal analytics ai dashboard
  services/
    market_data/ base.py (types, symbol rules, cache) yahoo_finance.py binance.py registry.py yahoo_overview.py
    market_analysis/  trend + pattern detection (ported)
    research/     company research: market_data (yfinance + cache) financial_analysis risk_analysis company filings report store fixture_provider
    ledger.py          pure-Decimal accounting      trading_engine.py   orders, fills, scheduler job
    pricing.py         server-side execution prices journal_service.py  analytics_service.py
    watchlist_service.py (watchlist, recents, alerts)   ai/ + ai_service.py   auth_service.py
static/   index.html  css/app.css  css/research.css (scoped .rs)  js/*.js  js/research/*.js  vendor/ (Lightweight Charts, Chart.js)
scripts/  init_db.py  create_admin.py
tests/    pytest suite  +  e2e/ (browser journey)
docs/     AUDIT.md (feature mapping of the two source projects)   RESEARCH_MERGE.md (how Company Research was merged)
```

### Database
One SQLite file, WAL mode, foreign keys on. Money, prices and quantities are stored as **TEXT-encoded `Decimal`** (custom column type) — no floating point in balances or P&L; the API sends them as strings. Tables: `provider_cache`, `research_reports`, `users`, `user_profiles`, `sessions`, `password_reset_tokens`, `trading_accounts`, `positions`, `orders`, `fills`, `watchlist_items`, `recent_instruments`, `price_alerts`, `strategies`, `journal_trades`, `ai_insights`, `ai_conversations`, `ai_messages`, `ai_preferences`, `announcements`, `admin_audit_events`, `app_settings`.

This is a **fresh database**. A migration utility from the original PostgreSQL TradeLens database was *not* written (the two schemas differ substantially); old data is not imported.

---

## How paper trading works

* **Wallets.** Each user has an INR wallet (default ₹10,00,000, stocks) and a USDT wallet (default 10,000, crypto). They are never added together.
* **Prices come from the server.** The browser sends no price for market orders (a `price` field would be ignored). The server asks the market-data provider and rejects the order — touching nothing — if no price is available.
* **Order types.** *Market*: fills immediately at the latest price. *Limit*: pending until price ≤ limit (buy) / ≥ limit (sell), then fills at the observed price ("limit or better"). *Stop-loss*: pending until the trigger is crossed (sell stop must be below the current price, buy stop above), then fills at the observed price — which may be **worse than the trigger after a gap**.
* **Stop-loss & take-profit.** Attach them to an order that opens a position (applied when it fills) or set/change/remove them on an open position (Paper Trading → Open positions → **SL/TP**, or on the chart). For a long the stop-loss is below and the take-profit above the price; for a short it is the reverse. When the server price reaches either level the *whole* position is closed at the observed price (sold for a long, bought back for a short) and the other level disappears with it (one-cancels-other). The exit appears in Orders labelled "Stop-loss exit" / "Take-profit exit", pending sell orders for that instrument are cancelled, and the journal's exit reason is pre-filled. Levels are polling-based like pending orders (a gap can fill worse than the level) and, for Indian stocks, never trigger while the market is closed.
* **Chart trading (Market Analysis).** Hover the chart and click the **+** at the price axis (or right-click) for *Sell/Buy limit/stop at this price*, *Set stop-loss/take-profit*, or *Draw horizontal line* (Alt + H). Pending orders, your position (live P&L), stop-loss and take-profit are drawn as lines with a chip (quantity | result | ×). **Quick SL/TP:** a pending order that opens a position, or an open position, shows small **TP** / **SL** buttons on its chip; one click adds a level (stop-loss 1% against and take-profit 2% in favour of the position, measured from the order/current price) and joins it to the order with a vertical bracket. **Drag** the chip or its bracket handle to fine-tune a level; × cancels an order, removes a level or closes the position. Levels on a pending order become the position's levels when it fills. Orders still go through the same server validation as the order ticket.
* **Fees.** `fee = rate × order value` on both buys and sells (stocks 0.05 %, crypto 0.10 %, configurable). Average entry price excludes fees; fees are booked as realized cost, so `equity − starting balance = realized P&L + unrealized P&L`.
* **Long and short (netting, no leverage).** Each instrument has one net position. **No naked selling in US and Crypto:** a Sell (market, limit or stop) must be covered by a holding you already own, including your other pending sells; there is no intraday and no shorting in those markets. Short selling exists only as Indian intraday (MIS), where selling first opens a **short**. Buy adds to a long or covers a short, and an order larger than the opposite position is rejected unless it is Indian intraday. Shorts are *fully collateralised*: opening costs the order value (+ fee) in cash and that collateral comes back, plus or minus the P&L, when you buy back. Long P&L = (price − entry) × qty; short P&L = (entry − price) × qty. Equity = cash + collateral + unrealised P&L, so `equity − start = realised + unrealised` holds for shorts too. There is no margin call or borrow cost, and a short can lose more than its collateral if the price more than doubles. Indian intraday shorts are simulated the same way (real cash-market rules differ).
* **Pending orders** are checked by the scheduler every 15 s (configurable) even when no browser is open. A price that touches a level and reverses *between* two checks is missed — it is a polling simulation, not an exchange matching engine. If cash or holdings changed so a triggered order is no longer valid, it is marked `REJECTED` with the reason.
* **Indian stocks, market closed.** **New orders of every type (market, limit, stop) are refused** (HTTP 409) while the exchange is closed or its feed is stale. Existing pending orders, SL/TP and alerts never trigger on stale after-hours prices. NSE hours (Mon–Fri 09:15–15:30 IST) are modelled; **exchange holidays are not** — staleness of the latest bar covers that case.
* **Safety.** The write lock is taken before any balance is read, every order carries a unique `client_request_id` (double-click ⇒ one order), and cash, position, order and ledger rows change in one transaction.
* **Journal ≠ orders.** A journal plan never deducts cash or creates an order. The only link is the explicit **"Add to journal"** button on a filled SELL order.

## Market data

* **Indian stocks — yfinance.** Symbols are normalised: `RELIANCE` → `RELIANCE.NS`, `NSE:TCS` → `TCS.NS`, `500325` / `BSE:500325` → `500325.BO`; indices keep their `^` form. yfinance reads Yahoo's unofficial endpoints, so data can be **delayed (~15 min)**, rate-limited or unavailable. Every quote carries its observation time and an "is delayed" flag; responses are cached (15 s quotes / 2 min history); failures become readable messages. 4-hour candles are aggregated from 1-hour data (Yahoo has no 4h interval). Stock "gainers/losers" are computed from 30 large NSE stocks, not the whole market. US indices are shown for reference only (not tradable).
* **Crypto — Binance.** Public market-data hosts only (`data-api.binance.vision`, `data-stream.binance.vision`); no API key is ever required or used. All USDT spot pairs in `TRADING` status are searchable (a clearly labelled short fallback list is used if the exchange list cannot be fetched). The browser connects to *this server's* WebSocket relay, which reconnects to Binance automatically.
* When Yahoo returns nothing, "wrong ticker" and "Yahoo unreachable" cannot be told apart (yfinance hides network errors), so the message names both.

## Configuration (`.env`)
See `.env.example` for every variable. Important ones: `SECRET_KEY`, `ADMIN_EMAIL`/`ADMIN_PASSWORD`, `COOKIE_SECURE` (true behind HTTPS), fees, starting balances, per-order quantity caps (`*_MAX_ORDER_QTY`), scheduler interval.

**AI (Google Gemini only):** an administrator adds the API key in **Admin → AI Settings** (get a free key at <https://aistudio.google.com/apikey>). The page has a **Test API key** button that asks Gemini which models the key can use, keeps only the **free-tier** ones, sends each a tiny real request, and lists only those that answered — you pick one and save. The key is stored **encrypted** (derived from `SECRET_KEY`, so keep `SECRET_KEY` set in `.env`; if it changes you simply re-enter the key), is never sent back to the browser (only a masked hint such as `AIza…wxyz`) and is never written to the activity log. `GEMINI_API_KEY` / `GEMINI_MODEL` in `.env` are optional fallbacks used only when nothing has been saved in the admin page. Without a key the AI page explains that it is unavailable and everything else works.

## Testing

| Layer | What | How |
|---|---|---|
| Backend (165 tests) | company-research logic (80 ported from the standalone module) + login / per-user report privacy / rate limit / AI transport (13 new), accounting maths, auth & sessions, access control, **user isolation**, order flow, idempotency, limit/stop/scheduler, closed-market rules, provider outages, journal lifecycle & maths, analytics edge cases, alerts, admin rules, AI guard-rails, provider parsing | `python -m pytest tests -q` — deterministic fakes, no internet |
| Browser E2E — research (31 steps) | all 20 behaviours of the standalone module's Playwright suite (statements, CSV, ranges, N/M, risks, filings, peers, reports, **fault injection**, stale-response races) + what the merge changed: login, private reports, shared watchlist/recents, hand-offs, refresh-safe URLs, light theme, mobile | `node journey.mjs` / `node research.mjs` |
| Browser E2E — core (30 steps) | register → onboarding → dashboard → search → charts (indicators, drawings, compare) → watchlist → orders (incl. scheduler fill) → portfolio → journal → analytics → alerts → palette → theme → AI → profile → admin → mobile layout → refresh/back → logout/route protection | see below |

```bash
python -m tests.e2e.serve_fake            # real app + FAKE market data on :8765
cd tests/e2e && npm install && node journey.mjs && node research.mjs   # run each against a freshly started serve_fake
```

AI chat: `node tests/js/ai-markdown.test.mjs` (Markdown renderer, incl. injection attempts), `python -m pytest tests/test_ai_chat.py` (conversations, edit/regenerate, preferences, models, chart-in-chat) and a Playwright browser run against a fake API: `cd tests/e2e/ai-chat && npm install && npx playwright install chromium && node run.mjs` (phone + desktop, dark + light, Android Back behaviour, error/retry paths).

**What the tests do *not* prove:** live connectivity to Yahoo Finance or Binance. The build environment had no internet route to either, so provider code is tested against mocked HTTP responses and a fake yfinance module (parsing, symbol rules, delayed-data flagging, error mapping), and the real providers were only observed *failing gracefully* offline. Before submitting, run the app on a connected machine and open a stock and a crypto chart to confirm the live feeds.

## Company research notes
* Source: Yahoo Finance via yfinance — unofficial, can be delayed, incomplete or rate-limited. Missing fields are shown as unavailable, **never as zero or an estimate**; statements are labelled with their reporting currency/basis caveat. Fixture ("SYNTHETIC") data is only for tests and is refused when `ENVIRONMENT=production`.
* The "Filings & news" tab is a **directory of official sources** (NSE, BSE, SEBI, company site) plus provider news; TradeLens does not fetch or parse filings.
* Risk flags are evidence from reported numbers, **not proof of risk and not advice**; items the provider cannot supply (e.g. promoter pledging) show "not assessed".
* AI narration (optional) may only restate numbers present in the verified data and may not use promissory/advisory wording; otherwise it is discarded and the deterministic report is shown.
* Search covers a built-in catalogue plus Yahoo search; typing a full symbol (`TCS.NS`, `500325.BO`) always works.
* Research requests are rate-limited per user and cached (info 15 min, history 1 h, statements 24 h).

## Known limitations
* Market data is only as good as free Yahoo/Binance endpoints (delays, rate limits, outages). Exchange holidays are not modelled.
* Pending orders/alerts are polled, not event-driven; very fast price spikes between polls can be missed.
* In-memory rate limiting and a single-process scheduler: run one Uvicorn worker (SQLite and the scheduler assume it).
* Journal analytics "All markets" sums plain numbers across INR and USDT — filter by market for exact currency figures.
* No holdings-history chart (equity curves are realized-P&L based); no PostgreSQL data migration; password-reset email needs SMTP (otherwise the link is logged in development).
* Chart drawings are stored in the browser (per device), not the account.
* Binance may be unreachable from some networks/regions.

## Troubleshooting
* **"Could not reach Binance / Yahoo"** — check your internet; some networks block Binance; Yahoo rate-limits (wait a minute).
* **Company research shows "provider unavailable"** — log in as admin and open `/api/research/diagnostics` (or `/docs`). It checks numpy/pandas/yfinance imports, profile, price history and search, and explains the likely cause. Usual fixes: `pip install -U yfinance`, recreate the virtualenv if NumPy/pandas are broken, check VPN/proxy, or wait if Yahoo is rate-limiting.
* **Logged out on every restart** — set a fixed `SECRET_KEY` in `.env`.
* **Admin cannot log in** — the email must be a valid address (`admin@example.com`, not `admin@localhost`); check the server log at first start.
* **Port in use** — `uvicorn app.main:app --port 8001`.
* **Reset everything** — stop the server and delete `data/tradelens.db*`.

## Credits & licences
TradingView Lightweight Charts (Apache-2.0; the TradingView attribution mark on charts is required by its licence) · Chart.js (MIT). Product names Yahoo Finance and Binance belong to their owners; TradeLens is not affiliated with or endorsed by either, nor by TradingView.

---

## Market environments (Indian Market / Crypto Market)

After login the common **Dashboard** opens. The sidebar has two expandable sections, **Indian Market** and **Crypto Market**; opening one switches the whole app to that environment.

* The market is part of the URL: `#/india/...` (NSE/BSE, INR) and `#/crypto/...` (Binance, USDT), so refresh, back/forward and bookmarks keep the same market. Common pages (`#/dashboard`, `#/settings`, `#/notifications`, `#/announcements`, `#/profile`) have no market.
* Shared modules (Paper Trading, Portfolio, Orders, Watchlist, Journal, History, Analytics, AI Insights, Alerts) exist **once**; `marketRoutes()` in `static/js/market-context.js` registers each under both prefixes and the view receives `market`. Company Research and Saved Reports exist only under `#/india/`.
* Old URLs (`#/portfolio`, `#/analysis/BTCUSDT` …) still work: they redirect by symbol, else to the last market used.
* A symbol from the other market is redirected to its own market (e.g. `#/india/analysis/BTCUSDT` → `#/crypto/analysis/BTCUSDT`).
* Backend: only optional `market` query parameters were added (watchlist, alerts, orders CSV, AI chat/review/chart/insights) plus `limit` on `/api/announcements`. No schema, request or response formats changed.

Tests for this: `node tests/js/market-context.test.mjs`, `node tests/js/routes-smoke.test.mjs`, `node tests/js/terminal.test.mjs`, `python -m pytest tests/test_market_filters.py`.



### Paper Trading terminal

Paper Trading is one page (`static/js/trade-terminal.js`): instrument header, chart (timeframes, candles/line/area, indicators, drawings, compare, order lines) and an order panel (one-click order, buy/sell, quantity or lots (1 lot = 25 shares for stocks, 1 token for crypto), required cash with percentage slider, "when price is" limit/stop, always-on GTC, TP/SL by price or amount). It never navigates to Market Analysis.


### US Market, Google login, mail and AI (latest changes)

* **US Market** is a third environment (`#/us/...`): NYSE/Nasdaq stocks and ETFs via yfinance, a USD wallet (`US_STARTING_BALANCE`), whole shares only, S&P 500 / Nasdaq / Dow, and top movers from a fixed list of 30 large caps. Internally every US symbol carries a `.US` suffix (`AAPL.US`) so it can never be confused with an NSE ticker. Exchange holidays are not tracked.
* **Journal export**: `GET /api/journal/export?format=xlsx|csv&market=...` (needs `pip install openpyxl` for Excel). User text that looks like a spreadsheet formula is neutralised.
* **Login with Google**: set `GOOGLE_CLIENT_ID` (see `.env.example`). The server verifies the ID token, requires a verified email and creates the account on first use.
* **Password-reset email**: `python -m scripts.test_email you@example.com` sends a real test message and prints the exact failure reason.
* **AI**: when a provider rejects the configured model, TradeLens asks the provider which models your key can use, switches to a suitable one and retries; with several keys configured it falls back to the next provider.

### Admin Console

Administrators are redirected to `#/admin/dashboard` after login (the trading app stays one click away). Pages: Dashboard, All Users, Announcements, Notifications, AI Settings, Activity Logs, Admin Settings. There is **no** public admin sign-up: create the first administrator with `ADMIN_EMAIL` / `ADMIN_PASSWORD` in `.env` or `python -m scripts.create_admin`. Every `/api/admin/*` endpoint checks the administrator role on the server; the last administrator cannot be deactivated or deleted, and nobody can change their own role.

* Announcements: priority Normal / High / Urgent (stored in the existing `level` column), draft or published, editable, deletable. Published ones show on every user's Announcements page and as a banner.
* Notifications: sent to all active users or selected users, with read/unread counts (new table `user_notifications`, created automatically).
* Activity log: admin sign-ins, announcement changes, user activation/deactivation, notifications, password changes.
* Tests: `python -m pytest tests/test_admin_console.py`, `node tests/js/admin-console.test.mjs`.

### Chart pattern icons and overlay

The Trend & pattern panel shows an icon for the detected pattern (double top / bottom, head and shoulders, inverse head and shoulders), whether it is bearish or bullish in shape, confirmed or still forming, and the match quality. On the chart (1m, 5m, 15m and 1h timeframes) the same pattern is drawn with labelled key points, a line joining them, a dashed neckline and a status badge. Use "Show pattern on chart" in the panel to hide it. Code: `static/js/pattern-icons.js`, `PriceChart.setPattern()` in `static/js/charts.js`; test: `node tests/js/pattern-icons.test.mjs`.

### Test data: three months of journal and paper-trading history

`scripts/seed_demo_data.py` fills **one user** with 90 days of realistic *test* data so the Trading Journal and the
Analytics pages have something to show. Prices are synthetic random walks, not real market history.

```bash
python -m scripts.seed_demo_data --email you@example.com          # creates the user if missing (asks for a password)
python -m scripts.seed_demo_data --email you@example.com --reset  # replace that user's existing journal + paper data
python -m scripts.seed_demo_data --days 60 --seed 7 --email ...   # other length / other (reproducible) data set
```

* **Paper trading / Analytics (account view)** – about 30-40 closed trades per wallet (INR, USD, USDT) as real orders
  and fills, written through the app's own ledger maths (fees, stop-loss/take-profit exits, partial exits, a few shorts,
  some positions left open). Wallet cash, fees and realised P&L reconcile exactly.
* **Trading Journal / Analytics (journal view)** – ~75 completed trades plus 3 active and 4 planned, following the
  journal's standards: BUY stop < entry < target (reverse for SELL), risk / reward / R:R and net P&L from the journal's
  own formulas, strategy (7 built-in + one custom), market condition, indicator confirmations, motivation, rationale,
  the four-point checklist, exit reason, plan adherence and a reflection. Disciplined trades win more often than
  FOMO / revenge trades, so the behavioural analytics show a pattern. A few rows are imported from paper orders
  through the same code as the "Add to journal" button.
* Safe by default: a user who already has journal or paper data is refused unless `--reset` is passed, and `--reset`
  asks you to confirm (`--yes` skips the prompt). The same seed always gives the same data. Covered by
  `tests/test_seed_demo_data.py`.

## Intraday (MIS) — Indian market only

Paper Trading → Indian Market now has an **Invest | Intraday** switch above the order panel (modelled on Zerodha CNC / MIS).

| Rule | Value (change in `app/config.py` / `.env`) |
|---|---|
| Margin | `INTRADAY_LEVERAGE = 5` → margin = order value ÷ 5 (₹100 share × 5 qty = ₹500 exposure, ₹100 blocked) |
| P&L | on the **full** exposure, not just the margin |
| Brokerage | `0.03%` of value, max `₹20` per order (Invest stays 0.05%) |
| Cut-off | `INTRADAY_CUTOFF_HHMM = 15:20` IST — no new intraday orders after it; closing is still allowed |
| Auto square-off | at 15:20 IST (Mon–Fri) the scheduler closes every MIS position at market and cancels pending MIS orders (order trigger `AUTO_SQOFF`); a position left from an earlier day is closed at the next pass |
| Margin call | loss ≥ `INTRADAY_MARGIN_CALL_PCT = 90`% of margin → immediate exit (trigger `MARGIN_CALL`) |
| Shorting | selling first is allowed intraday (margin applies) |
| Invest sells | under Invest you can only sell shares you already own — the SELL button is disabled when you hold none, and the server rejects any naked sell (market, limit or stop, at any price) |
| SL / TP, limit, stop | work as before and carry the MIS product |
| Separation | a symbol is held either under Invest or intraday, never both — close one first |

Backend: `ledger.apply_trade(leverage=, fee_cap=)`, `trading_engine.square_off_intraday`, `product` on orders/positions
(nullable columns, auto-added to existing databases). Tests: `tests/test_intraday.py`.
