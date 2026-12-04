// Pure-logic tests: journal stop/target-from-money, password rules, indicator list. node tests/js/journal-auth.test.mjs
import assert from 'node:assert/strict';
const noop = () => {};
globalThis.localStorage = { getItem: () => null, setItem: noop, removeItem: noop };
globalThis.document = { documentElement: { dataset: {} }, getElementById: () => null, addEventListener: noop, body: { dataset: {} }, createElement: () => ({}) };
globalThis.window = { addEventListener: noop, dispatchEvent: noop, matchMedia: () => ({ matches: false }) };
globalThis.location = { hash: '' }; globalThis.history = { replaceState: noop };
const { levelFromDistance } = await import('../../static/js/journal.js');
const { passwordProblems } = await import('../../static/js/auth-pages.js');
let n = 0; const t = (name, fn) => { fn(); n++; console.log('ok -', name); };
t('stop loss from a distance: entry 145, buy, 5 -> 140; sell -> 150', () => {
  assert.equal(levelFromDistance('BUY', 145, 5, 'stop'), 140);
  assert.equal(levelFromDistance('SELL', 145, 5, 'stop'), 150);
});
t('target from a distance (BUY: above entry, SELL: below)', () => {
  assert.equal(levelFromDistance('BUY', 145, 10, 'target'), 155);
  assert.equal(levelFromDistance('SELL', 145, 10, 'target'), 135);
});
t('a distance larger than the entry gives a non-positive level (caller rejects it)', () => { assert.ok(levelFromDistance('BUY', 100, 500, 'stop') <= 0); });
t('password rules mirror the server', () => {
  assert.ok(passwordProblems('short1').includes('At least 8 characters'));
  assert.ok(passwordProblems('abcdefghij').includes('Mix letters with numbers or symbols'));
  assert.ok(passwordProblems('password123').includes('Not a common or repetitive password'));
  assert.ok(passwordProblems('aaaa1111').includes('Not a common or repetitive password'));
  assert.ok(passwordProblems('sucheth-77x', 'sucheth@example.com').includes('Does not contain your email name'));
  assert.deepEqual(passwordProblems('Str0ng-Pass!', 'a@b.co'), []);
});
console.log(`${n} groups passed`); process.exit(0);
