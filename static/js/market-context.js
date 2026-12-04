// Market context: which "environment" the user is browsing — COMMON, STOCK (Indian market) or CRYPTO.
//
// The context lives in the URL (#/india/... or #/crypto/...), so a browser refresh, the back button and
// shared links all keep the same market. Shared modules (Portfolio, Orders, Journal …) are registered ONCE
// per market through marketRoutes(); they receive `market` and pass it to the existing, already-filterable
// API endpoints. This file has no DOM or network code so it can be unit-tested in plain Node.

export const COMMON = 'COMMON';

export const MARKETS = {
  STOCK: { key: 'STOCK', slug: 'india', label: 'Indian Market', short: 'Indian', tag: 'NSE · BSE', currency: 'INR', wallet: 'Indian stocks wallet', noun: 'Indian stocks', stocks: true, example: 'e.g. TCS.NS, ^NSEI', exchange: 'NSE' },
  US: { key: 'US', slug: 'us', label: 'US Market', short: 'US', tag: 'NYSE · Nasdaq', currency: 'USD', wallet: 'US stocks wallet', noun: 'US stocks', stocks: true, example: 'e.g. MSFT, NVDA', exchange: 'NYSE/Nasdaq' },
  CRYPTO: { key: 'CRYPTO', slug: 'crypto', label: 'Crypto Market', short: 'Crypto', tag: 'Binance · USDT', currency: 'USDT', wallet: 'Crypto wallet', noun: 'crypto pairs', stocks: false, example: 'e.g. ETHUSDT', exchange: 'Binance' },
};
export const MARKET_KEYS = Object.keys(MARKETS);
export const OTHER_LABEL = (m) => MARKET_KEYS.filter((k) => k !== m).map((k) => MARKETS[k].short).join(' or ');

/** Sidebar / palette structure per market: [sub-path, label, icon]. Order follows the product spec. */
export const MARKET_NAV = {
  STOCK: [
    ['/overview', 'Indian Market Overview', 'overview'], ['/analysis', 'Stock Analysis', 'analysis'], ['/research', 'Company Research', 'research'],
    ['/trade', 'Paper Trading', 'trade'], ['/portfolio', 'Portfolio', 'portfolio'], ['/orders', 'Orders', 'orders'], ['/watchlist', 'Watchlist', 'watchlist'],
    ['/alerts', 'Price Alerts', 'alerts'], ['/journal', 'Trading Journal', 'journal'], ['/history', 'Trade History', 'history'],
    ['/ai', 'AI ChatBot', 'ai'],
  ],
  US: [
    ['/overview', 'US Market Overview', 'overview'], ['/analysis', 'US Stock Analysis', 'analysis'], ['/trade', 'Paper Trading', 'trade'],
    ['/portfolio', 'Portfolio', 'portfolio'], ['/orders', 'Orders', 'orders'], ['/watchlist', 'Watchlist', 'watchlist'], ['/alerts', 'Price Alerts', 'alerts'],
    ['/journal', 'Trading Journal', 'journal'], ['/history', 'Trade History', 'history'], ['/ai', 'AI ChatBot', 'ai'],
  ],
  CRYPTO: [
    ['/overview', 'Crypto Market Overview', 'overview'], ['/analysis', 'Crypto Analysis', 'analysis'], ['/trade', 'Paper Trading', 'trade'],
    ['/portfolio', 'Portfolio', 'portfolio'], ['/orders', 'Orders', 'orders'], ['/watchlist', 'Watchlist', 'watchlist'],
    ['/journal', 'Trading Journal', 'journal'], ['/history', 'Trade History', 'history'], ['/ai', 'AI ChatBot', 'ai'],
  ],
};

export const COMMON_NAV = [['/dashboard', 'Dashboard', 'dashboard']];
export const ACCOUNT_NAV = [['/profile', 'Profile', 'user'], ['/settings', 'Account Settings', 'settings'], ['/notifications', 'Notifications', 'inbox'], ['/announcements', 'Announcements', 'megaphone']];

// ------------------------------------------------------------------ current context
const LAST_KEY = 'tl-last-market';
let current = COMMON;
export const hooks = { primary: () => null };   // app.js plugs in the profile's primary market

const store = {
  get() { try { return globalThis.localStorage?.getItem(LAST_KEY); } catch { return null; } },
  set(v) { try { globalThis.localStorage?.setItem(LAST_KEY, v); } catch { /* private mode: context still works from the URL */ } },
};

export const getContext = () => current;
export function setContext(m) {
  current = isMarket(m) ? m : COMMON;
  if (current !== COMMON) store.set(current);
  return current;
}
/** Market to assume when a legacy, market-less URL is opened: last used → profile's primary market → STOCK. */
export function lastMarket() {
  const s = store.get(); if (isMarket(s)) return s;
  const p = hooks.primary(); return isMarket(p) ? p : 'STOCK';
}

// ------------------------------------------------------------------ symbols and paths
/** Binance pairs end in USDT, US instruments carry a .US suffix (AAPL.US, ^GSPC.US), everything else is an Indian instrument. */
export const marketOfSymbol = (symbol) => { const s = String(symbol || '').toUpperCase().replace('/', ''); return /USDT$/.test(s) ? 'CRYPTO' : /\.US$/.test(s) ? 'US' : 'STOCK'; };
export const marketOfSlug = (slug) => MARKET_KEYS.find((k) => MARKETS[k].slug === slug) || null;
export function isMarket(m) { return m === 'STOCK' || m === 'US' || m === 'CRYPTO'; }
/** Plain ticker for display: AAPL.US -> AAPL, BTCUSDT -> BTC/USDT. */
export const plainSymbol = (s) => { const u = String(s || ''); return /USDT$/.test(u.toUpperCase()) ? u.slice(0, -4) + '/USDT' : /\.US$/i.test(u) ? u.slice(0, -3) : u; };

/** mpath('CRYPTO', '/portfolio') -> '/crypto/portfolio' */
export function mpath(market, sub = '') {
  const m = MARKETS[market] || MARKETS.STOCK;
  return '/' + m.slug + (sub && !sub.startsWith('/') ? '/' + sub : sub);
}
/** symPath('analysis', 'BTCUSDT') -> '/crypto/analysis/BTCUSDT' — the market is derived from the symbol. */
export const symPath = (kind, symbol, query = '') => mpath(marketOfSymbol(symbol), `/${kind}/${encodeURIComponent(symbol)}`) + query;

export const qs = (o) => {
  const p = new URLSearchParams();
  Object.entries(o || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, v); });
  const s = p.toString(); return s ? '?' + s : '';
};

/** Fill a route pattern ('/analysis/:symbol?') from params -> 'analysis/BTCUSDT'. */
export function fillPattern(pattern, params = {}) {
  return pattern.split('/').filter(Boolean).map((seg) => {
    const m = /^:(\w+)\??$/.exec(seg);
    if (!m) return seg;
    const v = params[m[1]];
    return v == null || v === '' ? null : encodeURIComponent(v);
  }).filter((x) => x !== null).join('/');
}

// ------------------------------------------------------------------ route registration
/**
 * Register ONE view under both market prefixes. The view receives { market }.
 * With `symbolParam`, a symbol that belongs to the other market is redirected to its own market's page,
 * so crypto symbols can never be opened inside the Indian environment (or the reverse).
 */
export function marketRoutes(route, sub, def, { markets = MARKET_KEYS, symbolParam = null } = {}) {
  for (const m of markets) {
    const redirect = symbolParam ? ({ params, query }) => {
      const sym = params[symbolParam]; if (!sym) return null;
      const owner = marketOfSymbol(sym); if (owner === m) return null;
      return mpath(owner, '/' + fillPattern(sub, params)) + qs(query);
    } : undefined;
    route(mpath(m, sub), { ...def, market: m, redirect });
  }
}

/**
 * Pre-redesign URLs (#/portfolio, #/analysis/BTCUSDT …) keep working: they redirect into the right market.
 * infer(params, query) decides which one: by symbol when present, otherwise the last market the user was in.
 */
export function legacyRoutes(route) {
  const bySymbol = (key) => (p, q) => (p[key] || q[key] ? marketOfSymbol(p[key] || q[key]) : lastMarket());
  const byQueryMarket = (p, q) => (isMarket(q.market) ? q.market : lastMarket());
  const stockOnly = () => 'STOCK';
  const table = [
    ['/analysis/:symbol?', bySymbol('symbol')], ['/trade/:symbol?', bySymbol('symbol')], ['/portfolio', byQueryMarket], ['/orders', byQueryMarket],
    ['/watchlist', byQueryMarket], ['/alerts', bySymbol('symbol')], ['/journal', bySymbol('new')], ['/journal/:id', lastMarket], ['/history', byQueryMarket],
    ['/ai', byQueryMarket], ['/research/:symbol?/:tab?', stockOnly], ['/reports', stockOnly],
  ];
  for (const [pattern, infer] of table) {
    route(pattern, { title: 'Redirecting…', redirect: ({ params, query }) => {
      const m = infer(params, query); const q = { ...query }; if (q.market) delete q.market;
      return mpath(m, '/' + fillPattern(pattern, params)) + qs(q);
    } });
  }
  route('/markets', { title: 'Markets', redirect: ({ query }) => mpath(query.tab === 'crypto' ? 'CRYPTO' : query.tab === 'us' ? 'US' : query.tab === 'stocks' ? 'STOCK' : lastMarket(), '/overview') });
  for (const m of MARKET_KEYS) route('/' + MARKETS[m].slug, { title: MARKETS[m].label, redirect: () => mpath(m, '/overview') });
}
