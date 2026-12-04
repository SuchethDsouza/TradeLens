// TradeLens public homepage (#/welcome). Rendered into the existing #public container by the hash router.
// - Market tiles use the read-only /api/public/market-snapshot endpoint (same providers as the signed-in dashboard).
//   If it fails the tiles say so; no price or percentage on this page is ever made up.
// - Every chart / terminal / analytics / research / AI visual is an ILLUSTRATIVE mock built from deterministic sample data and labelled as such.
import { api } from './api.js';
import { qs, qsa, esc } from './ui.js';

// ------------------------------------------------------------------ small helpers
const reduceMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
/** Deterministic PRNG (mulberry32) so illustrative charts look identical on every visit. */
const rng = (seed) => () => { seed |= 0; seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const I = (name, cls = '') => `<svg class="tlh-i ${cls}" aria-hidden="true" focusable="false"><use href="#tlh-i-${name}"/></svg>`;
const fmtPrice = (v, cur) => {
  const n = Number(v); if (!Number.isFinite(n)) return '—';
  const lo = cur === 'USDT' && Math.abs(n) < 1 ? 4 : 2;
  return n.toLocaleString(cur === 'INR' ? 'en-IN' : 'en-US', { minimumFractionDigits: lo, maximumFractionDigits: n < 1 && cur === 'USDT' ? 6 : 2 });
};
const fmtPct = (v) => { const n = Number(v); return Number.isFinite(n) ? `${n > 0 ? '+' : ''}${n.toFixed(2)}%` : '—'; };

// ------------------------------------------------------------------ illustrative chart (SVG, sample data)
function sampleSeries(seed, n, anchors) {
  const r = rng(seed); const out = []; let prev = anchors[0][1];
  const at = (i) => { for (let k = 1; k < anchors.length; k++) { const [x1, y1] = anchors[k - 1], [x2, y2] = anchors[k]; if (i <= x2) return y1 + (y2 - y1) * ((i - x1) / (x2 - x1 || 1)); } return anchors.at(-1)[1]; };
  for (let i = 0; i < n; i++) {
    const c = at(i) + (r() - 0.5) * 3.2, o = prev, hi = Math.max(o, c) + r() * 2.2, lo = Math.min(o, c) - r() * 2.2;
    out.push({ o, h: hi, l: lo, c, v: 30 + r() * 60 + Math.abs(c - o) * 9 }); prev = c;
  }
  return out;
}
const sma = (a, p) => a.map((_, i) => (i < p - 1 ? null : a.slice(i - p + 1, i + 1).reduce((s, x) => s + x.c, 0) / p));
const ema = (a, p) => { const k = 2 / (p + 1); let e = a[0].c; return a.map((x) => (e = x.c * k + e * (1 - k))); };
const std = (a, i, p, m) => Math.sqrt(a.slice(i - p + 1, i + 1).reduce((s, x) => s + (x.c - m) ** 2, 0) / p);

/** Candlestick mock. full=true adds Bollinger Bands, SMA/EMA, drawing-tool rail, pattern markers, timeframes. */
function chartSvg({ seed = 7, n = 66, w = 760, h = 430, full = true } = {}) {
  const c = sampleSeries(seed, n, full
    ? [[0, 138], [9, 121], [18, 104], [25, 118], [32, 103.5], [42, 128], [52, 151], [57, 137], [63, 150], [n - 1, 133]]
    : [[0, 100], [12, 112], [24, 106], [36, 124], [n - 1, 131]]);
  const L = full ? 58 : 14, R = full ? 64 : 58, T = full ? 46 : 14, vh = full ? 56 : 40, B = h - (full ? 26 : 16), ph = B - vh - 12 - T, pw = w - L - R, step = pw / n;
  const lo = Math.min(...c.map((x) => x.l)) - 4, hi = Math.max(...c.map((x) => x.h)) + (full ? 14 : 4);
  const X = (i) => L + step * (i + 0.5), Y = (p) => T + ((hi - p) / (hi - lo)) * ph;
  const vmax = Math.max(...c.map((x) => x.v));
  const s20 = sma(c, 20), e50 = ema(c, 50);
  const line = (arr) => arr.map((v, i) => (v == null ? '' : `${arr.slice(0, i).some((q) => q != null) ? 'L' : 'M'}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`)).join(' ');
  let g = '';
  for (let k = 0; k <= 4; k++) { const y = T + (ph / 4) * k, p = hi - ((hi - lo) / 4) * k; g += `<line class="gl" x1="${L}" x2="${w - R}" y1="${y}" y2="${y}"/><text class="ax" x="${w - R + 8}" y="${y + 4}">${p.toFixed(0)}</text>`; }
  let bb = '';
  if (full) {
    const up = [], dn = [];
    for (let i = 19; i < n; i++) { const m = s20[i], s = std(c, i, 20, m); up.push([i, m + 2 * s]); dn.push([i, m - 2 * s]); }
    const pts = (a) => a.map(([i, v]) => `${X(i).toFixed(1)} ${Y(v).toFixed(1)}`);
    bb = `<path class="bbf" d="M${pts(up).join(' L')} L${pts(dn).reverse().join(' L')}Z"/><path class="bbl" d="M${pts(up).join(' L')}"/><path class="bbl" d="M${pts(dn).join(' L')}"/>`;
  }
  const candles = c.map((x, i) => { const up = x.c >= x.o, cls = up ? 'up' : 'dn', bw = Math.max(2.5, step * 0.62); return `<g class="${cls}"><line x1="${X(i)}" x2="${X(i)}" y1="${Y(x.h)}" y2="${Y(x.l)}"/><rect x="${X(i) - bw / 2}" y="${Y(Math.max(x.o, x.c))}" width="${bw}" height="${Math.max(1.2, Math.abs(Y(x.o) - Y(x.c)))}" rx="1"/></g>`; }).join('');
  const vols = c.map((x, i) => `<rect class="${x.c >= x.o ? 'vu' : 'vd'}" x="${X(i) - step * 0.31}" y="${B - (x.v / vmax) * vh}" width="${step * 0.62}" height="${(x.v / vmax) * vh}"/>`).join('');
  let extra = '';
  if (full) {
    const lowA = c[18], lowB = c[32], hiA = c[52], hiB = c[63];
    const tag = (i, price, text, up) => `<g class="tag ${up ? 'tu' : 'td'}" transform="translate(${X(i)} ${up ? Y(price) + 26 : Y(price) - 20})"><circle r="4"/><text y="${up ? 20 : -10}" text-anchor="middle">${text}</text></g>`;
    extra = `<line class="neck nu" x1="${X(18)}" x2="${X(46)}" y1="${Y(Math.max(...c.slice(18, 33).map((x) => x.h)))}" y2="${Y(Math.max(...c.slice(18, 33).map((x) => x.h)))}"/>
      <line class="neck nd" x1="${X(52)}" x2="${X(66 - 1)}" y1="${Y(Math.min(...c.slice(52, 64).map((x) => x.l)))}" y2="${Y(Math.min(...c.slice(52, 64).map((x) => x.l)))}"/>
      <line class="trend" x1="${X(2)}" y1="${Y(c[2].h) - 4}" x2="${X(40)}" y2="${Y(c[40].h) + 30}"/>
      ${tag(18, lowA.l, '', true)}${tag(32, lowB.l, 'Double bottom', true)}${tag(52, hiA.h, '', false)}${tag(63, hiB.h, 'Double top', false)}`;
  }
  const rail = full ? `<g class="rail" transform="translate(10 52)">${['M5 21L21 5', 'M4 13h18', 'M13 3v20', 'M5 5h16v16H5z'].map((d, k) => `<g transform="translate(0 ${k * 44})"><rect width="34" height="34" rx="8"/><path d="${d}" transform="translate(4 4) scale(.85)"/></g>`).join('')}</g>` : '';
  const tfs = full ? `<g class="tfs">${['1m', '5m', '15m', '1h', '4h', '1D', '1W', '1M'].map((t, k) => `<g transform="translate(${L + k * 44} 8)"><rect width="38" height="24" rx="6" class="${t === '1h' ? 'on' : ''}"/><text x="19" y="16" text-anchor="middle">${t}</text></g>`).join('')}<g transform="translate(${w - R - 190} 8)" class="legend"><circle cx="6" cy="12" r="3.5" class="l-sma"/><text x="14" y="16">SMA 20</text><circle cx="68" cy="12" r="3.5" class="l-ema"/><text x="76" y="16">EMA 50</text><circle cx="130" cy="12" r="3.5" class="l-bb"/><text x="138" y="16">BB</text></g></g>` : '';
  return `<svg class="tlh-chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid meet" aria-hidden="true" focusable="false">${g}${bb}${vols}${candles}${full ? `<path class="ln l-sma" pathLength="1" d="${line(s20)}"/><path class="ln l-ema" pathLength="1" d="${line(e50)}"/>` : ''}${extra}${rail}${tfs}</svg>`;
}

const spark = (arr, up) => {
  const a = (arr || []).map(Number).filter(Number.isFinite); if (a.length < 3) return '';
  const lo = Math.min(...a), hi = Math.max(...a), W = 120, H = 34, d = a.map((v, i) => `${i ? 'L' : 'M'}${(i / (a.length - 1) * W).toFixed(1)} ${(H - 3 - ((v - lo) / (hi - lo || 1)) * (H - 6)).toFixed(1)}`).join(' ');
  return `<svg class="spark ${up ? 'u' : 'd'}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true" focusable="false"><path d="${d}"/></svg>`;
};

// ------------------------------------------------------------------ static markup
const SPRITE = `<svg width="0" height="0" style="position:absolute" aria-hidden="true" focusable="false"><defs>
  <linearGradient id="tlh-g-brand" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#C4B5FD"/><stop offset="1" stop-color="#7C5CE0"/></linearGradient>
  <symbol id="tlh-i-globe" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.2 3 14.8 0 18M12 3c-3 3.2-3 14.8 0 18"/></symbol>
  <symbol id="tlh-i-candle" viewBox="0 0 24 24"><path d="M7 3v4M7 17v4M17 2v4M17 15v5"/><rect x="5" y="7" width="4" height="10" rx="1"/><rect x="15" y="6" width="4" height="9" rx="1"/></symbol>
  <symbol id="tlh-i-doc" viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/></symbol>
  <symbol id="tlh-i-shield" viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/></symbol>
  <symbol id="tlh-i-book" viewBox="0 0 24 24"><path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z"/><path d="M5 17a3 3 0 0 1 3-3h11M9 8h6"/></symbol>
  <symbol id="tlh-i-bars" viewBox="0 0 24 24"><path d="M5 20V11M11 20V4M17 20v-7M3 20h18"/></symbol>
  <symbol id="tlh-i-spark" viewBox="0 0 24 24"><path d="M11 3l1.9 5.4L18.5 10l-5.6 1.7L11 17l-1.9-5.3L3.5 10l5.6-1.6z"/><path d="M19 15l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z"/></symbol>
  <symbol id="tlh-i-bell" viewBox="0 0 24 24"><path d="M6 16v-5a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 21h4"/></symbol>
  <symbol id="tlh-i-check" viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7"/></symbol>
  <symbol id="tlh-i-arrow" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></symbol>
  <symbol id="tlh-i-menu" viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16"/></symbol>
  <symbol id="tlh-i-x" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></symbol>
  <symbol id="tlh-i-up" viewBox="0 0 24 24"><path d="M4 17l6-6 4 4 6-8M15 7h5v5"/></symbol>
  <symbol id="tlh-i-down" viewBox="0 0 24 24"><path d="M4 7l6 6 4-4 6 8M15 17h5v-5"/></symbol>
</defs></svg>`;

const LOGO = (s = 34) => `<svg class="tlh-logo-mark" width="${s}" height="${s}" viewBox="0 0 40 40" aria-hidden="true" focusable="false"><circle cx="18" cy="18" r="13" fill="rgba(167,139,250,.08)" stroke="url(#tlh-g-brand)" stroke-width="2.6"/><path d="M28 28l8 8" stroke="url(#tlh-g-brand)" stroke-width="3.4" stroke-linecap="round"/><g stroke-linecap="round"><path d="M12.5 12v14" stroke="#00E676" stroke-width="1.4"/><rect x="10.5" y="15" width="4" height="7" rx="1" fill="#00E676"/><path d="M18 9v16" stroke="#FF4057" stroke-width="1.4"/><rect x="16" y="12" width="4" height="9" rx="1" fill="#FF4057"/><path d="M23.5 11v12" stroke="#00E676" stroke-width="1.4"/><rect x="21.5" y="13" width="4" height="7" rx="1" fill="#00E676"/></g></svg>`;

const NAV = [['top', 'Home'], ['tlh-markets', 'Markets'], ['tlh-features', 'Features'], ['tlh-research', 'Research'], ['tlh-paper', 'Paper Trading'], ['tlh-why', 'About']];
const navLinks = (cls) => NAV.map(([id, label]) => `<a class="${cls}" href="#/welcome" data-scroll="${id}">${label}</a>`).join('');

const beast = (kind) => {
  const bull = kind === 'bull';
  const base = bull ? 'bull-run' : 'bear-run', w = bull ? 539 : 1200, h = bull ? 360 : 675;
  return `<figure class="tlh-beast tlh-${kind}"><picture><source type="image/webp" srcset="/static/assets/home/${base}.webp"><img src="/static/assets/home/${base}.jpg" width="${w}" height="${h}" fetchpriority="high" decoding="async"
    alt="${bull ? 'A glowing green digital bull in mid-stride in front of a rising green financial chart' : 'A glowing red digital bear standing in front of a descending red financial chart'}"></picture>
    <figcaption class="tlh-chip ${bull ? 'g' : 'r'}"><span class="dot" aria-hidden="true"></span>${bull ? 'BULLISH MOMENTUM' : 'BEARISH MOMENTUM'}</figcaption></figure>`;
};

const MOM = {
  bull: ['Capture the Momentum.', 'Explore rising trends, identify market opportunities, and understand bullish price action with powerful market analysis tools.'],
  bear: ['Navigate the Downtrend.', 'Understand market weakness, analyze bearish patterns, and evaluate downside risk with structured market intelligence.'],
};

const FEATURES = [
  ['globe', 'Multi-Market Intelligence', 'Track Indian stocks, US equities and cryptocurrencies in separate market environments.'],
  ['candle', 'Advanced Chart Analysis', 'Candlesticks, SMA/EMA, Bollinger Bands, drawing tools, comparisons and pattern detection.'],
  ['doc', 'Company Research', 'Financials, ratios, price history, peers, governance background and evidence-backed risks for NSE/BSE companies.'],
  ['shield', 'Paper Trading', 'Practise with simulated trades: separate market wallets, market, limit and stop-loss orders, and position protection.'],
  ['book', 'Trading Journal', 'Organise planned, active and completed trades and compare the plan with the outcome.'],
  ['spark', 'AI Trading Assistant', 'Optional AI explanations, chart reviews and performance reviews powered by Google Gemini.'],
  ['bell', 'Watchlists and Alerts', 'Follow instruments and set price alerts that the server evaluates for you.'],
];

const WHY = ['Three distinct market environments', 'Structured financial research', 'Advanced chart analysis', 'Simulated trading workflows', 'Trading journal', 'Optional AI assistance', 'Evidence-based risk information'];

function pageHtml() {
  const year = new Date().getFullYear();
  return `${SPRITE}
<a class="tlh-skip" href="#/welcome" data-scroll="tlh-main">Skip to main content</a>
<header class="tlh-nav" id="tlh-nav"><div class="tlh-wrap tlh-nav-in">
  <a class="tlh-logo" href="#/welcome" data-scroll="top" aria-label="TradeLens home">${LOGO()}<span>TradeLens</span></a>
  <nav class="tlh-links" aria-label="Primary">${navLinks('tlh-link')}</nav>
  <div class="tlh-nav-cta"><a class="tlh-btn tlh-btn-ghost tlh-btn-sm" href="#/login">Log In</a><a class="tlh-btn tlh-btn-primary tlh-btn-sm" href="#/register">Get Started</a></div>
  <button class="tlh-burger" id="tlh-burger" type="button" aria-expanded="false" aria-controls="tlh-mobile" aria-label="Open menu">${I('menu', 'm-open')}${I('x', 'm-close')}</button>
</div>
<div class="tlh-mobile" id="tlh-mobile" hidden><nav aria-label="Mobile primary">${navLinks('tlh-mlink')}</nav>
  <div class="tlh-mobile-cta"><a class="tlh-btn tlh-btn-ghost" href="#/login">Log In</a><a class="tlh-btn tlh-btn-primary" href="#/register">Get Started</a></div></div>
</header>

<main id="tlh-main" tabindex="-1">
<!-- 2. HERO -->
<section class="tlh-hero" id="top" aria-labelledby="tlh-h1">
  <div class="tlh-hero-bg" aria-hidden="true"><span class="glow g"></span><span class="glow r"></span><span class="glow p"></span><span class="gridlines"></span>
    ${[[5, 30, 44, 1], [11, 46, 30, 0], [15, 20, 36, 1], [85, 24, 40, 0], [90, 44, 28, 1], [95, 22, 46, 0]].map(([x, y, h, u], k) => `<span class="fc ${u ? 'u' : 'd'}" style="left:${x}%;top:${y}%;height:${h}px;animation-delay:${-k * 1.3}s"></span>`).join('')}</div>
  <div class="tlh-wrap tlh-hero-copy">
    <p class="tlh-badge tlh-rv"><span class="dot"></span>MARKET INTELLIGENCE. REDEFINED.</p>
    <h1 id="tlh-h1" class="tlh-rv">See Beyond the Market.<br><span class="grad">Trade With Clarity.</span></h1>
    <p class="tlh-lead tlh-rv">Explore global markets, uncover financial insights, analyze price movements, and sharpen your trading decisions with TradeLens — your intelligent market research and paper-trading platform.</p>
    <div class="tlh-cta-row tlh-rv"><a class="tlh-btn tlh-btn-primary tlh-btn-lg" href="#/welcome" data-scroll="tlh-features">Explore TradeLens ${I('arrow')}</a><a class="tlh-btn tlh-btn-outline tlh-btn-lg" href="#/welcome" data-scroll="tlh-markets">Explore the Markets</a></div>
    <ul class="tlh-proof tlh-rv" aria-label="Product highlights"><li>${I('globe')}Multi-Market Intelligence</li><li>${I('spark')}AI-Assisted Insights</li><li>${I('shield')}Risk-Aware Paper Trading</li></ul>
  </div>
  <div class="tlh-stage" id="tlh-stage" data-active="bull">
    <span class="tlh-vline" aria-hidden="true"></span>
    <svg class="tlh-stage-lines" viewBox="0 0 1200 400" preserveAspectRatio="none" aria-hidden="true" focusable="false"><path class="l-up" pathLength="1" d="M0 330 L110 300 L190 316 L300 250 L380 268 L500 190 L560 205"/><path class="l-dn" pathLength="1" d="M640 150 L720 176 L790 162 L880 236 L950 214 L1060 300 L1200 340"/></svg>
    ${beast('bull')}
    <div class="tlh-lens" aria-hidden="true">${LOGO(58)}</div>
    ${beast('bear')}
    <div class="tlh-switchbar">
      <div class="tlh-switch" role="tablist" aria-label="Market momentum view">
        <button type="button" role="tab" id="tlh-tab-bull" class="bull" aria-selected="true" aria-controls="tlh-mom">${I('up')}BULL RUN</button>
        <button type="button" role="tab" id="tlh-tab-bear" class="bear" aria-selected="false" aria-controls="tlh-mom" tabindex="-1">${I('down')}BEAR RUN</button>
      </div>
      <div class="tlh-mom" id="tlh-mom" role="tabpanel" aria-live="polite" aria-labelledby="tlh-tab-bull"><strong>${MOM.bull[0]}</strong><span>${MOM.bull[1]}</span></div>
    </div>
  </div>
</section>

<!-- 3. MARKETS -->
<section class="tlh-sec" id="tlh-markets" aria-labelledby="tlh-h-markets" tabindex="-1"><div class="tlh-wrap">
  <header class="tlh-head tlh-rv"><p class="tlh-eyebrow">MARKET OVERVIEW</p><h2 id="tlh-h-markets">Global Markets. One Perspective.</h2><p class="tlh-sub">Follow the markets that matter, all from one intelligent platform.</p></header>
  <div class="tlh-mk-grid tlh-rv" id="tlh-mk" aria-busy="true">
    ${['Indian Market|NSE · BSE|INR', 'US Market|NYSE · Nasdaq|USD', 'Crypto Market|Binance|USDT'].map((g, k) => { const [t, s, c] = g.split('|'); return `<article class="tlh-mk-col" data-col="${['in', 'us', 'cx'][k]}"><header><h3>${t}</h3><span>${s} · ${c}</span></header><div class="tlh-tiles">${'<div class="tlh-tile skel" aria-hidden="true"></div>'.repeat(3)}</div></article>`; }).join('')}
  </div>
  <p class="tlh-mk-note" id="tlh-mk-note" role="status">Loading market snapshot…</p>
</div></section>

<!-- 4. BULL vs BEAR -->
<section class="tlh-sec tlh-vs" id="tlh-vs" aria-labelledby="tlh-h-vs" tabindex="-1"><div class="tlh-wrap">
  <header class="tlh-head tlh-center tlh-rv"><p class="tlh-eyebrow">MARKET SENTIMENT</p><h2 id="tlh-h-vs">Every Market Has Two Sides.</h2><p class="tlh-sub">Understand the momentum. Recognize the reversal. Analyze both perspectives.</p></header>
  <div class="tlh-vs-grid">
    <article class="tlh-panel bull tlh-rv"><div class="tlh-panel-img"><picture><source type="image/webp" srcset="/static/assets/home/bull-run-hd.webp"><img src="/static/assets/home/bull-run-hd.jpg" width="900" height="599" loading="lazy" decoding="async" alt="A glowing green wireframe bull charging past rising green candlestick bars"></picture></div>
      <div class="tlh-panel-body"><p class="tlh-chip g"><span class="dot" aria-hidden="true"></span>BULLISH MOMENTUM</p><h3>Capture the Momentum.</h3><p>${MOM.bull[1]}</p>
        <ul class="tlh-ticks g"><li>${I('check')}Trend direction and market swings on the chart</li><li>${I('check')}Double bottom and inverse head-and-shoulders detection</li><li>${I('check')}Gainers and movers across all three markets</li></ul>
        <svg class="tlh-mini g" viewBox="0 0 240 60" aria-hidden="true" focusable="false"><path class="ln" pathLength="1" d="M2 52 L36 44 L60 48 L96 30 L124 36 L160 16 L190 22 L238 6"/>${[[20, 40, 52, 1], [70, 30, 50, 0], [110, 24, 40, 1], [150, 14, 34, 1], [200, 8, 26, 1]].map(([x, a, b, u]) => `<rect x="${x}" y="${a}" width="6" height="${b - a}" rx="1.5" class="${u ? 'c' : 'c o'}"/>`).join('')}</svg>
        <a class="tlh-btn tlh-btn-bull" href="#/markets">Explore Bullish Markets ${I('arrow')}</a></div></article>
    <div class="tlh-vs-divider" aria-hidden="true"><span>VS</span></div>
    <article class="tlh-panel bear tlh-rv"><div class="tlh-panel-img"><picture><source type="image/webp" srcset="/static/assets/home/bear-run.webp"><img src="/static/assets/home/bear-run.jpg" width="1200" height="675" loading="lazy" decoding="async" alt="A glowing red digital bear standing in front of descending red chart bars"></picture></div>
      <div class="tlh-panel-body"><p class="tlh-chip r"><span class="dot" aria-hidden="true"></span>BEARISH MOMENTUM</p><h3>Navigate the Downtrend.</h3><p>${MOM.bear[1]}</p>
        <ul class="tlh-ticks r"><li>${I('check')}Downtrend and swing-high structure on the chart</li><li>${I('check')}Double top and head-and-shoulders detection</li><li>${I('check')}Losers lists, stop-losses and risk/reward review</li></ul>
        <svg class="tlh-mini r" viewBox="0 0 240 60" aria-hidden="true" focusable="false"><path class="ln" pathLength="1" d="M2 6 L36 14 L60 10 L96 28 L124 22 L160 42 L190 36 L238 54"/>${[[20, 8, 22, 0], [70, 12, 30, 1], [110, 20, 36, 1], [150, 30, 46, 1], [200, 40, 54, 1]].map(([x, a, b]) => `<rect x="${x}" y="${a}" width="6" height="${b - a}" rx="1.5" class="c"/>`).join('')}</svg>
        <a class="tlh-btn tlh-btn-bear" href="#/markets">Explore Bearish Markets ${I('arrow')}</a></div></article>
  </div>
  <p class="tlh-fine tlh-center">The bull and bear are a brand metaphor for rising and falling markets — they do not represent today’s market sentiment.</p>
</div></section>

<!-- 5. FEATURES -->
<section class="tlh-sec" id="tlh-features" aria-labelledby="tlh-h-feat" tabindex="-1"><div class="tlh-wrap">
  <header class="tlh-head tlh-rv"><p class="tlh-eyebrow">PRODUCT</p><h2 id="tlh-h-feat">Everything You Need to Understand the Market.</h2><p class="tlh-sub">From market discovery to performance analysis, TradeLens brings your trading workflow together.</p></header>
  <ul class="tlh-feat-grid">${FEATURES.map(([ic, t, d], k) => `<li class="tlh-feat tlh-rv" style="--d:${(k % 4) * 60}ms"><span class="ico">${I(ic)}</span><h3>${t}</h3><p>${d}</p></li>`).join('')}</ul>
</div></section>

<!-- 6. CHART ANALYSIS -->
<section class="tlh-sec tlh-alt" id="tlh-analysis" aria-labelledby="tlh-h-an" tabindex="-1"><div class="tlh-wrap tlh-split">
  <div class="tlh-copy tlh-rv"><p class="tlh-eyebrow">ADVANCED MARKET ANALYSIS</p><h2 id="tlh-h-an">Read the Charts. Understand the Trends.</h2>
    <p class="tlh-sub">Interactive candlestick, line and area charts across eight timeframes, with the indicators and drawing tools traders expect.</p>
    <ul class="tlh-ticks"><li>${I('check')}SMA 20/50, EMA 20/50 and Bollinger Bands, with volume and an OHLCV legend</li><li>${I('check')}Trend line, horizontal line, vertical line and box drawing tools</li><li>${I('check')}Instrument comparison on a percentage-performance basis</li><li>${I('check')}Trend direction, swing points, double top / double bottom and head-and-shoulders detection</li></ul>
    <p class="tlh-fine">Pattern detection describes past price structure. It does not predict future prices.</p>
    <a class="tlh-btn tlh-btn-primary" href="#/analysis">Explore Market Analysis ${I('arrow')}</a></div>
  <figure class="tlh-mock tlh-rv" aria-label="Illustrative candlestick chart with indicators and pattern markers">
    <div class="tlh-mock-bar"><span class="tlh-tag-demo">ILLUSTRATIVE PREVIEW · SAMPLE DATA</span></div>${chartSvg()}
    <figcaption class="tlh-fine">Sample data drawn for illustration — not a real instrument and not a forecast.</figcaption></figure>
</div></section>

<!-- 7. RESEARCH -->
<section class="tlh-sec" id="tlh-research" aria-labelledby="tlh-h-rs" tabindex="-1"><div class="tlh-wrap tlh-split rev">
  <figure class="tlh-mock tlh-rv" aria-label="Illustrative company research dashboard preview">
    <div class="tlh-mock-bar"><span class="tlh-tag-demo">ILLUSTRATIVE PREVIEW · SAMPLE COMPANY</span></div>
    <div class="tlh-rs" aria-hidden="true">
      <div class="tlh-rs-tabs">${['Overview & report', 'Statements', 'Analysis', 'Price history', 'Peers', 'Background', 'Filings & news', 'Risks'].map((t, k) => `<span class="${k === 1 ? 'on' : ''}">${t}</span>`).join('')}</div>
      <div class="tlh-rs-body">
        <div class="tlh-rs-card"><h4>Sample Co. Ltd <small>NSE · illustrative</small></h4><div class="tlh-bars">${[46, 54, 61, 72, 85].map((v, k) => `<span style="--h:${v}%"><b>FY${21 + k}</b></span>`).join('')}</div><p class="cap">Revenue trend · sample values</p></div>
        <div class="tlh-rs-card"><h4>Statements</h4><div class="tlh-seg"><span class="on">Income</span><span>Balance sheet</span><span>Cash flow</span></div><div class="tlh-rows"><i></i><i></i><i></i><i></i></div></div>
        <div class="tlh-rs-card"><h4>Ratio analysis</h4><dl><div><dt>P/E</dt><dd>—</dd></div><div><dt>ROE</dt><dd>—</dd></div><div><dt>Debt / equity</dt><dd>—</dd></div><div><dt>Net margin</dt><dd>—</dd></div></dl><p class="cap">Formulas and limitations shown in-app; “N/M” where a ratio is not meaningful.</p></div>
        <div class="tlh-rs-card"><h4>Peer comparison</h4><div class="tlh-peers">${[88, 64, 52].map((v, k) => `<span><em>${['Sample Co.', 'Peer A', 'Peer B'][k]}</em><b style="--w:${v}%"></b></span>`).join('')}</div></div>
        <div class="tlh-rs-card wide"><h4>Evidence-backed risk checklist</h4><ul class="tlh-risk"><li><span class="ok"></span>Checks list the evidence they are based on</li><li><span class="warn"></span>Items to investigate are flagged separately</li><li><span class="ok"></span>Saved research reports can be revisited</li></ul></div>
      </div></div>
    <figcaption class="tlh-fine">Layout preview only. Real figures are loaded in the app for NSE/BSE companies.</figcaption></figure>
  <div class="tlh-copy tlh-rv"><p class="tlh-eyebrow">COMPANY RESEARCH</p><h2 id="tlh-h-rs">Look Deeper Than the Price.</h2>
    <p class="tlh-sub">Make company research more structured with financial statements, valuation ratios, business information, peer comparisons, and evidence-backed risk analysis.</p>
    <ul class="tlh-ticks"><li>${I('check')}Income statement, balance sheet and cash flow — annual or quarterly, with CSV export</li><li>${I('check')}Ratio analysis with formulas and stated limitations</li><li>${I('check')}Price history, peer comparison, business background and governance information</li><li>${I('check')}Filings and news, and saved research reports with optional AI narration</li></ul>
    <p class="tlh-fine">Company research currently covers NSE/BSE-listed companies.</p>
    <a class="tlh-btn tlh-btn-primary" href="#/india/research">Explore Company Research ${I('arrow')}</a></div>
</div></section>

<!-- 8. PAPER TRADING -->
<section class="tlh-sec tlh-alt" id="tlh-paper" aria-labelledby="tlh-h-pt" tabindex="-1"><div class="tlh-wrap">
  <header class="tlh-head tlh-center tlh-rv"><p class="tlh-eyebrow">PAPER TRADING · SIMULATED</p><h2 id="tlh-h-pt">Practice Your Strategy. Before You Risk Your Capital.</h2><p class="tlh-sub">Build confidence through simulated trading, position management, and structured execution.</p></header>
  <div class="tlh-wallets tlh-rv" aria-label="Separate paper-trading environments"><span><b>₹ INR</b>Indian stocks</span><span><b>$ USD</b>US stocks</span><span><b>USDT</b>Crypto</span></div>
  <figure class="tlh-mock tlh-term tlh-rv" aria-label="Illustrative paper-trading terminal preview">
    <div class="tlh-mock-bar"><span class="tlh-tag-sim">PAPER TRADING · SIMULATED — NO REAL MONEY</span><span class="tlh-tag-demo">ILLUSTRATIVE PREVIEW · SAMPLE DATA</span></div>
    <div class="tlh-term-grid" aria-hidden="true">
      <div class="tlh-term-chart">${chartSvg({ seed: 11, n: 52, w: 640, h: 300, full: false })}</div>
      <aside class="tlh-ticket"><div class="seg two"><span class="buy on">Buy</span><span class="sell">Sell</span></div>
        <label>Order type</label><div class="seg three"><span class="on">Market</span><span>Limit</span><span>Stop-loss</span></div>
        <label>Quantity</label><div class="field">10</div>
        <div class="two-f"><div><label>Stop-loss</label><div class="field">Optional</div></div><div><label>Take-profit</label><div class="field">Optional</div></div></div>
        <div class="bal"><span>Simulated balance</span><b>Sample wallet</b></div><div class="go">Place simulated order</div></aside>
      <div class="tlh-pos"><table><thead><tr><th>Open position</th><th>Side</th><th>Qty</th><th>Protection</th><th class="r">Unrealized P&amp;L</th></tr></thead>
        <tbody><tr><td>SAMPLE-A</td><td><span class="lg">LONG</span></td><td>10</td><td>SL · TP set</td><td class="r up">▲ +2.1%</td></tr><tr><td>SAMPLE-B</td><td><span class="sh">SHORT</span></td><td>4</td><td>SL set</td><td class="r dn">▼ −0.6%</td></tr></tbody></table></div>
    </div>
    <figcaption class="tlh-fine">Non-interactive illustration. TradeLens does not place real orders and no broker is involved. Market data may be delayed; simulated fills are not exchange executions.</figcaption></figure>
  <ul class="tlh-chips-row tlh-rv"><li>Market, limit and stop-loss orders</li><li>Long and short positions</li><li>Realized and unrealized P&amp;L</li><li>Take-profit and stop-loss protection</li><li>Portfolio and order history</li></ul>
  <p class="tlh-center"><a class="tlh-btn tlh-btn-primary tlh-btn-lg" href="#/trade">Start Paper Trading ${I('arrow')}</a></p>
</div></section>

<!-- 10. AI -->
<section class="tlh-sec" id="tlh-ai" aria-labelledby="tlh-h-ai" tabindex="-1"><div class="tlh-wrap tlh-split rev">
  <figure class="tlh-mock tlh-chat tlh-rv" aria-label="Illustrative AI assistant conversation">
    <div class="tlh-mock-bar"><span class="tlh-tag-demo">ILLUSTRATIVE SAMPLE DIALOGUE</span></div>
    <div class="tlh-chat-in" aria-hidden="true"><div class="u">Review my recent trading performance.</div>
      <div class="a"><span class="who">${I('spark')}TradeLens AI</span>Your journal shows patterns in your winning and losing trades. Review your risk/reward consistency and strategy performance to identify areas for improvement.</div></div>
    <figcaption class="tlh-fine">Sample text, not an actual user result. AI explains figures that TradeLens computes; it does not predict prices or recommend trades.</figcaption></figure>
  <div class="tlh-copy tlh-rv"><p class="tlh-eyebrow">AI-POWERED INTELLIGENCE</p><h2 id="tlh-h-ai">More Insight. Less Guesswork.</h2>
    <p class="tlh-sub">Use AI-assisted explanations to better understand market analysis, research reports, and your trading performance.</p>
    <ul class="tlh-ticks"><li>${I('check')}AI assistant chat, with optional chart-image upload</li><li>${I('check')}Individual trade reviews</li><li>${I('check')}Weekly and monthly performance reviews</li><li>${I('check')}Chart analysis and optional research-report narration</li></ul>
    <p class="tlh-note">${I('shield')}<span><b>Optional.</b> AI is powered by Google Gemini and works only after an administrator adds an API key. Without it, the rest of TradeLens works as normal.</span></p>
    <a class="tlh-btn tlh-btn-primary" href="#/ai">Explore AI Insights ${I('arrow')}</a></div>
</div></section>

<!-- 11. WHY -->
<section class="tlh-sec" id="tlh-why" aria-labelledby="tlh-h-why" tabindex="-1"><div class="tlh-wrap tlh-split">
  <div class="tlh-copy tlh-rv"><p class="tlh-eyebrow">WHY TRADELENS</p><h2 id="tlh-h-why">Built for a More Disciplined Market Experience.</h2>
    <p class="tlh-sub">TradeLens is an educational simulator: structured research, honest tools and room to practise — with virtual money only.</p>
    <ul class="tlh-why">${WHY.map((w, k) => `<li style="--d:${k * 40}ms">${I('check')}${w}</li>`).join('')}</ul></div>
  <div class="tlh-lens-art tlh-rv" role="img" aria-label="A circular lens split between the green bull and the red bear, ringed by the three market environments"><span class="disc"><span class="half l"></span><span class="half r"></span></span><span class="ring"></span><span class="mark">${LOGO(72)}</span>
    <span class="orb o1"><b>₹ INR</b>NSE · BSE</span><span class="orb o2"><b>$ USD</b>NYSE · Nasdaq</span><span class="orb o3"><b>USDT</b>Binance</span></div>
</div></section>

<!-- 12. FINAL CTA -->
<section class="tlh-final" aria-labelledby="tlh-h-fin"><div class="tlh-final-bg" aria-hidden="true"><span class="b"></span><span class="r"></span></div>
  <div class="tlh-wrap tlh-center tlh-rv"><h2 id="tlh-h-fin">The Market Never Stops Moving.<br>Your Understanding Shouldn’t Either.</h2>
    <p class="tlh-sub">Discover a smarter way to explore markets, research companies, analyze charts, and practice your trading strategy.</p>
    <div class="tlh-cta-row"><a class="tlh-btn tlh-btn-primary tlh-btn-lg" href="#/register">Get Started With TradeLens ${I('arrow')}</a><a class="tlh-btn tlh-btn-outline tlh-btn-lg" href="#/welcome" data-scroll="tlh-features">Explore Features</a></div></div></section>
</main>

<!-- 13. FOOTER -->
<footer class="tlh-footer"><div class="tlh-wrap">
  <div class="tlh-foot-grid">
    <div class="tlh-foot-brand"><a class="tlh-logo" href="#/welcome" data-scroll="top" aria-label="TradeLens home">${LOGO(30)}<span>TradeLens</span></a><p>See the market from every angle. Market research, chart analysis and paper trading for Indian stocks, US equities and crypto.</p></div>
    <nav aria-label="Platform"><h3>Platform</h3><a href="#/markets">Markets</a><a href="#/analysis">Market Analysis</a><a href="#/india/research">Company Research</a><a href="#/trade">Paper Trading</a><a href="#/portfolio">Portfolio</a></nav>
    <nav aria-label="Resources"><h3>Resources</h3><a href="#/journal">Trading Journal</a><a href="#/ai">AI Insights</a><a href="#/watchlist">Watchlists</a><a href="#/alerts">Alerts</a></nav>
    <nav aria-label="Account"><h3>Account</h3><a href="#/login">Login</a><a href="#/register">Register</a><a href="#/profile">Profile</a></nav>
  </div>
  <section class="tlh-disc" id="tlh-risk" aria-labelledby="tlh-h-risk" tabindex="-1"><h3 id="tlh-h-risk">Risk Disclaimer</h3><p>TradeLens provides market information, company research, analytical tools, and simulated paper trading for educational and informational purposes. Market data may be delayed, incomplete, or unavailable. Nothing on this platform constitutes financial advice or a recommendation to buy or sell financial instruments. Paper trading does not represent actual market execution or guarantee future results.</p></section>
  <div class="tlh-foot-bottom"><span>© ${year} TradeLens</span><a href="#/welcome" data-scroll="tlh-risk">Risk Disclaimer</a></div>
</div></footer>`;
}

// ------------------------------------------------------------------ live market tiles
const tile = (name, sym, price, pctV, cur, extra = {}) => {
  const n = Number(pctV), up = n > 0, dn = n < 0, cls = up ? 'u' : dn ? 'd' : 'f';
  return `<div class="tlh-tile ${cls}"><div class="t-top"><div><b>${esc(name)}</b><span class="t-sym">${esc(sym)}</span></div>${extra.spark || ''}</div>
    <div class="t-px">${esc(fmtPrice(price, cur))}<small>${esc(cur)}</small></div>
    <div class="t-chg"><span class="arr" aria-hidden="true">${up ? '▲' : dn ? '▼' : '■'}</span>${esc(fmtPct(pctV))}<span class="sr">${up ? ' up' : dn ? ' down' : ' unchanged'}</span>${extra.delayed ? '<em class="t-delay" title="Yahoo Finance data can be delayed by about 15 minutes">Delayed</em>' : ''}</div></div>`;
};
const unavailable = (what) => `<div class="tlh-tile na"><b>Market data temporarily unavailable</b><span>${esc(what)} could not be loaded right now. <button type="button" class="tlh-retry" data-retry>Try again</button></span></div>`;

function drawSnapshot(root, data) {
  const cols = { in: qs('[data-col=in] .tlh-tiles', root), us: qs('[data-col=us] .tlh-tiles', root), cx: qs('[data-col=cx] .tlh-tiles', root) };
  const ok = (i) => i.price != null && !i.error;
  const idx = (data.indices || []);
  if (!idx.some(ok) && !(data.crypto || []).length) return drawSnapshotError(root);   // total outage: say so instead of showing a 'refreshed' note
  const draw = (col, items, what, map) => { cols[col].innerHTML = items.length ? items.map(map).join('') : unavailable(what); };
  const mapIdx = (i) => tile(i.name?.toUpperCase().replace('NASDAQ COMPOSITE', 'NASDAQ'), i.symbol.replace(/\.US$/, ''), i.price, i.changePercent, i.currency, { spark: spark(i.spark, Number(i.changePercent) >= 0), delayed: i.isDelayed });
  draw('in', idx.filter((i) => i.region === 'IN' && ok(i)), 'Indian indices', mapIdx);
  draw('us', idx.filter((i) => i.region === 'US' && ok(i)), 'US indices', mapIdx);
  draw('cx', data.crypto || [], 'Crypto prices', (c) => tile(c.display, 'Binance 24h', c.price, c.changePercent, 'USDT'));
  const t = data.asOf ? new Date(data.asOf).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : '';
  const anyDelayed = idx.some((i) => i.isDelayed && ok(i));
  qs('#tlh-mk-note', root).textContent = `Snapshot refreshed ${t}. Index data is from Yahoo Finance and may be delayed (about 15 minutes)${anyDelayed ? ' — tiles marked “Delayed” are delayed' : ''}; crypto uses Binance’s 24-hour change. Percentages are index/24h changes, not recommendations.`;
  qs('#tlh-mk', root).setAttribute('aria-busy', 'false');
}
function drawSnapshotError(root) {
  ['in', 'us', 'cx'].forEach((k) => { qs(`[data-col=${k}] .tlh-tiles`, root).innerHTML = unavailable('The market snapshot'); });
  qs('#tlh-mk-note', root).textContent = 'Market data temporarily unavailable. TradeLens never shows placeholder prices as live data.';
  qs('#tlh-mk', root).setAttribute('aria-busy', 'false');
}

// ------------------------------------------------------------------ view
export function registerHomeRoutes(route) {
  route('/welcome', { title: 'Welcome', fullTitle: 'TradeLens — Intelligent Market Analysis, Research & Paper Trading', public: true, view: ({ el }) => {
    window.scrollTo(0, 0);
    el.innerHTML = `<div class="tlh">${pageHtml()}</div>`;
    const root = qs('.tlh', el); const cleanups = [];
    const ac = new AbortController(); cleanups.push(() => ac.abort());
    const listen = (t, ev, fn, o) => { t.addEventListener(ev, fn, o); cleanups.push(() => t.removeEventListener(ev, fn, o)); };

    // sticky header state
    const nav = qs('#tlh-nav', root); const onScroll = () => nav.classList.toggle('scrolled', window.scrollY > 12);
    onScroll(); listen(window, 'scroll', onScroll, { passive: true });

    // mobile menu
    const burger = qs('#tlh-burger', root), mob = qs('#tlh-mobile', root);
    const setMenu = (open, focusBack) => { mob.hidden = !open; burger.setAttribute('aria-expanded', String(open)); burger.setAttribute('aria-label', open ? 'Close menu' : 'Open menu'); nav.classList.toggle('open', open); if (!open && focusBack) burger.focus(); };
    listen(burger, 'click', () => setMenu(mob.hidden));
    listen(root, 'keydown', (e) => { if (e.key === 'Escape' && !mob.hidden) setMenu(false, true); });
    listen(window, 'resize', () => { if (window.innerWidth > 900 && !mob.hidden) setMenu(false); });

    // in-page anchors (hash is owned by the router, so anchors scroll via JS instead of changing location.hash)
    listen(root, 'click', (e) => {
      const a = e.target.closest('[data-scroll]'); if (!a) return;
      e.preventDefault(); setMenu(false);
      const id = a.dataset.scroll, target = id === 'top' ? root : qs('#' + id, root); if (!target) return;
      const y = id === 'top' ? 0 : target.getBoundingClientRect().top + window.scrollY - 64;
      window.scrollTo({ top: y, behavior: reduceMotion() ? 'auto' : 'smooth' });
      if (target.tabIndex === -1) target.focus({ preventScroll: true });
    });

    // bull / bear switch (roving tabindex, arrow keys; both states readable without animation)
    const stage = qs('#tlh-stage', root), mom = qs('#tlh-mom', root), tabs = qsa('[role=tab]', stage);
    const pick = (kind, focus) => {
      stage.dataset.active = kind; stage.dataset.touched = '1';
      tabs.forEach((t) => { const on = t.classList.contains(kind); t.setAttribute('aria-selected', String(on)); t.tabIndex = on ? 0 : -1; if (on && focus) t.focus(); });
      mom.setAttribute('aria-labelledby', 'tlh-tab-' + kind); mom.className = 'tlh-mom ' + kind;
      mom.innerHTML = `<strong>${MOM[kind][0]}</strong><span>${MOM[kind][1]}</span>`;
    };
    tabs.forEach((t) => { listen(t, 'click', () => pick(t.classList.contains('bull') ? 'bull' : 'bear')); listen(t, 'keydown', (e) => { if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) { e.preventDefault(); pick(e.key === 'ArrowLeft' || e.key === 'Home' ? 'bull' : 'bear', true); } }); });

    // scroll reveals
    root.classList.add('tlh-js');
    if ('IntersectionObserver' in window && !reduceMotion()) {
      const io = new IntersectionObserver((es) => es.forEach((en) => { if (en.isIntersecting) { en.target.classList.add('in'); io.unobserve(en.target); } }), { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
      qsa('.tlh-rv, .tlh-mock', root).forEach((n) => io.observe(n)); cleanups.push(() => io.disconnect());
      // highlight the nav link of the section in view
      const links = qsa('.tlh-link', root); const secs = ['tlh-markets', 'tlh-features', 'tlh-research', 'tlh-paper', 'tlh-why'].map((id) => qs('#' + id, root));
      const io2 = new IntersectionObserver((es) => es.forEach((en) => { const id = en.target.id; links.forEach((l) => { if (l.dataset.scroll === id) { if (en.isIntersecting) l.setAttribute('aria-current', 'true'); else l.removeAttribute('aria-current'); } }); }), { rootMargin: '-45% 0px -50% 0px' });
      secs.forEach((s) => s && io2.observe(s)); cleanups.push(() => io2.disconnect());
    } else qsa('.tlh-rv, .tlh-mock', root).forEach((n) => n.classList.add('in'));

    // market snapshot
    const load = async () => {
      try { drawSnapshot(root, await api.get('/public/market-snapshot', { silent: true, signal: ac.signal })); }
      catch (e) { if (e?.name !== 'AbortError') drawSnapshotError(root); }
    };
    listen(root, 'click', (e) => { if (e.target.closest('[data-retry]')) { qs('#tlh-mk', root).setAttribute('aria-busy', 'true'); qs('#tlh-mk-note', root).textContent = 'Loading market snapshot…'; load(); } });
    load();

    return () => { cleanups.forEach((f) => { try { f(); } catch { /* ignore */ } }); };
  } });
}
