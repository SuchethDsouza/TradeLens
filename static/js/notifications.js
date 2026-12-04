// Common pages: Notifications (triggered price alerts + order outcomes) and Announcements (admin notices).
// Built only from endpoints that already exist: /alerts, /orders, /announcements. Nothing is invented.
import { api } from './api.js';
import { html, render, qs, on, section, empty, price, num, when, symLabel, marketBadge } from './ui.js';
import { pageHead, tabs } from './components.js';
import { MARKETS, MARKET_KEYS, symPath } from './market-context.js';
const LV = { info: ['Normal', 'info'], warning: ['High', 'warn'], critical: ['Urgent', 'crit'] };
const CAT = { general: 'General', update: 'Product update', maintenance: 'Maintenance', security: 'Security', trading: 'Trading' };

const ago = (iso) => new Date(iso || 0).getTime();

/** Newest-first feed of things that happened: triggered alerts and settled orders. `market` filters it (optional). */
export async function loadActivity({ market = '', limit = 30 } = {}) {
  const q = market ? '?market=' + market : '';
  const [alerts, orders] = await Promise.all([
    api.get('/alerts' + q),
    api.get('/orders?page_size=30' + (market ? '&market=' + market : '')),
  ]);
  const feed = [];
  for (const a of alerts.items) {
    if (a.status !== 'TRIGGERED' || (market && a.market !== market)) continue;
    feed.push({ kind: 'alert', market: a.market, symbol: a.symbol, at: a.triggeredAt,
      text: `${symLabel(a.symbol)} went ${a.direction === 'ABOVE' ? 'above' : 'below'} ${price(a.targetPrice)} — triggered at ${price(a.triggeredPrice)}` });
  }
  for (const o of orders.items) {
    if (o.status === 'PENDING' || (market && o.market !== market)) continue;
    const verb = o.status === 'FILLED' ? (o.side === 'BUY' ? 'Bought' : 'Sold') : o.status === 'CANCELLED' ? 'Cancelled' : 'Rejected';
    const via = o.trigger === 'STOP_LOSS' ? ' (stop-loss exit)' : o.trigger === 'TAKE_PROFIT' ? ' (take-profit exit)' : o.trigger === 'AUTO_SQOFF' ? ' (intraday auto square-off)' : o.trigger === 'MARGIN_CALL' ? ' (intraday margin call)' : '';
    feed.push({ kind: o.status === 'FILLED' ? 'fill' : 'order', market: o.market, symbol: o.symbol, at: o.executedAt || o.createdAt,
      text: o.status === 'FILLED'
        ? `${verb} ${num(o.quantity, 8)} ${symLabel(o.symbol)} at ${num(o.executedPrice, 8)}${via}${o.realizedPnl && Number(o.realizedPnl) !== 0 ? ` · realized ${o.realizedPnl}` : ''}`
        : `${verb} ${o.side.toLowerCase()} ${o.orderType.toLowerCase()} order for ${symLabel(o.symbol)}${o.note ? ' — ' + o.note : ''}` });
  }
  return feed.sort((a, b) => ago(b.at) - ago(a.at)).slice(0, limit);
}

export const activityRow = (f) => html`<li class="feed-item"><span class="feed-ic ${f.kind}" aria-hidden="true">${f.kind === 'alert' ? '🔔' : f.kind === 'fill' ? '✓' : '•'}</span>
  <div><a href="#${symPath('analysis', f.symbol)}">${f.text}</a><div class="muted" style="font-size:12px">${marketBadge(f.market)} · ${when(f.at)}</div></div></li>`;

function notificationsView({ el }) {
  let tab = '';
  render(el, html`${pageHead('Notifications', 'Messages from the TradeLens team, triggered price alerts and the outcome of your simulated orders.')}<div class="card mb"><div class="card-head"><h2>From the TradeLens team</h2><button class="btn btn-ghost btn-sm" id="n-readall">Mark all as read</button></div><div id="n-admin"></div></div><div id="n-tabs"></div><div class="card"><div id="n-body"></div></div>`);
  const admin = () => section(qs('#n-admin', el), () => api.get('/notifications'), (r) => (r.items.length ? html`<ul class="feed">${r.items.map((n) => html`<li class="feed-item ${n.read ? '' : 'unread'}"><span class="feed-ic ${n.read ? '' : 'alert'}" aria-hidden="true">${n.read ? '✉' : '●'}</span><div><b>${n.title}</b> <span class="badge">${CAT[n.category] || n.category}</span><div>${n.message}</div><div class="muted" style="font-size:12px">${when(n.createdAt)} ${n.read ? '' : html`· <button class="link-btn" data-read="${n.id}">Mark as read</button>`}</div></div></li>`)}</ul>` : empty('No messages yet', 'Messages from the TradeLens team will appear here.')));
  on(el, 'click', '[data-read]', async (_, b) => { try { await api.post(`/notifications/${b.dataset.read}/read`, {}); window.dispatchEvent(new Event('tl:notif')); admin(); } catch { /* ignore */ } });
  qs('#n-readall', el).addEventListener('click', async () => { try { await api.post('/notifications/read-all', {}); window.dispatchEvent(new Event('tl:notif')); admin(); } catch { /* ignore */ } });
  admin();
  const draw = () => {
    render(qs('#n-tabs', el), tabs([['', 'All markets'], ...MARKET_KEYS.map((k) => [k, MARKETS[k].label])], tab));
    section(qs('#n-body', el), () => loadActivity({ market: tab, limit: 50 }),
      (rows) => (rows.length ? html`<ul class="feed">${rows.map(activityRow)}</ul>` : empty('Nothing to show yet', 'Triggered price alerts and filled, cancelled or rejected orders appear here.')));
  };
  draw();
  on(el, 'click', '[data-tab]', (_, b) => { tab = b.dataset.tab; draw(); });
  const r = () => draw(); window.addEventListener('tl:orders', r); window.addEventListener('tl:alerts', r);
  return () => { window.removeEventListener('tl:orders', r); window.removeEventListener('tl:alerts', r); };
}

function announcementsView({ el }) {
  render(el, html`${pageHead('Announcements', 'Notices from the TradeLens administrators.')}<div id="an-body"></div>`);
  section(qs('#an-body', el), () => api.get('/announcements?limit=20'), (r) => (r.items.length
    ? html`<div class="grid">${r.items.map((a) => html`<div class="alert ${(LV[a.level] || LV.info)[1]}" style="margin:0"><span class="badge ${a.level === 'warning' ? 'warn' : a.level === 'critical' ? 'neg' : ''}">${(LV[a.level] || LV.info)[0]}</span> ${a.title ? html`<b>${a.title}</b> — ` : ''}${a.message}<div class="muted" style="font-size:12px;margin-top:4px">${when(a.createdAt)}</div></div>`)}</div>`
    : html`<div class="card">${empty('No active announcements', 'When an administrator posts a notice it will appear here and as a banner at the top of the app.')}</div>`));
}

export function registerNotificationRoutes(route) {
  route('/notifications', { title: 'Notifications', view: notificationsView });
  route('/announcements', { title: 'Announcements', view: announcementsView });
}
