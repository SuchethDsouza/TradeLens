// TradingView Lightweight Charts wrappers (vendored). Colours come from the TradeLens theme variables, and every
// chart is re-themed live when the user toggles light/dark. Charts are registered so they can be disposed.
import { el, fmtNumber } from './util.js';

const live = new Set();
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

function lib() {
  if (!window.LightweightCharts) throw new Error('Charting library failed to load.');
  return window.LightweightCharts;
}

const theme = () => ({
  layout: { background: { color: 'transparent' }, textColor: css('--muted'), fontFamily: css('--font') || 'system-ui, sans-serif' },
  grid: { vertLines: { color: css('--border') + '66' }, horzLines: { color: css('--border') + '66' } },
  rightPriceScale: { borderColor: css('--border') },
  timeScale: { borderColor: css('--border'), timeVisible: false },
  crosshair: { mode: 0 },
  localization: { locale: 'en-IN' }, // never depend on navigator.language
});

function makeChart(container, height) {
  const chart = lib().createChart(container, { ...theme(), width: container.clientWidth || 600, height });
  const ro = new ResizeObserver(() => chart.applyOptions({ width: container.clientWidth, height: container.clientHeight || height }));
  ro.observe(container);
  const handle = {
    chart, recolor: [],
    destroy() { ro.disconnect(); try { chart.remove(); } catch { /* already removed */ } live.delete(handle); },
    retheme() { chart.applyOptions(theme()); handle.recolor.forEach((fn) => fn()); },
  };
  live.add(handle);
  return handle;
}
window.addEventListener('tl:theme', () => live.forEach((h) => h.retheme()));

export function disposeCharts(scope) {
  for (const h of [...live]) if (!scope || scope.contains(h.chart.chartElement())) h.destroy();
}

/** Price chart. bars come from the backend (real provider data). type: 'candles' | 'line'. */
export function createPriceChart(container, bars, type = 'candles', currency = '') {
  const h = makeChart(container, container.clientHeight || 380);
  const { chart } = h;
  const legend = el('div', { class: 'chart-legend', 'data-testid': 'chart-legend', 'aria-live': 'off' });
  container.append(legend);
  let main;
  if (type === 'candles') {
    main = chart.addCandlestickSeries({ borderVisible: false });
    main.setData(bars.filter((b) => b.open !== null && b.high !== null && b.low !== null).map((b) => ({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close })));
    h.recolor.push(() => main.applyOptions({ upColor: css('--pos'), downColor: css('--neg'), wickUpColor: css('--pos'), wickDownColor: css('--neg') }));
  } else {
    main = chart.addLineSeries({ lineWidth: 2 });
    main.setData(bars.map((b) => ({ time: b.time, value: b.close })));
    h.recolor.push(() => main.applyOptions({ color: css('--accent') }));
  }
  const withVolume = bars.filter((b) => b.volume !== null && b.volume !== undefined);
  if (withVolume.length) {
    const vol = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: '' });
    chart.priceScale('').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    const paintVol = () => vol.setData(withVolume.map((b) => ({ time: b.time, value: b.volume, color: (b.close >= (b.open ?? b.close) ? css('--pos') : css('--neg')) + '66' })));
    paintVol(); h.recolor.push(paintVol);
  }
  h.retheme();
  const byTime = new Map(bars.map((b) => [b.time, b]));
  const show = (b) => {
    if (!b) { legend.textContent = ''; return; }
    const parts = [b.time];
    if (type === 'candles' && b.open !== null) parts.push(`O ${fmtNumber(b.open)}`, `H ${fmtNumber(b.high)}`, `L ${fmtNumber(b.low)}`);
    parts.push(`C ${fmtNumber(b.close)} ${currency}`.trim());
    if (b.volume !== null && b.volume !== undefined) parts.push(`Vol ${fmtNumber(b.volume, 0)}`);
    legend.textContent = parts.join('  ·  ');
  };
  show(bars[bars.length - 1]);
  chart.subscribeCrosshairMove((param) => show(param && param.time ? byTime.get(typeof param.time === 'string' ? param.time : '') : bars[bars.length - 1]));
  chart.timeScale().fitContent();
  return h;
}

/** Small series chart for growth/profitability analysis. unit: percent | currency | per_share */
export function createSeriesChart(container, points, unit, currency = '') {
  const h = makeChart(container, container.clientHeight || 200);
  const { chart } = h;
  const toTime = (p) => (/^\d{4}$/.test(p) ? `${p}-12-31` : p);
  const data = points.map((p) => ({ time: toTime(p.period), value: unit === 'percent' ? p.value * 100 : p.value }));
  const scale = currency === 'INR' ? 1e7 : 1e6;
  const fmt = unit === 'percent' ? (v) => `${v.toFixed(1)}%` : unit === 'per_share' ? (v) => v.toFixed(2) : (v) => `${(v / scale).toFixed(0)}`;
  const priceFormat = { type: 'custom', formatter: fmt, minMove: 0.01 };
  if (unit === 'percent') {
    const s = chart.addLineSeries({ lineWidth: 2, priceFormat, pointMarkersVisible: true });
    s.setData(data);
    h.recolor.push(() => s.applyOptions({ color: css('--accent') }));
  } else {
    const s = chart.addHistogramSeries({ priceFormat });
    const paint = () => s.setData(data.map((d) => ({ ...d, color: d.value >= 0 ? css('--accent') : css('--neg') })));
    paint(); h.recolor.push(paint);
  }
  h.retheme();
  chart.timeScale().fitContent();
  return h;
}
