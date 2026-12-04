# Company Research module — how it was merged

Source: `tradelens-company-research.zip` (standalone FastAPI + vanilla-JS app: no login, one global watchlist/report store,
its own SQLite file, `{"error":{...}}` responses, `TRADELENS_*` settings, an Anthropic-only AI client).
Goal: make it a first-class part of TradeLens without losing its (already well-tested) analysis logic.

## What was kept unchanged (logic)
Financial statements & ratio engine, N/M handling for banks/negative earnings, risk checklist, peer comparison, filings/news
directory, report builder **and its AI-output validation** (any number not present in the verified facts, or any
promissory / advisory wording, causes the AI text to be discarded in favour of the deterministic report), the NSE/BSE symbol
catalogue and normalisation, the synthetic fixture provider used by tests. 80 of its 85 backend tests were carried over.

## What changed because TradeLens is multi-user
| Standalone module | In TradeLens |
|---|---|
| No authentication | **Every** `/api/research/*` route needs a login (and honours the forced-password-change lock) |
| Global saved reports | `research_reports.user_id`; every query filters on it; another user's id returns **404**; 200 reports max **per user** |
| Own watchlist + recently-viewed tables and routes | **Removed** — the Research page uses TradeLens' existing `/api/watchlist` and "recently viewed", so there is one list, not two |
| Own sqlite3 file + cache | `provider_cache` table in the unified SQLAlchemy/SQLite schema (shared, public market data only) |
| `{"error": {"code","message"}}` | `{"detail": message, "code": code}` — same envelope as the rest of TradeLens; `code` kept for machines |
| `TRADELENS_*` env vars | `RESEARCH_*` settings in the single `.env` |
| Anthropic-only AI via its own HTTP client | TradeLens' AI layer (Google Gemini only; key and free model chosen by the admin in Admin → AI Settings); same key as AI Insights |
| `/api/companies/*` | `/api/research/*` |
| Own page shell, CSS and charts | Pages inside the TradeLens router; CSS scoped under `.rs` (no clashes); charts follow the light/dark theme |
| No abuse protection | Per-user rate limit (`RESEARCH_RATE_LIMIT_PER_MINUTE`) — the Yahoo endpoint is shared and unofficial |
| `fixture` provider selectable anywhere | Refused when `ENVIRONMENT=production` (it serves synthetic data) |

## What was dropped (and why)
* Its watchlist page/API and "recent" API — duplicates of TradeLens features (see above).
* 4 watchlist/recents tests and 1 "no auth endpoints exist" test (now intentionally false).
* Its standalone `index.html`, `app.js`, Playwright config (replaced by `tests/e2e/research.mjs`).

## New integration points
* Overview page buttons → **Chart**, **Trade (paper)**, **Journal plan**, **Price alert** for the same symbol.
* Market Analysis page and Watchlist rows → **Research** (stocks only).
* Opening a company feeds the shared recently-viewed list; "Add to watchlist" uses the TradeLens watchlist.
* Research is read-only: it never places orders, creates journal entries or changes virtual cash (tested).

## Bugs found *while* merging (all fixed, all covered by tests)
1. A missed settings reference made the **production** market-data provider crash on first use; every other test injected
   a provider, so only a dedicated "build the default provider" test caught it.
2. The sidebar's active-page highlight had never worked (an attribute string was escaped by the HTML template helper).
3. Event handlers from previously visited pages stayed attached to the shared view container (fixed earlier in the
   router, re-verified here by leaving the Research page and using Portfolio tabs).
