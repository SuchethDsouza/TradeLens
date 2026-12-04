// TradeLens SPA bootstrap: navigation, route guards, command palette, notifications, market-status chips.
import { api, events } from './api.js';
import { state, loadMe, logout, toggleTheme, isAdmin, applyTheme } from './auth.js';
import { route, resolve, hooks, go, parseHash } from './router.js';
import { html, raw, render, qs, qsa, on, esc, toast, debounce } from './ui.js';
import { registerAccountRoutes } from './account.js';
import { registerMarketRoutes } from './market.js';
import { registerTradingRoutes } from './trading.js';
import { registerPortfolioRoutes } from './portfolio.js';
import { registerWatchlistRoutes } from './watchlist.js';
import { registerAlertRoutes } from './alerts.js';
import { registerJournalRoutes } from './journal.js';
import { registerAIRoutes } from './ai.js';
import { registerAdminConsoleRoutes } from './admin-console.js';
import { registerResearchRoutes } from './research/index.js';
import { registerNotificationRoutes } from './notifications.js';
import { registerAuthRoutes } from './auth-pages.js';
import { registerHomeRoutes } from './home.js';
import { maybeStartTour, startTour } from './tour.js';
import { initNav, syncNav } from './nav.js';
import { MARKETS, MARKET_NAV, COMMON_NAV, ACCOUNT_NAV, COMMON, legacyRoutes, hooks as ctxHooks, mpath, symPath } from './market-context.js';

// Sidebar structure lives in market-context.js (shared with the command palette); nav.js draws it.
ctxHooks.primary = () => state.user?.profile?.primaryMarket;
const ADMIN_PAGES = [['/admin/dashboard', 'Admin Console']];
const pill = () => qs('#ctx-pill');
function drawContext(market) {
  document.body.dataset.market = market || COMMON;
  const p = pill(); if (!p) return;
  if (!market) { p.hidden = true; return; }
  const m = MARKETS[market]; p.hidden = false; p.dataset.market = market;
  p.innerHTML = `<span class="dot"></span><span>${m.label}</span><span class="ctx-cur hide-mobile">· ${m.currency}</span>`;
}

// ---- route guards: server enforces access; these only steer the UI
hooks.guard = (r, path) => {
  const u = state.user;
  if (r?.public) { if (u && !u.mustChangePassword && path !== '/reset-password') return u.role === 'admin' ? '/admin/dashboard' : '/dashboard'; return null; }
  if (!u) return '/login';
  if (u.mustChangePassword && path !== '/change-password') return '/change-password';
  if (!u.mustChangePassword && u.role !== 'admin' && !u.profile.onboardingCompleted && path !== '/onboarding') return '/onboarding';   // administrators skip trader onboarding
  if (r?.admin && !isAdmin()) return '/dashboard';
  return null;
};
hooks.afterRender = (r, path) => {
  const authed = !!state.user && !r?.public && !r?.bare;
  qs('#shell').hidden = !authed; qs('#public').hidden = authed;
  document.body.dataset.shell = authed && path.startsWith('/admin') ? 'admin' : '';   // the Admin Console draws its own sidebar and top bar
  if (authed) { syncNav(path, r?.market, isAdmin()); drawContext(r?.market); qs('#user-name').textContent = state.user.fullName; qs('#user-avatar').textContent = (state.user.fullName || '?').trim().split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() || '').join('') || '?'; qs('#user-role').textContent = isAdmin() ? 'Administrator' : 'Paper trader'; qs('#sidebar-scrim').hidden = true; qs('#sidebar').classList.remove('open'); qs('#menu-btn').setAttribute('aria-expanded', 'false'); }
  document.title = r?.fullTitle || `${r?.title ? r.title + ' · ' : ''}TradeLens`;
  if (authed && !path.startsWith('/admin')) maybeStartTour(path);
};

[registerHomeRoutes, registerAuthRoutes, registerAccountRoutes, registerMarketRoutes, registerTradingRoutes, registerPortfolioRoutes, registerWatchlistRoutes, registerAlertRoutes,
  registerJournalRoutes, registerAIRoutes, registerAdminConsoleRoutes, registerResearchRoutes, registerNotificationRoutes].forEach((f) => f(route));
legacyRoutes(route);   // pre-redesign URLs (#/portfolio, #/analysis/BTCUSDT …) redirect into the right market
route('/', { title: 'Dashboard', view: async () => go(isAdmin() ? '/admin/dashboard' : '/dashboard') });

// ---- topbar
initNav();
qs('#logout-btn').addEventListener('click', async () => { await logout(); stopBackground(); go('/login'); });
qs('#theme-btn').addEventListener('click', async () => { await toggleTheme(); window.dispatchEvent(new Event('tl:theme')); });
qs('#menu-btn').addEventListener('click', () => { const s = qs('#sidebar'); const open = s.classList.toggle('open'); qs('#menu-btn').setAttribute('aria-expanded', String(open)); qs('#sidebar-scrim').hidden = !open; });
qs('#sidebar-scrim').addEventListener('click', () => { qs('#sidebar').classList.remove('open'); qs('#menu-btn').setAttribute('aria-expanded', 'false'); qs('#sidebar-scrim').hidden = true; });
events.addEventListener('auth:expired', () => { if (state.user) { state.user = null; stopBackground(); toast('Your session expired. Please log in again.', 'warn'); go('/login'); } });
events.addEventListener('auth:password-change', () => {
  if (!state.user) return;
  state.user.mustChangePassword = true; stopBackground();
  if (parseHash().path !== '/change-password') go('/change-password'); // never re-render the form the user is typing in
});

// ---- command palette (Ctrl/Cmd+K): jump to pages or open an instrument
const palette = qs('#palette'); let pItems = [], pIdx = 0;
function openPalette() {
  if (!state.user) return;
  palette.hidden = false;
  palette.innerHTML = '<div class="box"><input id="pal-in" placeholder="Type a page name, a stock or a crypto pair…" aria-label="Command palette search" autocomplete="off"><ul role="listbox" id="pal-list"></ul></div>';
  const input = qs('#pal-in'), list = qs('#pal-list'); input.focus();
  const pages = [
    ...COMMON_NAV.map(([href, label]) => ({ label, hint: 'Page', href })),
    ...Object.keys(MARKETS).flatMap((k) => MARKET_NAV[k].map(([sub, label]) => ({ label: `${MARKETS[k].short} · ${label.replace(/^(Indian|Crypto) Market /, '')}`, hint: MARKETS[k].label, href: mpath(k, sub) }))),
    ...ACCOUNT_NAV.map(([href, label]) => ({ label, hint: 'Account', href })),
    { label: 'Take the guided tour', hint: 'Help', run: () => startTour() },
    ...(isAdmin() ? ADMIN_PAGES.map(([href, label]) => ({ label, hint: 'Admin', href })) : []),
  ];
  const draw = () => { list.innerHTML = pItems.map((it, i) => `<li role="option" data-i="${i}" aria-selected="${i === pIdx}"><span>${esc(it.label)}</span><span class="muted">${esc(it.hint)}</span></li>`).join('') || '<li class="muted">No results</li>'; };
  const compute = debounce(async () => {
    const q = input.value.trim().toLowerCase();
    pItems = pages.filter((p) => !q || (p.label + ' ' + p.hint).toLowerCase().includes(q)).slice(0, 7);
    if (q.length >= 2) { try { const r = await api.get('/market/search?q=' + encodeURIComponent(q) + '&limit=5'); pItems = pItems.concat(r.results.map((i) => ({ label: i.display, hint: i.market === 'STOCK' ? 'Indian stock' : i.market === 'US' ? 'US stock' : 'Crypto', href: symPath('analysis', i.symbol) }))); } catch { /* offline: pages only */ } }
    pIdx = 0; draw();
  }, 150);
  const choose = (it) => { if (it) { closePalette(); if (it.run) it.run(); else go(it.href); } };
  input.addEventListener('input', compute);
  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { pIdx = Math.min(pItems.length - 1, pIdx + 1); draw(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { pIdx = Math.max(0, pIdx - 1); draw(); e.preventDefault(); }
    else if (e.key === 'Enter') choose(pItems[pIdx]); else if (e.key === 'Escape') closePalette();
  });
  list.addEventListener('click', (e) => { const li = e.target.closest('li[data-i]'); if (li) choose(pItems[Number(li.dataset.i)]); });
  palette.onclick = (e) => { if (e.target === palette) closePalette(); };
  compute();
}
const closePalette = () => { palette.hidden = true; palette.innerHTML = ''; };
qs('#palette-btn').addEventListener('click', openPalette);
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); palette.hidden ? openPalette() : closePalette(); }
  if (e.key === 'Escape' && !palette.hidden) closePalette();
});

// ---- background: market chips, announcements, alert/order notifications (server does the evaluation; this just surfaces it)
let timers = []; const seenOrders = new Map(); let primed = false;
async function chips() {
  try {
    const s = await api.get('/market/status', { silent: true });
    render(qs('#market-chips'), html`<span class="chip" title="${s.stock.hours}"><span class="dot ${s.stock.open ? 'on' : 'off'}"></span>NSE ${s.stock.open ? 'open' : 'closed'}</span><span class="chip" title="${s.us?.hours || ''}"><span class="dot ${s.us?.open ? 'on' : 'off'}"></span>NYSE ${s.us?.open ? 'open' : 'closed'}</span><span class="chip"><span class="dot on"></span>Crypto 24/7</span>`);
  } catch { /* chips are informational */ }
}
async function banners() {
  try { const r = await api.get('/announcements', { silent: true }); render(qs('#notice-banners'), html`${r.items.map((a) => html`<div class="banner ${a.level}" role="status">${a.title ? html`<b>${a.title}</b> — ` : ''}${a.message}</div>`)}`); } catch { /* ignore */ }
}
async function badge() {
  try { const r = await api.get('/notifications/unread-count', { silent: true }); for (const id of ['nav-notif', 'top-notif']) { const b = document.getElementById(id); if (b) { b.textContent = r.unread > 99 ? '99+' : String(r.unread); b.hidden = !r.unread; } } } catch { /* ignore */ }
}
window.addEventListener('tl:notif', badge);
async function poll() {
  badge();
  try {
    const a = await api.get('/alerts/unseen', { silent: true });
    if (a.items.length) { a.items.forEach((x) => toast(`🔔 ${x.symbol} went ${x.direction.toLowerCase()} ${x.targetPrice} (now ${x.triggeredPrice})`, 'warn', 9000)); await api.post('/alerts/ack', {}, { silent: true }); window.dispatchEvent(new Event('tl:alerts')); }
    const o = await api.get('/orders?page_size=15', { silent: true });
    for (const x of o.items) {
      const prev = seenOrders.get(x.id);
      if (primed && prev === 'PENDING' && x.status !== 'PENDING') { toast(`${x.symbol} ${x.orderType.toLowerCase()} order ${x.status.toLowerCase()}${x.executedPrice ? ' at ' + x.executedPrice : ''}`, x.status === 'FILLED' ? 'success' : 'warn', 9000); window.dispatchEvent(new Event('tl:orders')); }
      if (primed && !seenOrders.has(x.id) && x.trigger && x.status === 'FILLED') { toast(x.trigger === 'AUTO_SQOFF' ? `⏰ Intraday auto square-off: ${x.side === 'SELL' ? 'sold' : 'bought back'} ${x.quantity} ${x.symbol} at ${x.executedPrice} (realized ${x.realizedPnl})` : x.trigger === 'MARGIN_CALL' ? `⚠ Margin call: intraday ${x.symbol} position closed at ${x.executedPrice} (realized ${x.realizedPnl})` : `${x.trigger === 'STOP_LOSS' ? '🛑 Stop-loss' : '🎯 Take-profit'} triggered: sold ${x.quantity} ${x.symbol} at ${x.executedPrice} (realized ${x.realizedPnl})`, x.trigger === 'TAKE_PROFIT' ? 'success' : 'warn', 12000); window.dispatchEvent(new Event('tl:orders')); }
      seenOrders.set(x.id, x.status);
    }
    primed = true;
  } catch { /* transient */ }
}
function startBackground() { stopBackground(); if (!state.user || state.user.mustChangePassword) return; /* locked accounts get 403 on every poll */ chips(); banners(); poll(); timers = [setInterval(chips, 60000), setInterval(banners, 300000), setInterval(poll, 20000)]; }
function stopBackground() { timers.forEach(clearInterval); timers = []; primed = false; seenOrders.clear(); }

window.addEventListener('hashchange', () => { if (state.user && !timers.length) startBackground(); });
(async function boot() {
  try { await loadMe(); } catch { /* server unreachable: login page will show the error on submit */ }
  if (!location.hash) location.hash = state.user ? '/dashboard' : '/welcome';   // visitors land on the marketing homepage; Log in / Get started lead to the existing auth pages
  if (state.user && !state.user.mustChangePassword) startBackground();
  await resolve();
})();
window.addEventListener('tl:login', startBackground);
