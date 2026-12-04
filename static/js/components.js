// Reusable widgets shared by several pages.
import { api, qstr } from './api.js';
import { html, render, qs, debounce, marketBadge, symLabel, esc, raw } from './ui.js';
import { marketOfSymbol } from './market-context.js';
import { ICONS } from './icons.js';

/** Accessible instrument search box (stocks + crypto). Calls onSelect(instrument). */
export function instrumentSearch(box, { market = '', onSelect, placeholder, label = 'Search instruments', clearOnSelect = false } = {}) {
  // Inside a market environment the search is restricted to that market (server-side filter + client-side guard below).
  placeholder ||= market === 'STOCK' ? 'Search Indian stocks (e.g. RELIANCE, TCS)…' : market === 'US' ? 'Search US stocks (e.g. AAPL, Microsoft)…' : market === 'CRYPTO' ? 'Search crypto pairs (e.g. BTC, ETHUSDT)…' : 'Search stock (e.g. RELIANCE) or crypto (e.g. BTC)…';
  const id = 's' + Math.random().toString(36).slice(2, 8);
  box.classList.add('search');
  box.innerHTML = `<input type="search" id="${id}" role="combobox" aria-expanded="false" aria-controls="${id}-l" aria-label="${esc(label)}" placeholder="${esc(placeholder)}" autocomplete="off"><ul id="${id}-l" role="listbox" hidden></ul>`;
  const input = qs('input', box), list = qs('ul', box); let items = [], idx = -1, mk = market;
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); idx = -1; };
  const paint = () => {
    list.innerHTML = items.map((it, i) => `<li role="option" data-i="${i}" aria-selected="${i === idx}"><span><b>${esc(it.display)}</b> <span class="muted">${esc(it.name === it.display ? '' : it.name)}</span></span>${marketBadge(it.market).s}</li>`).join('')
      || '<li class="muted" role="option" aria-disabled="true">No matches</li>';
    list.hidden = false; input.setAttribute('aria-expanded', 'true');
  };
  const pick = (it) => { close(); if (clearOnSelect) input.value = ''; else input.value = it.display; onSelect?.(it); };
  const run = debounce(async () => {
    const q = input.value.trim(); if (q.length < 1) { close(); return; }
    try {
      const r = await api.get('/market/search' + qstr({ q, market: mk, limit: 8 })); items = r.results; idx = -1; paint();
    } catch (e) { items = []; list.innerHTML = `<li class="muted" role="option" aria-disabled="true">${esc(e.message)}</li>`; list.hidden = false; }
  }, 250);
  input.addEventListener('input', run);
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { idx = Math.min(items.length - 1, idx + 1); paint(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { idx = Math.max(0, idx - 1); paint(); e.preventDefault(); }
    else if (e.key === 'Enter') {
      if (idx >= 0 && items[idx]) { pick(items[idx]); e.preventDefault(); }
      else if (input.value.trim()) { // allow typing an exact symbol the search did not list
        let v = input.value.trim().toUpperCase(); e.preventDefault();
        if (mk === 'US' && !/\.US$/.test(v)) v += '.US'; else if (mk === 'CRYPTO' && !/USDT$/.test(v.replace('/', ''))) v = v.replace('/', '') + 'USDT';   // plain ticker typed inside that market
        if (mk && marketOfSymbol(v) !== mk) { items = []; paint(); return; }   // a symbol from the other market is never accepted here
        pick({ symbol: v, display: v, name: v, market: mk || null });
      }
    } else if (e.key === 'Escape') close();
  });
  list.addEventListener('mousedown', (e) => { const li = e.target.closest('li[data-i]'); if (li) { e.preventDefault(); pick(items[Number(li.dataset.i)]); } });
  input.addEventListener('blur', () => setTimeout(close, 120));
  return { focus: () => input.focus(), set: (v) => { input.value = v; }, setMarket: (m) => { mk = m; } };
}

export function quoteStrip(q, extra = '') {
  const delayed = q.isDelayed || q.marketOpen === false;
  return html`<div class="row" style="gap:18px;align-items:baseline">
    <span style="font-size:26px;font-weight:700" class="mono">${(Number(q.price) < 1 ? Number(q.price).toPrecision(4) : Number(q.price).toLocaleString(q.currency === 'INR' ? 'en-IN' : 'en-US', { maximumFractionDigits: 2 }))}</span>
    <span class="muted">${q.currency}</span>
    <span class="${Number(q.changePercent) >= 0 ? 'pos' : 'neg'}">${q.change != null ? (Number(q.change) > 0 ? '+' : '') + Number(q.change).toFixed(2) : ''} (${q.changePercent != null ? (Number(q.changePercent) > 0 ? '+' : '') + Number(q.changePercent).toFixed(2) + '%' : '—'})</span>
    ${delayed ? html`<span class="badge warn" title="${q.note || 'Not a live price'}">${q.market !== 'CRYPTO' ? 'Last available · market closed/delayed' : 'Delayed'}</span>` : html`<span class="badge pos">Live</span>`}
    <span class="muted" style="font-size:12px">via ${q.source} · as of ${new Date(q.asOf).toLocaleTimeString()}</span>${extra}</div>`;
}

// Icon tile for a page header / stat card, chosen from the title or label (purely decorative; aria-hidden).
const HEAD_ICON = [[/overview|market/i, 'bank'], [/analysis/i, 'analysis'], [/research|report/i, 'research'], [/paper|trading terminal/i, 'gamepad'], [/portfolio/i, 'portfolio'], [/orders?/i, 'orders'],
  [/watch/i, 'watchlist'], [/alert/i, 'alerts'], [/journal/i, 'journal'], [/history/i, 'history'], [/assistant|chat|ai/i, 'ai'], [/notification|announce/i, 'inbox'], [/setting|profile|account/i, 'settings'], [/dashboard/i, 'dashboard']];
// Each icon family gets its own non-purple hue (see .hue-* in theme.css), so the tiles read as a colour-coded set rather than one repeated accent.
const HUE = { bank: 'amber', analysis: 'sky', research: 'teal', gamepad: 'coral', portfolio: 'lime', orders: 'orange', watchlist: 'gold', alerts: 'rose', journal: 'teal', history: 'sky', chart: 'lime', ai: 'cyan', inbox: 'orange', settings: 'slate', dashboard: 'sky' };
const hueFor = (title) => { const hit = HEAD_ICON.find(([re]) => re.test(String(title))); return HUE[hit ? hit[1] : 'dashboard']; };
const iconFor = (title) => { const hit = HEAD_ICON.find(([re]) => re.test(String(title))); return hit ? ICONS[hit[1]] : ICONS.dashboard; };
export const pageHead = (title, sub = '', actions = '') => html`<div class="page-head"><span class="ph-icon hue-${hueFor(title)}" aria-hidden="true">${raw(iconFor(title))}</span><div class="ph-text"><h1>${title}</h1>${sub ? html`<p>${sub}</p>` : ''}</div><div class="row ph-actions">${actions}</div></div>`;

const STAT_ICON = [[/unrealized/i, 'trend', 'cyan'], [/realized|net p/i, 'trophy', 'gold'], [/cash|wallet|equity|value|balance/i, 'wallet', 'sky'], [/win/i, 'trophy', 'green'], [/trades?|orders?|count/i, 'chart', 'orange'], [/loss|drawdown|fee/i, 'trendDown', 'red'], [/profit|return|gain|avg|average|factor/i, 'trend', 'green']];
export const stat = (label, value, sub = '', klass = '') => {
  const hit = STAT_ICON.find(([re]) => re.test(String(label)));
  return html`<div class="card stat ${hit ? 'has-ic tone-' + hit[2] : ''}">${hit ? html`<span class="stat-ic" aria-hidden="true">${raw(ICONS[hit[1]])}</span>` : ''}<div class="stat-body"><div class="label">${label}</div><div class="value ${klass}">${value}</div>${sub ? html`<div class="sub">${sub}</div>` : ''}</div></div>`;
};
export const tabs = (items, active) => html`<div class="tabs" role="tablist">${items.map(([id, label]) => html`<button class="tab" role="tab" data-tab="${id}" aria-selected="${id === active}">${label}</button>`)}</div>`;
export { symLabel };
