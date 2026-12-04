// Paper Trading (order ticket) and Orders history.
import { api, qstr } from './api.js';
import { html, render, qs, qsa, on, section, empty, errorBox, skeleton, money, num, qty, pct, cls, price, signed, when, marketBadge, symLabel, toast, modal, confirmDialog, uuid, setBusy, download, formData } from './ui.js';
import { instrumentSearch, quoteStrip, pageHead } from './components.js';
import { protectionDialog, projectPnl } from './protection.js';
import { MARKETS, mpath, symPath, marketOfSymbol, marketRoutes } from './market-context.js';
import { tradeTerminalView } from './trade-terminal.js';

const isIndex = (s) => s.startsWith('^');
const mktOf = (s) => marketOfSymbol(s);

// The Paper Trading page itself lives in trade-terminal.js (chart + order panel on one page).

// ---------------------------------------------------------------- ORDERS
function ordersView({ el, market }) {
  const st = { market, page: 1 };   // Orders lists PENDING orders only; executed trades live in Trade History
  render(el, html`${pageHead('Orders', `Pending ${MARKETS[market].short} market orders (${MARKETS[market].currency}). Orders placed while the market is closed wait here and execute when it opens; filled orders move to Trade History.`)}
    <div class="card"><div id="o-body"></div></div>`);
  const load = () => section(qs('#o-body', el), () => api.get('/orders' + qstr({ market: st.market, status: 'PENDING', page: st.page, page_size: 20 })), (r) => {
    if (!r.items.length) return empty('No pending orders', html`Orders placed while the market is closed, and limit/stop orders, wait here. Place one in <a href="#${mpath(market, '/trade')}">Paper Trading</a>.`);
    const pages = Math.ceil(r.total / r.pageSize);
    return html`<div class="table-wrap"><table><thead><tr><th>Placed</th><th>Symbol</th><th>Side</th><th>Type</th><th class="num">Qty</th><th class="num">Trigger</th><th>Status</th><th></th></tr></thead><tbody>
      ${r.items.map((o) => html`<tr><td>${when(o.createdAt)}</td><td><a href="#${symPath('analysis', o.symbol)}">${symLabel(o.symbol)}</a></td><td class="${o.side === 'BUY' ? 'pos' : 'neg'}">${o.side}</td><td>${o.orderType}${o.product === 'MIS' ? html` <span class="badge warn" title="Intraday (MIS)">MIS</span>` : ''}${o.stopLoss || o.takeProfit ? html`<div class="muted" style="font-size:11px">${o.stopLoss ? 'SL ' + o.stopLoss : ''} ${o.takeProfit ? 'TP ' + o.takeProfit : ''}</div>` : ''}</td>
      <td class="num">${qty(o.quantity)}</td><td class="num">${o.limitPrice ? num(o.limitPrice, 8) : 'At market'}</td>
      <td><span class="badge" title="${o.note || ''}">PENDING</span>${o.note ? html` <span class="muted" title="${o.note}">ⓘ</span>` : ''}</td>
      <td><button class="btn btn-ghost btn-sm" data-cancel="${o.id}">Cancel</button></td></tr>`)}</tbody></table></div>
      <div class="row spread mt"><span class="muted">${r.total} pending order(s) · page ${r.page} of ${pages}</span><div class="row"><button class="btn btn-ghost btn-sm" data-pg="-1" ${r.page <= 1 ? 'disabled' : ''}>Previous</button><button class="btn btn-ghost btn-sm" data-pg="1" ${r.page >= pages ? 'disabled' : ''}>Next</button></div></div>`;
  });
  load();
  on(el, 'click', '[data-pg]', (_, b) => { st.page += Number(b.dataset.pg); load(); });
  on(el, 'click', '[data-cancel]', async (_, b) => { try { await api.del('/orders/' + b.dataset.cancel); toast('Order cancelled', 'success'); load(); } catch (e) { toast(e.message, 'error'); } });
  const refresh = () => load(); window.addEventListener('tl:orders', refresh);
  const timer = setInterval(load, 20000);   // pending orders fill in the background when the market opens
  return () => { window.removeEventListener('tl:orders', refresh); clearInterval(timer); };
}

export function registerTradingRoutes(route) {
  marketRoutes(route, '/trade/:symbol?', { title: 'Paper Trading', view: tradeTerminalView }, { symbolParam: 'symbol' });
  marketRoutes(route, '/orders', { title: 'Orders', view: ordersView });
}
