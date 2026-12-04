// Guided tour for new users (auto-starts once for BEGINNERS after setup; anyone can replay it from the dashboard or Settings).
// It only points at things and, where useful, opens the real page — it never places orders or changes data.
import { state } from './auth.js';
import { go } from './router.js';
import { html, render, qs } from './ui.js';
import { MARKETS, mpath, lastMarket } from './market-context.js';

const KEY = (k) => `tl-tour-${k}:${state.user?.id ?? 'anon'}`;
export const tourPending = () => localStorage.getItem(KEY('start')) === '1';
export const queueTour = () => localStorage.setItem(KEY('start'), '1');
const DEFAULT_SYMBOL = { STOCK: 'RELIANCE.NS', US: 'AAPL.US', CRYPTO: 'BTCUSDT' };

function steps() {
  const m = state.user?.profile?.primaryMarket && MARKETS[state.user.profile.primaryMarket] ? state.user.profile.primaryMarket : lastMarket();
  const M = MARKETS[m];
  return [
    { title: 'Welcome to TradeLens 👋', text: 'This one-minute tour shows where everything is. Everything here uses <b>virtual money</b> — you cannot lose real money and no real orders are ever sent. You can skip any time.' },
    { path: '/dashboard', target: '#nav', place: 'right', title: 'Three markets, one sidebar', text: 'Open <b>Indian Market</b>, <b>US Market</b> or <b>Crypto Market</b> to switch. Each market has its own pages, its own currency and its own virtual wallet, so numbers never get mixed up.' },
    { path: '/dashboard', target: '#d-port', place: 'bottom', title: 'Your virtual wallets', text: 'These are your starting balances. <b>Equity</b> = cash + the value of what you hold. Profit and loss (P&amp;L) updates as prices move.' },
    { path: mpath(m, '/trade/' + DEFAULT_SYMBOL[m]), target: '#tt-chart', place: 'right', title: 'Paper Trading: the chart', text: 'Pick a timeframe at the top (1m is one-minute candles, 1D is daily). Add indicators, draw lines, and watch the price. Start with a longer timeframe — it is calmer.' },
    { path: mpath(m, '/trade/' + DEFAULT_SYMBOL[m]), target: '#op', place: 'left', title: 'Paper Trading: placing an order', text: 'Choose <b>BUY</b> (bet the price rises) or <b>SELL</b>, type a small amount, and press <b>Place order</b>. A <b>stop-loss</b> sells automatically if the price falls to a level you pick, limiting your loss; a <b>take-profit</b> locks in gains. Leave <b>One Click Order</b> off while learning — it skips the confirmation.' },
    { path: mpath(m, '/portfolio'), target: '#p-body', place: 'top', title: 'Portfolio', text: `Everything you hold in the ${M.short} market, what it is worth now, and your profit or loss in ${M.currency}.` },
    { path: mpath(m, '/journal'), target: '#newplan', place: 'bottom', title: 'Trading Journal', text: 'Write down <b>why</b> you take each trade — also for trades on your real broker or exchange. Reviewing your reasons is the fastest way to improve. You can download everything as an <b>Excel</b> file.' },
    { path: mpath(m, '/watchlist'), target: '#w-add', place: 'bottom', title: 'Watchlist & alerts', text: 'Save instruments you follow here, and set <b>price alerts</b> so TradeLens tells you when a price is reached.' },
    { path: mpath(m, '/ai'), target: 'h1', place: 'bottom', title: 'AI ChatBot', text: 'Ask the chatbot to explain an indicator or review your trades. It explains data — it can’t trade and never promises profits.' },
    { path: '/dashboard', title: 'You’re ready 🎉', text: 'Tip: risk only a small part of your virtual capital on each trade (many traders use about 1%). You can replay this tour any time from the Dashboard or Account Settings.' },
  ];
}

let live = null;
export function stopTour() { live?.(); live = null; }

export async function startTour() {
  stopTour();
  const list = steps(); let i = 0, token = 0;
  const root = document.createElement('div'); root.className = 'tour'; root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'false'); root.setAttribute('aria-label', 'Guided tour');
  root.innerHTML = '<div class="tour-spot" hidden></div><div class="tour-card" tabindex="-1"></div>';
  document.body.append(root);
  const spot = qs('.tour-spot', root), card = qs('.tour-card', root);
  const wait = (sel) => new Promise((ok) => { const t0 = Date.now(); const tick = () => { const el = sel && document.querySelector(sel); if (!sel || (el && el.getBoundingClientRect().width > 0) || Date.now() - t0 > 4500) ok(el || null); else setTimeout(tick, 150); }; tick(); });
  const finish = (done = true) => { if (done) localStorage.setItem(KEY('done'), '1'); localStorage.removeItem(KEY('start')); root.remove(); window.removeEventListener('keydown', onKey); window.removeEventListener('resize', place); live = null; };
  live = () => finish(false);
  let target = null;
  function place() {
    const s = list[i];
    if (!target) { spot.hidden = true; card.style.cssText = ''; card.classList.add('center'); return; }
    card.classList.remove('center'); const r = target.getBoundingClientRect(), pad = 6;
    Object.assign(spot.style, { left: r.left - pad + 'px', top: r.top - pad + 'px', width: r.width + 2 * pad + 'px', height: r.height + 2 * pad + 'px' }); spot.hidden = false;
    const cw = Math.min(340, window.innerWidth - 24), ch = card.offsetHeight || 220; let left, top;
    if (window.innerWidth < 760) { left = 12; top = r.bottom + 14 + ch > window.innerHeight ? Math.max(12, r.top - ch - 14) : r.bottom + 14; }
    else if (s.place === 'right') { left = r.right + 16; top = r.top; } else if (s.place === 'left') { left = r.left - cw - 16; top = r.top; } else if (s.place === 'top') { left = r.left; top = r.top - ch - 16; } else { left = r.left; top = r.bottom + 16; }
    left = Math.max(12, Math.min(left, window.innerWidth - cw - 12)); top = Math.max(12, Math.min(top, window.innerHeight - ch - 12));
    Object.assign(card.style, { left: left + 'px', top: top + 'px', width: cw + 'px' });
  }
  async function show(n) {
    const my = ++token; i = n; const s = list[i];
    card.innerHTML = '<p class="muted">Loading…</p>'; spot.hidden = true;
    if (s.path && location.hash.slice(1).split('?')[0] !== s.path) { go(s.path); await new Promise((r) => setTimeout(r, 250)); }
    target = await wait(s.target); if (my !== token || !root.isConnected) return;
    target?.scrollIntoView({ block: 'center', behavior: 'instant' in window ? 'auto' : 'auto' });
    render(card, html`<div class="tour-step">Step ${i + 1} of ${list.length}</div><h3>${s.title}</h3><p class="tour-text"></p>
      <div class="row spread"><button class="btn btn-ghost btn-sm" data-t="skip">${i === list.length - 1 ? '' : 'Skip tour'}</button><div class="row">${i > 0 ? html`<button class="btn btn-ghost btn-sm" data-t="back">Back</button>` : ''}<button class="btn btn-sm" data-t="next">${i === list.length - 1 ? 'Finish' : 'Next'}</button></div></div>`);
    qs('.tour-text', card).innerHTML = s.text;   // static strings written above, no user data
    place(); qs('[data-t="next"]', card)?.focus({ preventScroll: true });
  }
  const onKey = (e) => { if (e.key === 'Escape') finish(); else if (e.key === 'ArrowRight' || e.key === 'Enter' && document.activeElement?.dataset.t !== 'back') { /* Enter on a focused button is handled by the click */ } };
  window.addEventListener('keydown', onKey); window.addEventListener('resize', place);
  card.addEventListener('click', (e) => {
    const b = e.target.closest('[data-t]'); if (!b) return;
    if (b.dataset.t === 'skip') finish(); else if (b.dataset.t === 'back') show(Math.max(0, i - 1)); else if (i >= list.length - 1) finish(); else show(i + 1);
  });
  try { await show(0); } catch { finish(false); }
}

/** Called after each page render: starts the queued tour once, on the dashboard. */
export function maybeStartTour(path) {
  if (path === '/dashboard' && tourPending() && state.user && !state.user.mustChangePassword) { localStorage.removeItem(KEY('start')); setTimeout(() => startTour().catch(() => {}), 900); }
}
