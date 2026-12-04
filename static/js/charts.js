// TradingView Lightweight Charts wrapper (financial charts) + Chart.js helpers (dashboards).
import { sma, ema, bollinger } from './indicators.js';
import { info, pointLabel, BIAS_ARROW } from './pattern-icons.js';

const LW = () => window.LightweightCharts;
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const themeOpts = () => ({
  layout: { background: { type: 'solid', color: css('--card') }, textColor: css('--muted'), fontFamily: css('--font') },
  grid: { vertLines: { color: css('--border') + '55' }, horzLines: { color: css('--border') + '55' } },
  rightPriceScale: { borderColor: css('--border') }, timeScale: { borderColor: css('--border'), timeVisible: true, secondsVisible: false },
  crosshair: { mode: 0 },
  localization: { locale: 'en-IN' }, // never depend on navigator.language (some browsers report malformed tags)
});
// Light-theme shades for the fixed series colours (the dark theme keeps the original colours untouched).
const LIGHT_SHADE = { '#ffb74d': '#E08600', '#64b5f6': '#1E7BD6', '#26c6da': '#00929F', '#90a4ae': '#5F7A89', '#9ccc65': '#5E9A25', '#ab47bc': '#9A27AE', '#00c853': '#0A9C4A', '#ff5252': '#E0303A' };
export const themed = (hex) => (document.documentElement.dataset.theme === 'light' ? (LIGHT_SHADE[String(hex).toLowerCase()] || hex) : hex);
const MIN_BARS = 8;
const ZOOM_ICON = {
  in: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5M11 8v6M8 11h6"/></svg>',
  out: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5M8 11h6"/></svg>',
  fit: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>',
};
const OVERLAYS = {
  sma20: { label: 'SMA 20', color: '#FFB74D' }, sma50: { label: 'SMA 50', color: '#64B5F6' },
  ema20: { label: 'EMA 20', color: '#ab47bc' }, ema50: { label: 'EMA 50', color: '#26c6da' }, bb: { label: 'Bollinger (20,2)', color: '#90a4ae' },
};
export const OVERLAY_LIST = Object.entries(OVERLAYS).map(([id, v]) => ({ id, ...v }));

export class PriceChart {
  constructor(box, { storageKey = '', onLegend } = {}) {
    this.box = box; this.storageKey = storageKey; this.onLegend = onLegend; this.hooks = {}; // hooks: rebuild / tick / dispose (used by chart-trading.js)
    box.innerHTML = '<div class="chart"></div><canvas class="overlay"></canvas><div class="legend"></div>'
      + `<div class="chart-ctl" role="group" aria-label="Chart zoom"><button type="button" data-zoom="in" title="Zoom in" aria-label="Zoom in">${ZOOM_ICON.in}</button><button type="button" data-zoom="out" title="Zoom out" aria-label="Zoom out">${ZOOM_ICON.out}</button><button type="button" data-zoom="fit" title="Reset zoom (show all)" aria-label="Reset zoom">${ZOOM_ICON.fit}</button></div>`;
    this.el = box.querySelector('.chart'); this.canvas = box.querySelector('canvas'); this.legend = box.querySelector('.legend');
    this.chart = LW().createChart(this.el, { ...themeOpts(), autoSize: true });
    this.ctl = box.querySelector('.chart-ctl');
    this.type = 'candles'; this.candles = []; this.overlays = new Set(); this.overlaySeries = {}; this.showVolume = true;
    this.tool = null; this.drawings = []; this.pending = null; this.priceLines = []; this.pattern = null;
    this._build();
    this.chart.subscribeCrosshairMove((p) => { this._legend(p); this._paint(); });
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(() => this._paint());
    this.ro = new ResizeObserver(() => { this._size(); this._paint(); }); this.ro.observe(box);
    this._themeHandler = () => { this.chart.applyOptions(themeOpts()); this._build(true); };
    window.addEventListener('tl:theme', this._themeHandler);
    ['wheel', 'mouseup', 'touchend'].forEach((ev) => box.addEventListener(ev, () => requestAnimationFrame(() => this._paint())));
    this.ctl.addEventListener('click', (e) => { const b = e.target.closest('[data-zoom]'); if (!b) return; const k = b.dataset.zoom; if (k === 'fit') this.fit(); else this.zoom(k === 'in' ? 0.7 : 1 / 0.7); });
    ['mousedown', 'dblclick', 'touchstart'].forEach((ev) => this.ctl.addEventListener(ev, (e) => e.stopPropagation()));
    this.canvas.addEventListener('click', (e) => this._click(e));
    this.canvas.addEventListener('mousemove', (e) => { if (this.pending) { this.pending.hover = this._pt(e); this._paint(); } });
    this._size();
  }
  _size() { const r = this.box.getBoundingClientRect(); const d = window.devicePixelRatio || 1; this.canvas.width = r.width * d; this.canvas.height = r.height * d; this.canvas.style.width = r.width + 'px'; this.canvas.style.height = r.height + 'px'; this.d = d; }
  _build(keep) {
    if (this.main) this.chart.removeSeries(this.main);
    if (this.vol) this.chart.removeSeries(this.vol);
    const pos = css('--pos'), neg = css('--neg');
    if (this.type === 'candles') this.main = this.chart.addCandlestickSeries({ upColor: pos, downColor: neg, borderUpColor: pos, borderDownColor: neg, wickUpColor: pos, wickDownColor: neg });
    else if (this.type === 'area') this.main = this.chart.addAreaSeries({ lineColor: css('--accent'), topColor: css('--accent') + '55', bottomColor: css('--accent') + '05', lineWidth: 2 });
    else this.main = this.chart.addLineSeries({ color: css('--accent'), lineWidth: 2 });
    this.vol = this.chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'vol', lastValueVisible: false, priceLineVisible: false });
    this.chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    this.priceLines = [];
    if (keep || this.candles.length) { this._fill(); this._applyOverlays(); this._restoreHLines(); }
    this.hooks?.rebuild?.();
  }
  _fill() {
    const c = this.candles;
    this.main.setData(this.type === 'candles' ? c.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })) : c.map((x) => ({ time: x.time, value: x.close })));
    const pos = css('--pos') + '88', neg = css('--neg') + '88';
    this.vol.setData(this.showVolume ? c.map((x) => ({ time: x.time, value: x.volume, color: x.close >= x.open ? pos : neg })) : []);
  }
  setData(candles) { this.candles = candles; this._fill(); this._applyOverlays(); this.chart.timeScale().fitContent(); this._loadDrawings(); this._legend(); this._paint(); }
  setType(t) { this.type = t; this._build(true); }
  // ---- zoom / pan. factor < 1 zooms in, > 1 zooms out; anchorX (px) is the point that stays under the cursor (default: centre of the view)
  zoom(factor, anchorX) {
    const ts = this.chart.timeScale(), r = ts.getVisibleLogicalRange(); if (!r || !this.candles.length) return;
    const span = r.to - r.from, max = Math.max(this.candles.length * 1.5, 60), next = Math.min(max, Math.max(MIN_BARS, span * factor));
    let a = anchorX != null ? ts.coordinateToLogical(anchorX) : null; if (a == null) a = r.from + span / 2;
    const t = (a - r.from) / span, from = a - t * next; ts.setVisibleLogicalRange({ from, to: from + next });
  }
  pan(dx) { const ts = this.chart.timeScale(), bs = ts.options().barSpacing || 6, pos = ts.scrollPosition(); ts.scrollToPosition(pos - dx / bs, false); }
  fit() { this.chart.timeScale().fitContent(); this.chart.priceScale('right').applyOptions({ autoScale: true }); }
  /** Edges (unix seconds) of the candles currently on screen: what the user is looking at, sent to the AI with each question. */
  visibleWindow() {
    const r = this.chart.timeScale().getVisibleLogicalRange(), c = this.candles; if (!r || !c.length) return null;
    const i = Math.max(0, Math.min(c.length - 1, Math.ceil(r.from))), j = Math.max(i, Math.min(c.length - 1, Math.floor(r.to)));
    return { from: c[i].time, to: c[j].time, bars: j - i + 1 };
  }
  /** Adds a round button to the control cluster on the chart (used for the "Ask AI" button). */
  addControl(svg, title, onClick, extra = '') {
    const b = document.createElement('button'); b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.innerHTML = svg; if (extra) b.className = extra;
    b.addEventListener('click', onClick); this.ctl.prepend(b); return b;
  }
  screenshot() { try { return this.chart.takeScreenshot().toDataURL('image/jpeg', 0.85); } catch { return null; } }
  setVolume(on) { this.showVolume = on; this._fill(); }
  setOverlays(set) { this.overlays = new Set(set); this._applyOverlays(); }
  _applyOverlays() {
    Object.values(this.overlaySeries).flat().forEach((s) => this.chart.removeSeries(s)); this.overlaySeries = {};
    const line = (color, data, w = 1) => { const s = this.chart.addLineSeries({ color, lineWidth: w, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false }); s.setData(data); return s; };
    for (const id of this.overlays) {
      const color = themed(OVERLAYS[id].color); const c = this.candles;
      if (id === 'bb') { const b = bollinger(c); this.overlaySeries[id] = [line(color, b.upper), line(color + 'aa', b.middle), line(color, b.lower)]; }
      else { const n = Number(id.replace(/\D/g, '')); this.overlaySeries[id] = [line(color, (id.startsWith('sma') ? sma : ema)(c, n), 2)]; }
    }
  }
  update(candle) { // live tick: replaces the forming candle or appends a new one
    const last = this.candles[this.candles.length - 1];
    if (last && candle.time === last.time) this.candles[this.candles.length - 1] = candle; else if (!last || candle.time > last.time) this.candles.push(candle); else return;
    this.main.update(this.type === 'candles' ? { time: candle.time, open: candle.open, high: candle.high, low: candle.low, close: candle.close } : { time: candle.time, value: candle.close });
    if (this.showVolume) this.vol.update({ time: candle.time, value: candle.volume, color: candle.close >= candle.open ? css('--pos') + '88' : css('--neg') + '88' });
    this._legend();
    this.hooks.tick?.(candle);
  }
  _legend(p) {
    let c = null;
    if (p?.time) { const d = p.seriesData?.get(this.main); if (d) c = this.candles.find((x) => x.time === p.time) || null; }
    c = c || this.candles[this.candles.length - 1]; if (!c) { this.legend.textContent = ''; return; }
    const f = (v) => (Math.abs(v) < 1 ? v.toPrecision(4) : v.toFixed(2)); const up = c.close >= c.open;
    this.legend.innerHTML = `O <b>${f(c.open)}</b> H <b>${f(c.high)}</b> L <b>${f(c.low)}</b> C <b style="color:${up ? css('--pos') : css('--neg')}">${f(c.close)}</b> V <b>${Number(c.volume).toLocaleString('en-IN', { maximumFractionDigits: 2 })}</b>`;
    this.onLegend?.(c);
  }
  // ---- drawing tools (rendered on a canvas over the chart; stored as time/price so they survive pan & zoom)
  setTool(tool) { this.tool = tool; this.pending = null; this.canvas.classList.toggle('drawing', !!tool); this._paint(); }
  _pt(e) {
    const r = this.canvas.getBoundingClientRect(); const x = e.clientX - r.left, y = e.clientY - r.top;
    const time = this.chart.timeScale().coordinateToTime(x), price = this.main.coordinateToPrice(y);
    return time == null || price == null ? null : { time, price, x, y };
  }
  _click(e) {
    if (!this.tool) return; const pt = this._pt(e); if (!pt) return;
    const p = { time: pt.time, price: pt.price };
    if (this.tool === 'hline') { this.drawings.push({ type: 'hline', p1: p }); this._addHLine(p.price); }
    else if (this.tool === 'vline') this.drawings.push({ type: 'vline', p1: p });
    else if (!this.pending) { this.pending = { type: this.tool, p1: p }; return; }
    else { this.drawings.push({ type: this.pending.type, p1: this.pending.p1, p2: p }); this.pending = null; }
    this._saveDrawings(); this._paint();
  }
  _addHLine(price) { this.priceLines.push(this.main.createPriceLine({ price, color: themed('#FFB74D'), lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '' })); }
  _restoreHLines() { this.priceLines = []; this.drawings.filter((d) => d.type === 'hline').forEach((d) => this._addHLine(d.p1.price)); }
  addHLineAt(price) { const t = this.candles.length ? this.candles[this.candles.length - 1].time : 0; this.drawings.push({ type: 'hline', p1: { time: t, price } }); this._addHLine(price); this._saveDrawings(); }
  clearDrawings() { this.drawings = []; this.pending = null; this.priceLines.forEach((l) => this.main.removePriceLine(l)); this.priceLines = []; this._saveDrawings(); this._paint(); }
  undoDrawing() {
    const d = this.drawings.pop(); if (d?.type === 'hline') { const l = this.priceLines.pop(); if (l) this.main.removePriceLine(l); }
    this._saveDrawings(); this._paint();
  }
  _saveDrawings() { if (!this.storageKey) return; try { localStorage.setItem('tl-draw:' + this.storageKey, JSON.stringify(this.drawings)); } catch { /* UI-only convenience */ } }
  _loadDrawings() {
    this.priceLines.forEach((l) => this.main.removePriceLine(l)); this.priceLines = []; this.drawings = [];
    if (!this.storageKey) return;
    try { this.drawings = JSON.parse(localStorage.getItem('tl-draw:' + this.storageKey) || '[]'); } catch { this.drawings = []; }
    this._restoreHLines();
  }
  _xy(p) { const x = this.chart.timeScale().timeToCoordinate(p.time), y = this.main.priceToCoordinate(p.price); return x == null || y == null ? null : { x, y }; }
  // ---- detected chart pattern (see pattern-icons.js): marked points, joining line, neckline and a status badge, drawn on the canvas layer
  setPattern(p) { this.pattern = p || null; this._paint(); }
  _snap(t) { // latest loaded candle at or before time t (the pattern was found on 15m candles; this chart may use another timeframe)
    const c = this.candles; if (!c.length || t < c[0].time) return null; let lo = 0, hi = c.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (c[mid].time <= t) lo = mid; else hi = mid - 1; } return c[lo].time;
  }
  _pxy(time, price) { const s = this._snap(time); return s == null ? null : this._xy({ time: s, price }); }
  _paintPattern(ctx, w, h) {
    const P = this.pattern; if (!P || !this.candles.length) return;
    const bear = P.bias === 'bearish', col = css(bear ? '--neg' : '--pos'), confirmed = P.status === 'CONFIRMED', alpha = confirmed ? 1 : 0.7;
    const pts = P.points.map((q) => ({ ...q, ...(this._pxy(q.time, q.price) || {}) })).filter((q) => q.x !== undefined);
    ctx.save(); ctx.globalAlpha = alpha; ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    if (P.neckline) { const a = this._pxy(P.neckline.t1, P.neckline.p1), b = this._pxy(P.neckline.t2, P.neckline.p2); if (a && b) {
      const dx = b.x - a.x, slope = dx ? (b.y - a.y) / dx : 0, endX = Math.max(b.x, w - 70), endY = b.y + slope * (endX - b.x);
      ctx.strokeStyle = col; ctx.lineWidth = 1.4; ctx.setLineDash([7, 5]); ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(endX, endY); ctx.stroke(); ctx.setLineDash([]);
      this._tag(ctx, 'Neckline', Math.min(endX, w - 76) - 52, endY + (bear ? 14 : -14), col, false); } }
    if (pts.length > 1) { ctx.strokeStyle = col; ctx.lineWidth = 2.2; ctx.setLineDash(confirmed ? [] : [5, 4]); ctx.beginPath(); pts.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y))); ctx.stroke(); ctx.setLineDash([]); }
    pts.forEach((q, i) => {
      const prev = pts[i - 1] || pts[i + 1], next = pts[i + 1] || pts[i - 1], high = q.y <= Math.min(prev?.y ?? q.y, next?.y ?? q.y);   // screen y grows downwards
      ctx.fillStyle = col; ctx.strokeStyle = css('--card') || '#fff'; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(q.x, q.y, 5.5, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      this._tag(ctx, pointLabel(q.label), q.x, q.y + (high ? -16 : 18), col, true);
    });
    ctx.restore();
    const text = `${BIAS_ARROW[P.bias]} ${info(P.pattern).label} · ${confirmed ? 'Confirmed' : 'Forming'}`;   // status badge, top-left under the OHLC legend
    ctx.font = '600 12px system-ui, sans-serif'; const tw = ctx.measureText(text).width + 22, bx = 12, by = 38;
    ctx.fillStyle = col; ctx.globalAlpha = 0.18; this._pill(ctx, bx, by, tw, 24); ctx.fill(); ctx.globalAlpha = 1; ctx.strokeStyle = col; ctx.lineWidth = 1; this._pill(ctx, bx, by, tw, 24); ctx.stroke();
    ctx.fillStyle = col; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(text, bx + 11, by + 12.5);
  }
  _pill(ctx, x, y, w, h) { ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(x, y, w, h, 6); else ctx.rect(x, y, w, h); }
  _tag(ctx, text, x, y, col, center) {
    ctx.font = '600 11px system-ui, sans-serif'; const tw = ctx.measureText(text).width + 10, bx = center ? x - tw / 2 : x;
    ctx.globalAlpha = 0.9; ctx.fillStyle = css('--card') || '#101c36'; this._pill(ctx, bx, y - 9, tw, 18); ctx.fill(); ctx.globalAlpha = 1;
    ctx.fillStyle = col; ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.fillText(text, bx + 5, y + 0.5);
  }
  _paint() {
    const ctx = this.canvas.getContext('2d'); const d = this.d || 1; ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    const w = this.canvas.width / d, h = this.canvas.height / d; ctx.lineWidth = 1.6; ctx.strokeStyle = themed('#FFB74D'); ctx.fillStyle = themed('#FFB74D') + '22';
    const all = [...this.drawings]; if (this.pending?.hover) all.push({ type: this.pending.type, p1: this.pending.p1, p2: this.pending.hover, preview: true });
    for (const s of all) {
      if (s.type === 'hline') continue; // drawn as a native price line
      const a = this._xy(s.p1); if (!a) continue;
      ctx.setLineDash(s.preview ? [4, 4] : []);
      if (s.type === 'vline') { ctx.beginPath(); ctx.moveTo(a.x, 0); ctx.lineTo(a.x, h); ctx.stroke(); continue; }
      const b = s.p2.x !== undefined ? { x: s.p2.x, y: s.p2.y } : this._xy(s.p2); if (!b) continue;
      if (s.type === 'trend') { ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
      else if (s.type === 'rect') { ctx.fillRect(a.x, a.y, b.x - a.x, b.y - a.y); ctx.strokeRect(a.x, a.y, b.x - a.x, b.y - a.y); }
    }
    ctx.setLineDash([]);
    this._paintPattern(ctx, w, h);
  }
  dispose() { this.hooks.dispose?.(); window.removeEventListener('tl:theme', this._themeHandler); this.ro.disconnect(); this.chart.remove(); }
}

// ---- multi-line % comparison chart
export function compareChart(box, series) {
  box.innerHTML = ''; const chart = LW().createChart(box, { ...themeOpts(), autoSize: true });
  const colors = ['#9B5CFF', '#FFB74D', '#00C853', '#64B5F6'];
  series.forEach((s, i) => { const l = chart.addLineSeries({ color: colors[i % 4], lineWidth: 2, title: s.symbol, priceFormat: { type: 'custom', formatter: (v) => v.toFixed(2) + '%' } }); l.setData(s.points); });
  chart.timeScale().fitContent(); return chart;
}

// ---- Chart.js helpers (non-financial dashboard charts)
const PALETTE = ['#9B5CFF', '#C5A0FF', '#6827D9', '#64B5F6', '#FFB74D', '#E879F9', '#26c6da', '#9ccc65', '#ff7043', '#78909c'];
export function doughnut(canvas, labels, values) {
  return new window.Chart(canvas, { type: 'doughnut', data: { labels, datasets: [{ data: values, backgroundColor: labels.map((l, i) => (l === 'CASH' ? '#625B73' : PALETTE[i % PALETTE.length])), borderColor: css('--card'), borderWidth: 2 }] },
    options: { plugins: { legend: { position: 'bottom', labels: { color: css('--text') } } }, maintainAspectRatio: false } });
}
export function lineChart(canvas, labels, values, label) {
  const last = values[values.length - 1] ?? 0; const col = last >= 0 ? css('--pos') : css('--neg');
  return new window.Chart(canvas, { type: 'line', data: { labels, datasets: [{ label, data: values, borderColor: col, backgroundColor: col + '22', fill: true, tension: 0.2, pointRadius: values.length > 40 ? 0 : 3 }] },
    options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { color: css('--muted'), maxTicksLimit: 8 }, grid: { color: css('--border') + '55' } }, y: { ticks: { color: css('--muted') }, grid: { color: css('--border') + '55' } } } } });
}
export function sparkline(values, up) {
  if (!values || values.length < 2) return '';
  const min = Math.min(...values), max = Math.max(...values), r = max - min || 1;
  const xy = values.map((v, i) => [((i / (values.length - 1)) * 88 + 1), (24 - ((v - min) / r) * 20)]);
  const pts = xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
  const col = up ? 'var(--pos)' : 'var(--neg)', gid = 'sg' + Math.random().toString(36).slice(2, 7);
  return `<svg class="spark" viewBox="0 0 90 28" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".38"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs><polygon fill="url(#${gid})" points="1,28 ${pts} 89,28"/><polyline fill="none" stroke="${col}" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round" points="${pts}"/></svg>`;
}
