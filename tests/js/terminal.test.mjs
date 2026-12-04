// Pure-logic tests for the Paper Trading terminal (stubbed browser globals; no server needed).
import assert from 'node:assert/strict';
const noop = () => {};
globalThis.localStorage = { getItem: () => null, setItem: noop };
globalThis.document = { documentElement: { dataset: {} }, getElementById: () => null, addEventListener: noop, body: { dataset: {} } };
globalThis.window = { addEventListener: noop, dispatchEvent: noop, matchMedia: () => ({ matches: false }) };
globalThis.location = { hash: '' }; globalThis.history = { replaceState: noop };
const { levelFromAmount, orderTypeFor, LOT_SIZE } = await import('../../static/js/trade-terminal.js');
const { projectPnl } = await import('../../static/js/protection.js');
let n = 0; const t = (name, fn) => { fn(); n++; console.log('ok -', name); };
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);
t('amount -> level -> amount round trip (long, with fees)', () => { for (const [q, e, pnl, fr] of [[0.02, 2251.06, 5, 0.001], [10, 2500, 150, 0.001], [3, 100, -12, 0]]) close(projectPnl(q, e, levelFromAmount(q, e, pnl, fr, false), fr, false), pnl); });
t('amount -> level -> amount round trip (short, with fees)', () => { for (const [q, e, pnl, fr] of [[0.5, 60000, 40, 0.001], [10, 2500, -90, 0.001]]) close(projectPnl(q, e, levelFromAmount(q, e, pnl, fr, true), fr, true), pnl); });
t('long take-profit is above entry, stop-loss below; short is the reverse', () => {
  assert.ok(levelFromAmount(1, 100, 5, 0.001, false) > 100); assert.ok(levelFromAmount(1, 100, -5, 0.001, false) < 100);
  assert.ok(levelFromAmount(1, 100, 5, 0.001, true) < 100); assert.ok(levelFromAmount(1, 100, -5, 0.001, true) > 100);
});
t('"when price is" picks limit vs stop from side and current price', () => {
  assert.equal(orderTypeFor('BUY', 2250, 2251), 'LIMIT'); assert.equal(orderTypeFor('BUY', 2260, 2251), 'STOP');
  assert.equal(orderTypeFor('SELL', 2260, 2251), 'LIMIT'); assert.equal(orderTypeFor('SELL', 2240, 2251), 'STOP');
});
t('lot size: 1 lot = 25 shares for Indian and US stocks, 1 token for crypto', () => { assert.equal(LOT_SIZE.STOCK, 25); assert.equal(LOT_SIZE.US, 25); assert.equal(LOT_SIZE.CRYPTO, 1); assert.equal(10 * LOT_SIZE.STOCK, 250); });
console.log(`${n} groups passed`); process.exit(0);
