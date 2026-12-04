// Portfolio: per-wallet valuation, holdings and allocation.
import { api } from './api.js';
import { go } from './router.js';
import { logo } from './logos.js';
import { html, render, qs, qsa, on, section, empty, money, num, qty, pct, cls, price, signed, marketBadge, symLabel, sortRows, ago } from './ui.js';
import { pageHead, stat, tabs } from './components.js';
import { doughnut } from './charts.js';
import { MARKETS, mpath, symPath, marketRoutes } from './market-context.js';

function portfolioView({ el, market }) {
  const M = MARKETS[market]; let sort = { key: 'marketValue', dir: 'desc' }; let chart = null, data = null;
  render(el, html`${pageHead('Portfolio', `Valuation of your simulated ${M.short} market holdings, in ${M.currency}. The other market's wallet is kept separate and never mixed in.`, html`<span class="sim-tag">Virtual money</span>`)}<div id="p-body"></div>`);
  const draw = async () => {
    await section(qs('#p-body', el), async () => { const [s, p] = await Promise.all([api.get('/portfolio/summary'), api.get('/portfolio/positions?market=' + market)]); return { acct: s.accounts.find((a) => a.market === market), pos: p.items }; }, (d) => {
      data = d; const a = d.acct; const rows = sortRows(d.pos, sort.key, sort.dir, !['symbol'].includes(sort.key));
      const th = (k, label, numc = true) => html`<th class="sortable ${numc ? 'num' : ''}" data-sort="${k}" aria-sort="${sort.key === k ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}">${label}${sort.key === k ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : ''}</th>`;
      return html`<div class="grid g4">${stat('Portfolio value', money(a.equity, a.currency), `${pct(a.totalReturnPct)} total return`, cls(a.totalReturnPct))}${stat('Available cash', money(a.cash, a.currency))}${stat('Invested (cost)', money(a.investedValue, a.currency), `Market value ${money(a.marketValue, a.currency)}`)}
        ${stat('Unrealized P&L', signed(a.unrealizedPnl, a.currency), '', cls(a.unrealizedPnl))}</div>
        <div class="grid g4 mt">${stat('Realized P&L', signed(a.realizedPnl, a.currency), 'after fees', cls(a.realizedPnl))}${stat('Fees paid', money(a.totalFees, a.currency))}${stat('Starting balance', money(a.initialBalance, a.currency))}${stat('Open positions', String(a.positionCount))}</div>
        ${a.pricesComplete ? '' : html`<div class="alert warn mt">Some holdings could not be priced right now (data provider unavailable). They are valued at cost, so totals may be inaccurate until prices return.</div>`}
        <div class="split mt"><div class="card"><div class="card-head"><h2>Holdings</h2></div>${rows.length ? html`<div class="table-wrap"><table><thead><tr>${th('symbol', 'Symbol', false)}${th('quantity', 'Qty')}${th('avgEntryPrice', 'Avg price')}${th('currentPrice', 'Last price')}${th('marketValue', 'Value')}${th('unrealizedPnl', 'Unrealized P&L')}<th></th></tr></thead><tbody>
          ${rows.map((p) => html`<tr><td><span class="sym-cell">${logo(p.symbol, '', '', 22)}<a href="#${symPath('analysis', p.symbol)}">${symLabel(p.symbol)}</a></span>${p.side === 'SHORT' ? html` <span class="badge neg">SHORT</span>` : ''}${p.product === 'MIS' ? html` <span class="badge warn" title="Intraday · margin ${p.margin} · auto square-off ${p.autoSquareOff} IST">MIS ${p.leverage}x</span>` : ''}</td><td class="num">${qty(p.quantity)}</td><td class="num">${price(p.avgEntryPrice)}</td><td class="num">${p.priceAvailable ? price(p.currentPrice) : html`<span class="muted" title="Price unavailable">n/a</span>`}${p.priceIsDelayed ? html` <span class="badge warn" title="Last available, not live">delayed</span>` : ''}</td><td class="num">${money(p.marketValue, p.currency)}</td><td class="num ${cls(p.unrealizedPnl)}">${signed(p.unrealizedPnl, p.currency)} <span class="muted">${p.unrealizedPnlPct ? '(' + pct(p.unrealizedPnlPct) + ')' : ''}</span></td><td><a class="btn btn-ghost btn-sm" href="#${symPath('trade', p.symbol)}">Trade</a></td></tr>`)}</tbody></table></div>` : empty('No open positions', html`Buy something in <a href="#${mpath(market, '/trade')}">Paper Trading</a> to see it here.`)}</div>
        <div class="card"><div class="card-head"><h2>Asset allocation</h2></div><div class="small-chart"><canvas id="alloc" aria-label="Allocation chart" role="img"></canvas></div></div></div>`;
    }).then(() => {
      chart?.destroy(); chart = null; const c = qs('#alloc', el); if (!c || !data) return;
      const items = data.acct.allocation.filter((x) => Number(x.value) > 0); if (items.length) chart = doughnut(c, items.map((x) => x.symbol), items.map((x) => Number(x.value)));
    });
  };
  draw();
  on(el, 'click', '[data-sort]', (_, h) => { const k = h.dataset.sort; sort = { key: k, dir: sort.key === k && sort.dir === 'desc' ? 'asc' : 'desc' }; draw(); });
  const r = () => draw(); window.addEventListener('tl:orders', r);
  return () => { chart?.destroy(); window.removeEventListener('tl:orders', r); };
}
export function registerPortfolioRoutes(route) { marketRoutes(route, '/portfolio', { title: 'Portfolio', view: portfolioView }); }
