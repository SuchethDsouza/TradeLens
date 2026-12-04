import { api, qstr } from './api.js';
import { go } from './router.js';
import { logo } from './logos.js';
import { html, render, qs, on, section, empty, price, pct, cls, marketBadge, symLabel, toast, ago } from './ui.js';
import { instrumentSearch, pageHead } from './components.js';
import { MARKETS, mpath, symPath, marketRoutes } from './market-context.js';

function watchlistView({ el, market }) {
  let sort = 'added'; let timer; const M = MARKETS[market];
  render(el, html`${pageHead('Watchlist', `${M.short} market instruments you follow.`)}<div class="card mb"><label>Add an instrument</label><div id="w-add"></div></div>
    <div class="card"><div class="row mb"><label style="margin:0">Sort by</label><select id="w-sort" style="width:auto"><option value="added">Recently added</option><option value="symbol">Symbol</option><option value="change">% change</option><option value="price">Price</option></select></div><div id="w-body"></div></div>`);
  const load = () => section(qs('#w-body', el), () => api.get('/watchlist' + qstr({ sort, market })), (r0) => { const r = { items: r0.items.filter((i) => i.market === market) }; return r.items.length ? html`<div class="table-wrap"><table><thead><tr><th>Symbol</th><th class="num">Price</th><th class="num">Change</th><th>Updated</th><th></th></tr></thead><tbody>
    ${r.items.map((i) => html`<tr><td><span class="sym-cell">${logo(i.symbol, '', '', 22)}<a href="#${symPath('analysis', i.symbol)}">${symLabel(i.symbol)}</a></span></td><td class="num">${i.error ? html`<span class="muted" title="${i.error}">unavailable</span>` : price(i.price, i.currency)}${i.isDelayed ? html` <span class="badge warn" title="Not a live price">delayed</span>` : ''}</td><td class="num ${cls(i.changePercent)}">${pct(i.changePercent)}</td><td class="muted">${ago(i.asOf)}</td>
    <td class="row" style="gap:4px"><a class="btn btn-ghost btn-sm" href="#${symPath('analysis', i.symbol)}">Chart</a>${i.market === 'STOCK' && !i.symbol.startsWith('^') ? html`<a class="btn btn-ghost btn-sm" href="#${symPath('research', i.symbol)}">Research</a>` : ''}<a class="btn btn-ghost btn-sm" href="#${symPath('trade', i.symbol)}">Trade</a><a class="btn btn-ghost btn-sm" href="#${mpath(market, '/alerts')}?symbol=${encodeURIComponent(i.symbol)}">Alert</a><button class="btn btn-ghost btn-sm" data-rm="${i.symbol}" aria-label="Remove ${i.symbol}">✕</button></td></tr>`)}</tbody></table></div>` : empty('Your watchlist is empty', `Search above to add ${market === 'STOCK' ? 'Indian stocks' : 'crypto pairs'}.`); });
  instrumentSearch(qs('#w-add', el), { market, clearOnSelect: true, onSelect: async (i) => { try { await api.post('/watchlist', { symbol: i.symbol, market, name: i.name }); toast(`${i.display || i.symbol} added`, 'success'); load(); } catch (e) { toast(e.message, e.status === 409 ? 'info' : 'error'); } } });
  qs('#w-sort', el).addEventListener('change', (e) => { sort = e.target.value; load(); });
  on(el, 'click', '[data-rm]', async (_, b) => { try { await api.del('/watchlist/' + encodeURIComponent(b.dataset.rm)); load(); } catch (e) { toast(e.message, 'error'); } });
  load(); timer = setInterval(load, 30000); return () => clearInterval(timer);
}
export function registerWatchlistRoutes(route) { marketRoutes(route, '/watchlist', { title: 'Watchlist', view: watchlistView }); }
