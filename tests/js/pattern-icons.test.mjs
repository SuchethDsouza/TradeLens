// Pattern icons + chart overlay logic. node tests/js/pattern-icons.test.mjs
import assert from 'node:assert/strict';
const noop = () => {};
globalThis.localStorage = { getItem: () => null, setItem: noop, removeItem: noop };
globalThis.document = { documentElement: { dataset: {}, style: {} }, getElementById: () => null, addEventListener: noop, body: { dataset: {} }, createElement: () => ({}) };
globalThis.getComputedStyle = () => ({ getPropertyValue: () => '#e24b4a' });
globalThis.window = { addEventListener: noop, dispatchEvent: noop, matchMedia: () => ({ matches: false }), devicePixelRatio: 1 };
const { PATTERNS, toChartPattern, pointLabel, info, patternIcon, patternBadge } = await import('../../static/js/pattern-icons.js');
const { PriceChart } = await import('../../static/js/charts.js');
let n = 0; const t = (name, fn) => { fn(); n++; console.log('ok -', name); };

const hs = { pattern: 'HEAD_AND_SHOULDERS', status: 'CONFIRMED', match_quality: 'STRONG', supporting_points: [
  { label: 'LEFT_SHOULDER', timestamp: 900000, price: 105 }, { label: 'LEFT_TROUGH', timestamp: 1800000, price: 100 }, { label: 'HEAD', timestamp: 2700000, price: 112 },
  { label: 'RIGHT_TROUGH', timestamp: 3600000, price: 100 }, { label: 'RIGHT_SHOULDER', timestamp: 4500000, price: 105 }],
  neckline: { start_time: 1800000, start_price: 100, end_time: 3600000, end_price: 100 } };

t('all four detector patterns have an icon, a label and a bias', () => {
  assert.deepEqual(['DOUBLE_TOP', 'DOUBLE_BOTTOM', 'HEAD_AND_SHOULDERS', 'INVERSE_HEAD_AND_SHOULDERS'].map((k) => PATTERNS[k].bias), ['bearish', 'bullish', 'bearish', 'bullish']);
  for (const k of Object.keys(PATTERNS)) assert.ok(PATTERNS[k].glyph.includes('<') && PATTERNS[k].label, k);
  assert.ok(String(patternIcon('DOUBLE_TOP').value ?? patternIcon('DOUBLE_TOP')).includes('<svg'));
  assert.equal(info('SOMETHING_NEW').label, 'No pattern');
});
t('server pattern -> chart pattern (ms to seconds, neckline kept)', () => {
  const c = toChartPattern(hs);
  assert.equal(c.bias, 'bearish'); assert.equal(c.status, 'CONFIRMED'); assert.equal(c.points[0].time, 900); assert.equal(c.neckline.t2, 3600); assert.equal(c.points.length, 5);
});
t('nothing to draw for no pattern / not enough data / missing points', () => {
  assert.equal(toChartPattern({ pattern: 'NO_PATTERN', supporting_points: [] }), null); assert.equal(toChartPattern({ pattern: 'INSUFFICIENT_DATA' }), null);
  assert.equal(toChartPattern({ pattern: 'DOUBLE_TOP', supporting_points: [] }), null); assert.equal(toChartPattern(null), null);
});
t('readable point labels', () => { assert.equal(pointLabel('RIGHT_SHOULDER'), 'Right shoulder'); assert.equal(pointLabel('PEAK_1'), 'Top 1'); assert.equal(pointLabel('TROUGH_2'), 'Bottom 2'); });

// chart overlay: call the real painter with a stub chart (candles every 15 minutes) and a recording canvas context
const calls = []; const ctx = new Proxy({}, { get: (_, k) => (k === 'measureText' ? () => ({ width: 40 }) : (...a) => calls.push([k, a])), set: (_, k, v) => { calls.push(['set:' + k, v]); return true; } });
const candles = Array.from({ length: 40 }, (_, i) => ({ time: 900 * (i + 1) }));
const stub = (candlesArg = candles) => { const o = { candles: candlesArg, pattern: toChartPattern(hs), _xy: (p) => ({ x: p.time / 10, y: 400 - p.price }) };
  Object.assign(o, { _snap: PriceChart.prototype._snap, _pxy: PriceChart.prototype._pxy, _pill: PriceChart.prototype._pill, _tag: PriceChart.prototype._tag }); return o; };
t('snapping: latest loaded candle at or before the pattern time; none before the first candle', () => {
  const s = stub(); assert.equal(s._snap(1000), 900); assert.equal(s._snap(900), 900); assert.equal(s._snap(899), null); assert.equal(s._snap(1e9), 36000);
});
t('overlay draws joined points, five markers, a neckline and a status badge', () => {
  calls.length = 0; const s = stub(); PriceChart.prototype._paintPattern.call(s, ctx, 800, 500);
  assert.equal(calls.filter((c) => c[0] === 'arc').length, 5, 'one marker per key point');
  const texts = calls.filter((c) => c[0] === 'fillText').map((c) => c[1][0]);
  for (const want of ['Left shoulder', 'Head', 'Right shoulder', 'Neckline']) assert.ok(texts.includes(want), want);
  assert.ok(texts.some((x) => x.includes('Head and shoulders') && x.includes('Confirmed') && x.includes('▼')), 'badge text');
  assert.ok(calls.some((c) => c[0] === 'setLineDash' && c[1][0].length === 2), 'dashed neckline');
});
t('a forming pattern is drawn lighter with a "Forming" badge', () => {
  calls.length = 0; const s = stub(); s.pattern = { ...s.pattern, status: 'FORMING' }; PriceChart.prototype._paintPattern.call(s, ctx, 800, 500);
  assert.ok(calls.filter((c) => c[0] === 'fillText').some((c) => c[1][0].includes('Forming')));
  assert.ok(calls.some((c) => c[0] === 'set:globalAlpha' && c[1] === 0.7));
});
t('no overlay and no error when the pattern lies before the loaded candles', () => {
  calls.length = 0; const s = stub([{ time: 99999 }, { time: 100899 }]); PriceChart.prototype._paintPattern.call(s, ctx, 800, 500);
  assert.equal(calls.filter((c) => c[0] === 'arc').length, 0);
});
console.log(`${n} groups passed`); process.exit(0);
