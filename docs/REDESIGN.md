# TradeLens UI redesign — "Midnight Violet"

Frontend-only change. Stack unchanged (HTML/CSS/vanilla ES modules, Lightweight Charts, Chart.js, FastAPI backend). **No backend, schema or API file was modified.**

## How it works
* `static/css/theme.css` (new, loaded last) is the design-system layer: tokens, shell (sidebar/top bar), cards, stat tiles, buttons, inputs, tabs, tables, badges, dialogs, Admin Console, light-theme layer, responsive rules. It re-skins existing components through the existing token names, so every module (Dashboard … Admin, Research, AI) inherits it.
* `static/js/icons.js` (new): shared SVG icon set (moved out of `nav.js`, which re-exports `ICONS`).
* `static/index.html`: new shell markup (brand mark, search pill, market pill, exchange status, bell with badge, theme toggle, sidebar user card + Logout). All element IDs the JS relies on are preserved.
* `static/js/nav.js`: Indian market under **Markets**, US/Crypto under **Other markets** (same accordion behaviour, routes and market isolation).
* `static/js/app.js`: avatar/role in the sidebar, mobile scrim, bell badge sync.
* `static/js/components.js`: `pageHead()` gets an icon tile; `stat()` gets an icon + tone (decorative, same data).
* `static/js/charts.js`: `sparkline()` draws an area gradient (same inputs).
* `static/js/market.js`: movers tables show Symbol and Company columns.
* `static/js/admin-console.js`: brand mark + icon buttons (Admin Console otherwise unchanged; styled by `theme.css`).

## Visual validation (no backend needed)
`tests/visual/` serves the real `static/` files and answers `/api/*` with **demo/illustrative fixtures** (never shipped to users):

    NODE_PATH=<dir containing playwright> node tests/visual/shoot.mjs out 1440 900   # THEME=light for the light theme
    DEBUG_OVERFLOW=1 ...  # lists elements that cause horizontal overflow

## Known gaps
* Company Research and AI ChatBot keep their existing structure (as requested); they only inherit palette/typography.
* Dashboard/Analytics keep the data the existing code provides; reference-only widgets with no backing data (market-sentiment gauge, "Market Performance" candle chart, key-statistics tile) were intentionally not invented.

## Light theme (v2)
Purpose-built rather than an inversion of the dark theme: dark-violet sidebar kept in both themes (brand anchor), cool grey-lavender canvas with white cards and visible borders/shadows, high-contrast ink text, solid-colour KPI icon tiles with a coloured base line, white bordered inputs, stronger badge colours. All rules live in section 13 of `static/css/theme.css`.

## Light theme (v3, spec palette)

- Tokens live in `static/css/theme.css` section 13 under `:root[data-theme="light"]`: page `#F2F1FA`, cards `#FFFFFF`, borders `#E2DDF3`, text `#171536` / `#74738F`, violet primary `#6A2BF0`, green/red for positive/negative. The sidebar and admin side nav stay deep navy/purple in both themes.
- Dark theme is untouched: every light rule is scoped to `[data-theme="light"]`. A pixel diff of all 26 pages against the pre-change dark baseline showed no regressions.
- Persistence: `static/js/theme-boot.js` applies the saved `tl-theme` before first paint. `auth.js` syncs it with the user profile and localStorage.
- Charts: `themed()` in `charts.js` swaps fixed overlay/drawing colours for darker light-mode shades. Charts re-theme on the `tl:theme` event.
- AI Chat (`.cb`) uses its own light variable block with a white workspace and lavender conversation panel.
- Tests: `tests/visual/shoot.mjs` (`THEME=light|dark`, `SCAN=1` contrast scan) and `tests/visual/theme-persistence.mjs` (10 checks). Fixtures in `tests/visual/fixtures.mjs` are demo data only.

## Follow-up fixes (exports, history filter, analytics, light text)

- Exports: `/api/journal/export` takes `view=journal|history`. Files are named `tradelens-trading-journal-<market>-<date>` and `tradelens-trade-history-<market>-<date>`. The journal file is the plan layout; the history file is the results layout, and it respects the screen's status/result/symbol filters. Internal ids and raw fee columns are gone, dates are plain, codes are words, money columns carry the currency in the header, and Excel has banding, frozen header, and red/green P&L.
- Trade History symbol filter placeholder comes from the active market (`MARKETS[m].example`). R:R shows two decimals.
- Analytics KPI tiles are one compact 5-column grid (two rows).
- Light theme secondary/muted text darkened and weights raised (end of `theme.css`).

## Homepage isolation, number formats, orders export

- `#/welcome` (public homepage) is always painted dark: `paintTheme()` in `auth.js` and `theme-boot.js` ignore the saved theme on that route. The saved light/dark choice is not changed and applies again inside the app and on the login pages.
- Display formats: `qty()` in `ui.js` (sizes up to 4 decimals, tiny crypto up to 6), journal activity P&L shown as currency with 2 decimals, win rates to 1 decimal, alert error messages show 2-decimal prices.
- Orders export: `GET /api/orders/export.xlsx` (new) and `/export.csv` share `app/services/orders_export.py`; newest first, 2-decimal money, currency in headers, banded Excel sheet with a Summary tab.

## Icon colour system

Icons are colour-coded with non-purple hues (`.hue-*` in `theme.css`): page-header tiles, sidebar glyphs, stat tiles and admin tiles each take a hue from their meaning (sky, teal, amber, coral, lime, rose…). Tiles are flat soft tints with no glow. Crypto market is coral. Purple stays only for the brand mark, the active-item highlight and primary buttons.

Sidebar icons (update): inside each market section every feature icon uses that market's single colour (Indian amber, US blue, Crypto coral) on a filled tile; Dashboard/Account items are neutral. Page-header and stat tiles keep their meaning-based hues.

## Company logos

`static/js/logos.js` shows a logo tile before company/instrument names (research header, analysis and trade headers, movers, watchlist, holdings). The image is a favicon from Google's public favicon service (`t2.gstatic.com`, allowed in the CSP in `app/main.py`) for the company's domain: the profile `website` in Company Research, otherwise a built-in map of well-known NSE/US listings. Unknown domains, failed loads and crypto pairs show a lettered tile, so nothing breaks offline. To disable logos, remove the host from the CSP (images then fall back to tiles) or make `logo()` return an empty string.
