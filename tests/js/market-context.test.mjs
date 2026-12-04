// Plain-Node tests for the market-context logic (no DOM, no server): node tests/js/market-context.test.mjs
import assert from 'node:assert/strict';
import * as mc from '../../static/js/market-context.js';

const store = {}; globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
let n = 0; const t = (name, fn) => { fn(); n++; console.log('ok -', name); };

t('market of symbol', () => {
  assert.equal(mc.marketOfSymbol('BTCUSDT'), 'CRYPTO'); assert.equal(mc.marketOfSymbol('btc/usdt'), 'CRYPTO');
  assert.equal(mc.marketOfSymbol('RELIANCE.NS'), 'STOCK'); assert.equal(mc.marketOfSymbol('^NSEI'), 'STOCK'); assert.equal(mc.marketOfSymbol(''), 'STOCK');
});
t('mpath / symPath', () => {
  assert.equal(mc.mpath('STOCK', '/portfolio'), '/india/portfolio'); assert.equal(mc.mpath('CRYPTO'), '/crypto');
  assert.equal(mc.symPath('analysis', 'BTCUSDT'), '/crypto/analysis/BTCUSDT'); assert.equal(mc.symPath('trade', '^NSEI'), '/india/trade/%5ENSEI');
});
t('fillPattern', () => {
  assert.equal(mc.fillPattern('/analysis/:symbol?', { symbol: 'BTCUSDT' }), 'analysis/BTCUSDT');
  assert.equal(mc.fillPattern('/research/:symbol?/:tab?', { symbol: 'TCS.NS' }), 'research/TCS.NS'); assert.equal(mc.fillPattern('/journal/:id', { id: '7' }), 'journal/7');
});
t('context persists last market', () => {
  assert.equal(mc.setContext('CRYPTO'), 'CRYPTO'); assert.equal(mc.lastMarket(), 'CRYPTO');
  assert.equal(mc.setContext(null), 'COMMON'); assert.equal(mc.getContext(), 'COMMON'); assert.equal(mc.lastMarket(), 'CRYPTO');   // dashboard does not reset it
});

// route registration against a fake router
const routes = []; const route = (p, d) => routes.push({ p, ...d });
mc.marketRoutes(route, '/analysis/:symbol?', { view() {} }, { symbolParam: 'symbol' });
mc.marketRoutes(route, '/research/:symbol?/:tab?', { view() {} }, { markets: ['STOCK'] });
mc.legacyRoutes(route);
const find = (p) => routes.find((r) => r.p === p);
t('same view registered once per market, with market set', () => {
  assert.equal(find('/india/analysis/:symbol?').market, 'STOCK'); assert.equal(find('/crypto/analysis/:symbol?').market, 'CRYPTO');
  assert.equal(find('/crypto/research/:symbol?/:tab?'), undefined);   // research is Indian-only
});
t('cross-market symbol is redirected to its own market', () => {
  assert.equal(find('/crypto/analysis/:symbol?').redirect({ params: { symbol: 'RELIANCE.NS' }, query: {} }), '/india/analysis/RELIANCE.NS');
  assert.equal(find('/india/analysis/:symbol?').redirect({ params: { symbol: 'BTCUSDT' }, query: { x: '1' } }), '/crypto/analysis/BTCUSDT?x=1');
  assert.equal(find('/india/analysis/:symbol?').redirect({ params: { symbol: 'TCS.NS' }, query: {} }), null);
  assert.equal(find('/india/analysis/:symbol?').redirect({ params: {}, query: {} }), null);
});
t('legacy URLs redirect into the right market', () => {
  const r = (p, params = {}, query = {}) => find(p).redirect({ params, query });
  assert.equal(r('/analysis/:symbol?', { symbol: 'BTCUSDT' }), '/crypto/analysis/BTCUSDT');
  assert.equal(r('/portfolio', {}, { market: 'CRYPTO' }), '/crypto/portfolio');
  assert.equal(r('/alerts', {}, { symbol: 'BTCUSDT' }), '/crypto/alerts?symbol=BTCUSDT');
  assert.equal(r('/journal', {}, { new: 'RELIANCE.NS' }), '/india/journal?new=RELIANCE.NS');
  assert.equal(r('/research/:symbol?/:tab?', { symbol: 'TCS.NS', tab: 'risks' }), '/india/research/TCS.NS/risks');
  assert.equal(r('/orders'), '/crypto/orders');   // falls back to the last market used (CRYPTO above)
  assert.equal(find('/markets').redirect({ query: { tab: 'crypto' } }), '/crypto/overview');
  assert.equal(find('/markets').redirect({ query: { tab: 'stocks' } }), '/india/overview');
  assert.equal(find('/india').redirect(), '/india/overview');
});
t('US market: symbols, paths, nav, redirects', () => {
  assert.equal(mc.marketOfSymbol('AAPL.US'), 'US'); assert.equal(mc.marketOfSymbol('^GSPC.US'), 'US'); assert.equal(mc.marketOfSymbol('^NSEI'), 'STOCK'); assert.equal(mc.marketOfSymbol('BTCUSDT'), 'CRYPTO');
  assert.equal(mc.mpath('US', '/portfolio'), '/us/portfolio'); assert.equal(mc.marketOfSlug('us'), 'US'); assert.equal(mc.plainSymbol('AAPL.US'), 'AAPL'); assert.equal(mc.plainSymbol('BTCUSDT'), 'BTC/USDT');
  assert.equal(mc.MARKET_NAV.US.length, 10); assert.equal(find('/us/analysis/:symbol?').market, 'US');
  assert.equal(find('/us').redirect(), '/us/overview'); assert.equal(find('/markets').redirect({ query: { tab: 'us' } }), '/us/overview');
  assert.equal(find('/india/analysis/:symbol?').redirect({ params: { symbol: 'AAPL.US' }, query: {} }), '/us/analysis/AAPL.US');
  assert.equal(find('/crypto/analysis/:symbol?').redirect({ params: { symbol: 'MSFT.US' }, query: {} }), '/us/analysis/MSFT.US');
  assert.equal(find('/analysis/:symbol?').redirect({ params: { symbol: 'NVDA.US' }, query: {} }), '/us/analysis/NVDA.US');
  assert.equal(find('/us/research/:symbol?/:tab?'), undefined);   // company research stays Indian-only
});
t('nav structure matches the spec', () => {
  assert.equal(mc.MARKET_NAV.STOCK.length, 11); assert.equal(mc.MARKET_NAV.CRYPTO.length, 9);
  assert.ok(!mc.MARKET_NAV.STOCK.some(([, l]) => /XAU/i.test(l)));
});
console.log(`${n} groups passed`);
