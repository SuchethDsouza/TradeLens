import { api } from './api.js';
import { html, render, qs, on, section, empty, price, when, symLabel, toast, formData, marketBadge, setBusy } from './ui.js';
import { instrumentSearch, pageHead } from './components.js';
import { MARKETS, OTHER_LABEL, symPath, marketOfSymbol, marketRoutes } from './market-context.js';

function alertsView({ el, query, market }) {
  const M = MARKETS[market], stock = M.stocks;
  let sym = query.symbol && marketOfSymbol(query.symbol) === market ? query.symbol.toUpperCase() : '';
  render(el, html`${pageHead('Price Alerts', `${M.short} market alerts: get notified when a price crosses your level. The server checks alerts continuously and emails you at your account address, even when this page is closed.`)}
    <div class="grid g2"><div class="card"><div class="card-head"><h2>New alert</h2></div><form id="a-form" novalidate><div class="field"><label>Instrument</label><div id="a-sym"></div></div>
      <div class="form-grid"><div class="field"><label for="dir">Notify me when price goes</label><select id="dir" name="direction"><option value="ABOVE">Above</option><option value="BELOW">Below</option></select></div>
      <div class="field"><label for="tp">Target price</label><input id="tp" name="target_price" inputmode="decimal" autocomplete="off"></div></div><div id="a-err" class="alert warn" role="alert" hidden></div>
      <button class="btn">Create alert</button>${stock ? html`<p class="hint mt">${M.short} stock alerts only fire on live prices while the ${M.exchange} is open.</p>` : ''}</form></div>
    <div class="card"><div class="card-head"><h2>Your alerts</h2></div><div id="a-list"></div></div></div>`);
  const search = instrumentSearch(qs('#a-sym', el), { market, onSelect: (i) => { sym = i.symbol; } }); if (sym) search.set(sym);
  const load = () => section(qs('#a-list', el), () => api.get('/alerts'), (r0) => { const r = { items: r0.items.filter((a) => a.market === market) }; return r.items.length ? html`<div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Condition</th><th>Status</th><th></th></tr></thead><tbody>${r.items.map((a) => html`<tr><td><a href="#${symPath('analysis', a.symbol)}">${symLabel(a.symbol)}</a></td><td>${a.direction === 'ABOVE' ? '≥' : '≤'} ${price(a.targetPrice)}</td>
    <td>${a.status === 'TRIGGERED' ? html`<span class="badge pos">Triggered at ${price(a.triggeredPrice)}</span><div class="muted" style="font-size:12px">${when(a.triggeredAt)}</div><div class="muted" style="font-size:12px">${a.emailStatus === 'SENT' ? 'Email sent' : a.emailStatus ? 'Email not sent' : 'Email pending…'}</div>` : html`<span class="badge">Active</span>`}</td><td><button class="btn btn-ghost btn-sm" data-del="${a.id}">Delete</button></td></tr>`)}</tbody></table></div>` : empty('No alerts yet'); });
  load();
  qs('#a-form', el).addEventListener('submit', async (e) => {
    e.preventDefault(); const f = e.target, d = formData(f), err = qs('#a-err', el); err.hidden = true;
    const symbol = qs('#a-sym input', el).value.trim().toUpperCase(); // server normalises the symbol
    if (!symbol) { err.textContent = 'Choose an instrument.'; err.hidden = false; return; }
    if (marketOfSymbol(symbol) !== market) { err.textContent = `${symbol} is not a ${M.short} market instrument. Switch to the ${OTHER_LABEL(market)} Market to alert on it.`; err.hidden = false; return; }
    const b = qs('button', f); setBusy(b, true, 'Creating…');
    try { await api.post('/alerts', { symbol, market, direction: d.direction, target_price: d.target_price || '' }); toast('Alert created', 'success'); f.target_price.value = ''; load(); }
    catch (ex) { err.textContent = ex.message; err.hidden = false; } finally { setBusy(b, false); }
  });
  on(el, 'click', '[data-del]', async (_, b) => { try { await api.del('/alerts/' + b.dataset.del); load(); } catch (e) { toast(e.message, 'error'); } });
  const r = () => load(); window.addEventListener('tl:alerts', r); return () => window.removeEventListener('tl:alerts', r);
}
export function registerAlertRoutes(route) { marketRoutes(route, '/alerts', { title: 'Price Alerts', view: alertsView }); }
