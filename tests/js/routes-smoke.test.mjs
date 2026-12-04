// Smoke test: load the REAL route registrars with stubbed browser globals and check every URL resolves to the right market + view.
import assert from 'node:assert/strict';
const noop = () => {};
globalThis.localStorage = { getItem: () => null, setItem: noop };
globalThis.document = { documentElement: { dataset: {} }, getElementById: () => null, addEventListener: noop, body: { dataset: {} } };
globalThis.window = { addEventListener: noop, dispatchEvent: noop, matchMedia: () => ({ matches: false }) };
globalThis.location = { hash: '' }; globalThis.history = { replaceState: (a, b, h) => { location.hash = h; } };
const R = await import('../../static/js/router.js');
const mc = await import('../../static/js/market-context.js');
const regs = [];
const names = ['account', 'market', 'trading', 'portfolio', 'watchlist', 'alerts', 'journal', 'ai', 'admin-console', 'notifications'];
const fns = { account: 'registerAccountRoutes', market: 'registerMarketRoutes', trading: 'registerTradingRoutes', portfolio: 'registerPortfolioRoutes', watchlist: 'registerWatchlistRoutes', alerts: 'registerAlertRoutes', journal: 'registerJournalRoutes', ai: 'registerAIRoutes', 'admin-console': 'registerAdminConsoleRoutes', notifications: 'registerNotificationRoutes' };
for (const n of names) { const m = await import(`../../static/js/${n === 'account' ? 'account' : n}.js`); m[fns[n]](R.route); }
(await import('../../static/js/research/index.js')).registerResearchRoutes(R.route);
(await import('../../static/js/home.js')).registerHomeRoutes(R.route);
mc.legacyRoutes(R.route);
// Probe the router's table through resolve() by faking location.hash
let seen; 
const probe = async (hash) => { location.hash = hash; seen = null; R.hooks.afterRender = (r) => { seen = r; }; globalThis.document.getElementById = () => ({ cloneNode: () => ({ focus: noop, replaceWith: noop, isConnected: true }), replaceWith: noop }); try { await R.resolve(); } catch {} return seen; };
const expect = async (hash, market) => { const r = await probe(hash); assert.ok(r, 'no route for ' + hash); assert.equal(r.market, market, hash); console.log('ok -', hash, '->', market || 'COMMON'); };
for (const p of ['dashboard', 'users', 'announcements', 'notifications', 'ai', 'logs', 'settings']) { const r = await probe(`#/admin/${p}`); assert.ok(r && r.admin === true, 'admin route flag for ' + p); console.log('ok - #/admin/' + p + ' is admin-only'); }
await expect('#/dashboard', undefined); await expect('#/notifications', undefined); await expect('#/announcements', undefined); await expect('#/settings', undefined);
const SYM = { india: 'TCS.NS', us: 'AAPL.US', crypto: 'BTCUSDT' };
for (const m of ['india', 'us', 'crypto']) for (const p of ['overview', 'analysis', `analysis/${SYM[m]}`, 'trade', `trade/${SYM[m]}`, 'portfolio', 'orders', 'watchlist', 'alerts', 'journal', 'journal/3', 'history', 'ai']) await expect(`#/${m}/${p}`, mc.marketOfSlug(m));
await expect('#/india/research', 'STOCK'); await expect('#/india/research/TCS.NS/risks', 'STOCK'); await expect('#/india/reports', 'STOCK');
{ const w = await probe('#/welcome'); assert.ok(w && w.public === true, '#/welcome must be a public route'); assert.match(w.fullTitle, /TradeLens/); console.log('ok - #/welcome is public'); }
console.log('route table OK');
process.exit(0);
