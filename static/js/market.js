// Dashboard, Markets and Market Analysis pages.
import { api, qstr } from './api.js';
import { state } from './auth.js';
import { go } from './router.js';
import { html, render, qs, qsa, on, section, empty, errorBox, skeleton, money, num, qty, pct, cls, price, signed, when, ago, marketBadge, symLabel, toast, modal, esc, raw, formData } from './ui.js';
import { instrumentSearch, quoteStrip, pageHead, stat, tabs } from './components.js';
import { openCompareDialog } from './compare.js';
import { PriceChart, OVERLAY_LIST, compareChart, sparkline } from './charts.js';
import { ChartTrading } from './chart-trading.js';
import { mountChartAI, AI_ICON } from './chart-ai.js';
import { logo } from './logos.js';
import { MARKETS, MARKET_KEYS, OTHER_LABEL, mpath, symPath, marketOfSymbol, marketRoutes } from './market-context.js';
import { patternBadge, toChartPattern, info as patternInfo, BIAS_ARROW } from './pattern-icons.js';
import { loadActivity, activityRow } from './notifications.js';
import { startTour } from './tour.js';

export const POPULAR = { STOCK: [['RELIANCE.NS', 'Reliance'], ['TCS.NS', 'TCS'], ['HDFCBANK.NS', 'HDFC Bank'], ['^NSEI', 'Nifty 50']], US: [['AAPL.US', 'Apple'], ['MSFT.US', 'Microsoft'], ['NVDA.US', 'NVIDIA'], ['^GSPC.US', 'S&P 500']], CRYPTO: [['BTCUSDT', 'Bitcoin'], ['ETHUSDT', 'Ethereum']] };
const both = (sub) => html`<span class="row" style="gap:10px">${MARKET_KEYS.map((k) => html`<a href="#${mpath(k, sub)}">${MARKETS[k].short} →</a>`)}</span>`;
const link = (sym, label) => html`<a href="#${symPath('analysis', sym)}">${label ?? symLabel(sym)}</a>`;
const asOf = (iso) => (iso ? html`<span class="muted" style="font-size:12px">as of ${new Date(iso).toLocaleString()}</span>` : '');

// ---------------------------------------------------------------- shared tables
function moversTable(rows, cur) {
  if (!rows?.length) return empty('No data', 'Movers could not be computed right now.');
  return html`<div class="table-wrap"><table><thead><tr><th>Symbol</th><th class="co-col">Company</th><th class="num">Price</th><th class="num">Change</th></tr></thead><tbody>
    ${rows.map((r) => html`<tr><td><span class="sym-cell">${logo(r.symbol, r.name, '', 22)}${link(r.symbol, symLabel(r.symbol).replace(/\.(NS|BO)$/, ''))}</span></td><td class="co-col">${r.name && r.name !== symLabel(r.symbol) ? r.name : ''}</td><td class="num">${price(r.price, cur)}</td><td class="num ${cls(r.changePercent)}">${pct(r.changePercent)}</td></tr>`)}</tbody></table></div>`;
}
const indexCard = (i) => html`<div class="card stat"><div class="label">${link(i.symbol, i.name)} <span class="muted">${i.region === 'US' ? '· US' : '· IN'}</span></div>
  ${i.price ? html`<div class="value mono">${num(i.price, 2)}</div><div class="${cls(i.changePercent)}">${signed(i.change)} (${pct(i.changePercent)})</div>${raw(sparkline(i.spark, Number(i.changePercent) >= 0))}
  ${i.isDelayed ? html`<div class="sub">Last available close/price${i.asOf ? ' · ' + new Date(i.asOf).toLocaleDateString() : ''}</div>` : ''}` : html`<div class="muted">Unavailable<br><span style="font-size:12px">${i.error || ''}</span></div>`}</div>`;

// ---------------------------------------------------------------- DASHBOARD
function dashboardView({ el }) {
  render(el, html`${pageHead('Dashboard', 'A high-level view of all three markets and your simulated accounts. Open a market for its own tools.', html`${MARKET_KEYS.map((k) => html`<a class="btn btn-ghost mk-btn ${k === 'STOCK' ? 'stock' : k.toLowerCase()}" href="#${mpath(k, '/overview')}">${MARKETS[k].label} →</a>`)}<button class="btn btn-ghost" id="tour-start" title="One-minute walkthrough">? Guided tour</button><span class="sim-tag">Virtual money</span>`)}
    <section aria-label="Portfolio summary"><div id="d-port"></div></section>
    <h2 class="mt mb">Indian & US indices <span class="muted" style="font-size:12px;font-weight:400">· Yahoo Finance via yfinance</span></h2><div id="d-idx"></div>
    <div class="grid g2 mt"><div class="card"><div class="card-head"><h2>Indian stock movers</h2><a href="#/india/overview">Indian market →</a></div><div id="d-smov"></div></div>
    <div class="card"><div class="card-head"><h2>Crypto market <span class="muted" style="font-size:12px;font-weight:400">· Binance</span></h2><a href="#/crypto/overview">Crypto market →</a></div><div id="d-cry"></div></div></div>
    <div class="card mt"><div class="card-head"><h2>US stock movers</h2><a href="#/us/overview">US market →</a></div><div id="d-usmov"></div></div>
    <div class="grid g2 mt"><div class="card"><div class="card-head"><h2>Watchlist</h2>${both('/watchlist')}</div><div id="d-watch"></div></div>
    <div class="card"><div class="card-head"><h2>Recently viewed</h2></div><div id="d-recent"></div></div></div>
    <div class="grid g2 mt"><div class="card"><div class="card-head"><h2>Recent simulated orders</h2>${both('/orders')}</div><div id="d-orders"></div></div>
    <div class="card"><div class="card-head"><h2>Journal activity</h2>${both('/journal')}</div><div id="d-journal"></div></div></div>
    <div class="card mt"><div class="card-head"><h2>Notifications &amp; alerts</h2><a href="#/notifications">View all →</a></div><div id="d-notes"></div></div>`);
  qs('#tour-start', el)?.addEventListener('click', () => startTour());
  let dash;
  const loadDash = () => dash || (dash = api.get('/dashboard'));
  section(qs('#d-port', el), loadDash, (d) => html`<div class="grid g3">${d.accounts.map((a) => html`<div class="card"><div class="card-head"><h3>${MARKETS[a.market]?.wallet || 'Wallet'} ${marketBadge(a.market)}</h3><span class="row" style="gap:8px"><span class="sim-tag">simulated</span><a href="#${mpath(a.market, '/portfolio')}">Portfolio →</a></span></div>
      <div class="grid g2"><div class="stat"><div class="label">Equity (cash + holdings)</div><div class="value">${money(a.equity, a.currency)}</div><div class="sub ${cls(a.totalReturnPct)}">${pct(a.totalReturnPct)} vs ${money(a.initialBalance, a.currency)} start</div></div>
      <div class="stat"><div class="label">Available cash</div><div class="value">${money(a.cash, a.currency)}</div><div class="sub">Invested ${money(a.investedValue, a.currency)}</div></div>
      <div class="stat"><div class="label">Unrealized P&L</div><div class="value ${cls(a.unrealizedPnl)}">${signed(a.unrealizedPnl, a.currency)}</div></div>
      <div class="stat"><div class="label">Realized P&L (after fees)</div><div class="value ${cls(a.realizedPnl)}">${signed(a.realizedPnl, a.currency)}</div></div></div>
      ${a.pricesComplete ? '' : html`<div class="alert warn mt">Some holdings could not be priced right now and are valued at cost.</div>`}</div>`)}</div>`);
  section(qs('#d-idx', el), () => api.get('/market/indices'), (r) => html`<div class="grid g4">${r.items.map(indexCard)}</div>`);
  section(qs('#d-smov', el), () => api.get('/market/stocks/movers?limit=4'), (m) => html`<div class="grid g2"><div><h3 class="pos">Gainers</h3>${moversTable(m.gainers, 'INR')}</div><div><h3 class="neg">Losers</h3>${moversTable(m.losers, 'INR')}</div></div><p class="muted" style="font-size:12px">Computed from daily closes of ${m.universe}; may be delayed.</p>`);
  section(qs('#d-usmov', el), () => api.get('/market/us/movers?limit=4'), (m) => html`<div class="grid g2"><div><h3 class="pos">Gainers</h3>${moversTable(m.gainers, 'USD')}</div><div><h3 class="neg">Losers</h3>${moversTable(m.losers, 'USD')}</div></div><p class="muted" style="font-size:12px">Computed from daily closes of ${m.universe}; may be delayed.</p>`);
  section(qs('#d-cry', el), () => api.get('/market/crypto/overview?top=4'), (m) => html`<h3>Majors</h3>${moversTable(m.majors, 'USDT')}<div class="grid g2 mt"><div><h3 class="pos">Gainers 24h</h3>${moversTable(m.gainers, 'USDT')}</div><div><h3 class="neg">Losers 24h</h3>${moversTable(m.losers, 'USDT')}</div></div><p class="muted" style="font-size:12px">${m.criteria}</p>`);
  section(qs('#d-watch', el), () => api.get('/watchlist'), (w) => w.items.length ? html`<div class="table-wrap"><table><tbody>${w.items.slice(0, 6).map((i) => html`<tr><td>${link(i.symbol)}</td><td class="num">${i.error ? html`<span class="muted" title="${i.error}">n/a</span>` : price(i.price, i.currency)}</td><td class="num ${cls(i.changePercent)}">${pct(i.changePercent)}</td></tr>`)}</tbody></table></div>` : empty('Your watchlist is empty', html`Add instruments from <a href="#/india/analysis">Indian</a> or <a href="#/crypto/analysis">Crypto</a> analysis.`));
  section(qs('#d-recent', el), async () => (await loadDash()).recentInstruments, (r) => r.length ? html`<div class="row">${r.map((i) => html`<a class="chip" href="#${symPath('analysis', i.symbol)}">${symLabel(i.symbol)}</a>`)}</div>` : empty('Nothing viewed yet', 'Open any chart and it will appear here.'));
  section(qs('#d-orders', el), async () => (await loadDash()).recentOrders, (o) => o.length ? html`<div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Side</th><th class="num">Qty</th><th class="num">Price</th><th>Status</th></tr></thead><tbody>${o.map((x) => html`<tr><td>${link(x.symbol)}</td><td class="${x.side === 'BUY' ? 'pos' : 'neg'}">${x.side}</td><td class="num">${qty(x.quantity)}</td><td class="num">${x.executedPrice ? num(x.executedPrice, 6) : '—'}</td><td><span class="badge">${x.status}</span></td></tr>`)}</tbody></table></div>` : empty('No orders yet', html`Place your first simulated order in Paper Trading — ${both('/trade')}`));
  section(qs('#d-journal', el), loadDash, (d) => html`${d.journalOverview.totalTrades ? html`<div class="row mb"><span class="badge">${d.journalOverview.totalTrades} completed</span><span class="badge">Win rate ${num(d.journalOverview.winRate, 1)}%</span><span class="badge ${cls(d.journalOverview.netPnl)}">Net ${num(d.journalOverview.netPnl, 2, 2)}</span></div>` : ''}
    ${d.recentJournal.length ? html`<div class="table-wrap"><table><tbody>${d.recentJournal.map((t) => html`<tr><td><a href="#${mpath(t.market, '/journal/' + t.id)}">${symLabel(t.symbol)}</a> ${marketBadge(t.market)}</td><td>${t.direction}</td><td><span class="badge">${t.status}</span></td><td class="num ${cls(t.actual.netPnl)}">${t.actual.netPnl != null ? signed(t.actual.netPnl, MARKETS[t.market]?.currency || '') : '—'}</td></tr>`)}</tbody></table></div>` : empty('No journal entries', html`Plan a trade in the Trading Journal — ${both('/journal')}`)}`);
  section(qs('#d-notes', el), () => loadActivity({ limit: 5 }), (rows) => (rows.length ? html`<ul class="feed">${rows.map(activityRow)}</ul>` : empty('No notifications yet', 'Triggered price alerts and order outcomes will show up here.')));
}

// ---------------------------------------------------------------- MARKET OVERVIEW (ONE view, used for both markets)
const QUICK = {
  STOCK: [['/analysis', 'Stock Analysis', 'Charts, indicators, patterns'], ['/research', 'Company Research', 'Financials, ratios, risks'], ['/trade', 'Paper Trading', 'Simulated orders in ₹'], ['/portfolio', 'Portfolio', 'Your ₹ holdings']],
  US: [['/analysis', 'US Stock Analysis', 'Charts, indicators, patterns'], ['/trade', 'Paper Trading', 'Simulated orders in USD'], ['/portfolio', 'Portfolio', 'Your USD holdings'], ['/watchlist', 'Watchlist', 'Stocks you follow']],
  CRYPTO: [['/analysis', 'Crypto Analysis', 'Charts, indicators, patterns'], ['/trade', 'Paper Trading', 'Simulated orders in USDT'], ['/portfolio', 'Portfolio', 'Your USDT holdings'], ['/watchlist', 'Watchlist', 'Pairs you follow']],
};
function overviewView({ el, market }) {
  const M = MARKETS[market], stock = M.stocks;
  render(el, html`${pageHead(`${M.label} Overview`, market === 'US' ? 'S&P 500, Nasdaq and Dow, NYSE/Nasdaq movers and your $ paper account. Data from Yahoo Finance (via yfinance) may be delayed.' : stock ? 'Indian indices, NSE/BSE movers and your ₹ paper account. Data from Yahoo Finance (via yfinance) may be delayed.' : 'Binance spot prices, 24-hour movers and your USDT paper account.', html`<span class="sim-tag">Virtual money</span>`)}
    <div class="card mb"><div id="ov-search"></div></div>
    <div id="ov-acct"></div>
    ${stock ? html`<h2 class="mt mb">${market === 'US' ? 'US indices' : 'Indian indices'}</h2><div id="ov-idx"></div>` : ''}
    ${stock
      ? html`<div class="grid g2 mt"><div class="card"><div class="card-head"><h2 class="pos">Top gainers</h2></div><div id="ov-g"></div></div><div class="card"><div class="card-head"><h2 class="neg">Top losers</h2></div><div id="ov-l"></div></div></div>`
      : html`<div class="card mt"><div class="card-head"><h2>Majors</h2></div><div id="ov-maj"></div></div><div class="grid g2 mt"><div class="card"><div class="card-head"><h2 class="pos">Top gainers 24h</h2></div><div id="ov-g"></div></div><div class="card"><div class="card-head"><h2 class="neg">Top losers 24h</h2></div><div id="ov-l"></div></div></div>`}
    <div class="grid g2 mt"><div class="card"><div class="card-head"><h2>Watchlist</h2><a href="#${mpath(market, '/watchlist')}">Manage →</a></div><div id="ov-watch"></div></div>
    <div class="card"><div class="card-head"><h2>Recent orders</h2><a href="#${mpath(market, '/orders')}">All orders →</a></div><div id="ov-orders"></div></div></div>
    <h2 class="mt mb">Jump to</h2><div class="grid g4">${QUICK[market].map(([sub, label, hint]) => html`<a class="card ql" href="#${mpath(market, sub)}"><b>${label}</b><span class="muted">${hint}</span></a>`)}</div>`);
  instrumentSearch(qs('#ov-search', el), { market, onSelect: (i) => go(mpath(market, '/analysis/' + encodeURIComponent(i.symbol))) });
  section(qs('#ov-acct', el), () => api.get('/portfolio/summary'), (r) => { const a = r.accounts.find((x) => x.market === market); return a ? html`<div class="grid g4">${stat(`${M.wallet} · equity`, money(a.equity, a.currency), `${pct(a.totalReturnPct)} vs ${money(a.initialBalance, a.currency)} start`, cls(a.totalReturnPct))}${stat('Available cash', money(a.cash, a.currency), `Invested ${money(a.investedValue, a.currency)}`)}${stat('Unrealized P&L', signed(a.unrealizedPnl, a.currency), '', cls(a.unrealizedPnl))}${stat('Realized P&L', signed(a.realizedPnl, a.currency), 'after fees', cls(a.realizedPnl))}</div>` : ''; });
  if (stock) {
    section(qs('#ov-idx', el), () => api.get('/market/indices?region=' + (market === 'US' ? 'US' : 'IN')), (r) => html`<div class="grid g3">${r.items.map(indexCard)}</div>`);
    let mv; const get = () => mv || (mv = api.get((market === 'US' ? '/market/us/movers' : '/market/stocks/movers') + '?limit=8'));
    section(qs('#ov-g', el), get, (m) => html`${moversTable(m.gainers, M.currency)}<p class="muted" style="font-size:12px">${m.universe} · daily data, may be delayed</p>`);
    section(qs('#ov-l', el), get, (m) => moversTable(m.losers, M.currency));
  } else {
    let ov; const get = () => ov || (ov = api.get('/market/crypto/overview?top=10'));
    section(qs('#ov-maj', el), get, (m) => moversTable(m.majors, 'USDT'));
    section(qs('#ov-g', el), get, (m) => html`${moversTable(m.gainers, 'USDT')}<p class="muted" style="font-size:12px">${m.criteria}</p>`);
    section(qs('#ov-l', el), get, (m) => moversTable(m.losers, 'USDT'));
  }
  section(qs('#ov-watch', el), () => api.get('/watchlist' + qstr({ market })), (w) => { const rows = w.items.filter((i) => i.market === market).slice(0, 6); return rows.length ? html`<div class="table-wrap"><table><tbody>${rows.map((i) => html`<tr><td>${link(i.symbol)}</td><td class="num">${i.error ? html`<span class="muted" title="${i.error}">n/a</span>` : price(i.price, i.currency)}</td><td class="num ${cls(i.changePercent)}">${pct(i.changePercent)}</td></tr>`)}</tbody></table></div>` : empty('Your watchlist is empty', html`Add ${stock ? 'stocks' : 'pairs'} from <a href="#${mpath(market, '/analysis')}">${stock ? M.short + ' stock' : 'Crypto'} Analysis</a>.`); });
  section(qs('#ov-orders', el), () => api.get('/orders' + qstr({ market, page_size: 5 })), (r) => r.items.length ? html`<div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Side</th><th class="num">Qty</th><th class="num">Price</th><th>Status</th></tr></thead><tbody>${r.items.map((x) => html`<tr><td>${link(x.symbol)}</td><td class="${x.side === 'BUY' ? 'pos' : 'neg'}">${x.side}</td><td class="num">${qty(x.quantity)}</td><td class="num">${x.executedPrice ? num(x.executedPrice, 6) : '—'}</td><td><span class="badge">${x.status}</span></td></tr>`)}</tbody></table></div>` : empty('No orders yet', html`Place your first simulated order in <a href="#${mpath(market, '/trade')}">Paper Trading</a>.`));
}

// ---------------------------------------------------------------- ANALYSIS
const TFS = ['1m', '5m', '15m', '1h', '4h', '1D', '1W', '1M'];
function analysisView({ el, params, market }) {
  const M = MARKETS[market], stockCtx = M.stocks;
  if (!params.symbol) {
    render(el, html`${pageHead(market === 'US' ? 'US Stock Analysis' : stockCtx ? 'Stock Analysis' : 'Crypto Analysis', 'Candlestick charts, indicators, trend & pattern detection for ' + (stockCtx ? M.noun + ' and indices.' : 'Binance spot pairs.'))}<div class="card"><div id="as"></div>
      <h3 class="mt">Popular</h3><div class="row mt">${POPULAR[market].map(([s, n]) => html`<a class="chip" href="#${mpath(market, '/analysis/' + encodeURIComponent(s))}">${n} <span class="muted">${symLabel(s)}</span></a>`)}</div></div>
      <div class="card mt"><h3>Recently viewed</h3><div id="ar"></div></div>`);
    instrumentSearch(qs('#as', el), { market, onSelect: (i) => go(mpath(market, '/analysis/' + encodeURIComponent(i.symbol))) }).focus();
    section(qs('#ar', el), () => api.get('/market/recent'), (r) => { const mine = r.filter((i) => (i.market || marketOfSymbol(i.symbol)) === market); return mine.length ? html`<div class="row">${mine.map((i) => html`<a class="chip" href="#${mpath(market, '/analysis/' + encodeURIComponent(i.symbol))}">${symLabel(i.symbol)}</a>`)}</div>` : empty('Nothing yet'); });
    return;
  }
  const symbol = params.symbol; const isStock = !/USDT$/.test(symbol.toUpperCase());
  let tf = state.user?.profile.defaultTimeframe || '1D'; let type = 'candles'; let tool = null;
  const saved = JSON.parse(localStorage.getItem('tl-overlays') || '["sma20"]'); const overlays = new Set(saved);
  let chart = null, ws = null, pollTimer = null, tradeTimer = null, cmp = null, disposed = false, quote = null, wsGen = 0;
  // detected pattern (found on 15m candles) drawn on the chart; only meaningful on short timeframes, and the user can switch it off
  const PATTERN_TFS = ['1m', '5m', '15m', '1h']; let lastPattern = null, showPattern = localStorage.getItem('tl-pattern-overlay') !== '0';
  const applyPattern = () => {
    const p = toChartPattern(lastPattern), draw = showPattern && p && PATTERN_TFS.includes(tf);
    chart?.setPattern(draw ? p : null);
    const n = qs('#pat-note', el); if (n) n.textContent = !p ? '' : !showPattern ? 'Overlay is hidden.' : !PATTERN_TFS.includes(tf) ? 'Switch the chart to 1m, 5m, 15m or 1h to see the pattern drawn (it was found on 15-minute candles).' : 'Dots mark the key points, the dashed line is the neckline. Older points may be off-screen — scroll left.';
  };

  render(el, html`<div id="a-head"></div>
    <div class="split mt"><div class="card"><div class="toolbar" id="a-bar"></div><div class="chart-box" id="a-chart"></div><div id="a-note" class="muted" style="font-size:12px;margin-top:6px"></div><div id="a-ai"></div></div>
    <div class="grid" style="align-content:start"><div class="card"><div class="card-head"><h2>Trend & pattern</h2><span class="badge">15m candles</span></div><div id="a-trend"></div></div><div class="card"><div class="card-head"><h2>${isStock ? 'Company & fundamentals' : 'Market statistics'}</h2></div><div id="a-info"></div></div></div></div>`);

  const bar = qs('#a-bar', el);
  const drawBar = () => render(bar, html`
    <div class="search" id="a-search" style="width:230px"></div>
    <div class="seg" role="group" aria-label="Timeframe">${TFS.map((t) => html`<button data-tf="${t}" aria-pressed="${t === tf}">${t}</button>`)}</div>
    <div class="seg" role="group" aria-label="Chart type">${[['candles', 'Candles'], ['line', 'Line'], ['area', 'Area']].map(([k, l]) => html`<button data-type="${k}" aria-pressed="${k === type}">${l}</button>`)}</div>
    <details><summary class="btn btn-ghost btn-sm" style="list-style:none;cursor:pointer">Indicators ▾</summary><div class="card" style="position:absolute;z-index:10;margin-top:4px">${OVERLAY_LIST.map((o) => html`<label style="display:flex;gap:8px;color:var(--text)"><input type="checkbox" data-ov="${o.id}" ${overlays.has(o.id) ? 'checked' : ''}> <span style="color:${o.color}">●</span> ${o.label}</label>`)}<label style="display:flex;gap:8px;color:var(--text)"><input type="checkbox" data-vol checked> Volume</label></div></details>
    <div class="seg" role="group" aria-label="Drawing tools">${[['trend', '╱ Trend'], ['hline', '— H-line'], ['vline', '| V-line'], ['rect', '▭ Box']].map(([k, l]) => html`<button data-tool="${k}" aria-pressed="${tool === k}" title="Click on the chart to draw">${l}</button>`)}</div>
    <button class="btn btn-ghost btn-sm" data-act="undo">Undo</button><button class="btn btn-ghost btn-sm" data-act="clear">Clear drawings</button>
    <button class="btn btn-ghost btn-sm" data-act="compare">Compare…</button>`);
  drawBar();
  instrumentSearch(qs('#a-search', el), { market, onSelect: (i) => go(mpath(market, '/analysis/' + encodeURIComponent(i.symbol))), placeholder: 'Switch instrument…' });

  const ai = mountChartAI(qs('#a-ai', el), { getCtx: () => ({ symbol, timeframe: tf, market: quote?.market || market, chart }), symbolLabel: symLabel(symbol) });
  const stopLive = () => { wsGen++; if (ws) { ws.onclose = null; ws.close(); ws = null; } clearInterval(pollTimer); clearInterval(tradeTimer); };
  const setNote = (t) => { qs('#a-note', el).textContent = t || ''; };

  const header = () => render(qs('#a-head', el), html`<div class="card"><div class="row spread"><div><h1 style="margin:0" class="sym-h1">${logo(quote.symbol, quote.name, '', 34)}${symLabel(quote.symbol)} ${marketBadge(quote.market)}</h1>${quoteStrip(quote)}</div>
    <div class="row">${quote.market === 'STOCK' && quote.symbol.startsWith('^') ? '' : html`<button class="btn btn-buy" data-act="trade">Trade</button>`}${quote.market === 'STOCK' && !quote.symbol.startsWith('^') ? html`<a class="btn btn-ghost" href="#${mpath('STOCK', '/research/' + encodeURIComponent(quote.symbol))}" data-testid="to-research">🏢 Research</a>` : ''}<button class="btn btn-ghost" data-act="watch">☆ Watchlist</button><button class="btn btn-ghost" data-act="alert">🔔 Alert</button></div></div>
    ${quote.market !== 'CRYPTO' ? html`<div class="hint" style="margin-top:6px">Yahoo Finance data can be delayed and is polled, not streamed. ${quote.note || ''}</div>` : html`<div class="hint" id="a-live" style="margin-top:6px">24h statistics from Binance.</div>`}</div>`);

  async function refreshTrading() {
    const t = chart?.trading; if (!t || disposed) return;
    try {
      const [pos, ord] = await Promise.all([api.get('/portfolio/positions', { silent: true }), api.get('/orders?status=PENDING&page_size=100', { silent: true })]);
      t.setState({ position: pos.items.find((p) => p.symbol === quote.symbol) || null, orders: ord.items.filter((o) => o.symbol === quote.symbol) });
    } catch { /* keep what is drawn */ }
  }
  const onOrdersEvt = () => refreshTrading(); window.addEventListener('tl:orders', onOrdersEvt);
  async function load() {
    stopLive(); chart?.dispose(); chart = null; render(qs('#a-chart', el), skeleton(8));
    const [q, h] = await Promise.allSettled([api.get('/market/quote/' + encodeURIComponent(symbol)), api.get(`/market/history/${encodeURIComponent(symbol)}${qstr({ timeframe: tf, limit: 500 })}`)]);
    if (disposed) return;
    if (q.status === 'fulfilled') { quote = q.value; header(); } else if (!quote) { render(qs('#a-head', el), html`<div class="card">${errorBox(q.reason.message)}</div>`); qs('[data-retry]', el)?.addEventListener('click', load); }
    if (h.status === 'rejected') { render(qs('#a-chart', el), html`<div style="padding:20px">${errorBox(h.reason.message)}</div>`); qs('#a-chart [data-retry]', el)?.addEventListener('click', load); setNote(''); return; }
    render(qs('#a-chart', el), '');
    chart = new PriceChart(qs('#a-chart', el), { storageKey: `${symbol}:${tf}` });
    chart.type = type; chart.setType(type); chart.overlays = new Set(overlays);
    chart.addControl(AI_ICON, 'Ask AI about this chart', () => ai.toggle(), 'ai');
    chart.setData(h.value.candles); chart.setOverlays(overlays); chart.setTool(tool); applyPattern(); ai.refresh();
    setNote([h.value.note, `${h.value.candles.length} candles · ${h.value.source}`, tool && tool !== 'hline' ? 'Click two points on the chart to draw.' : ''].filter(Boolean).join(' · '));
    api.post('/market/recent', { symbol, name: symbol }).catch(() => {});
    if (quote && !symbol.startsWith('^')) {  // trading layer: order menu, order/position/SL/TP lines (instruments only, not indices)
      chart.trading = new ChartTrading(chart, { symbol: quote.symbol, market: quote.market, currency: quote.currency, onChange: refreshTrading });
      if (quote.price != null) chart.trading.setLast(quote.price);
      refreshTrading(); tradeTimer = setInterval(refreshTrading, 10000);
    }
    startLive();
  }
  function startLive() {
    if (!isStock) { // Binance WebSocket relayed by the server
      const gen = ++wsGen; const proto = location.protocol === 'https:' ? 'wss' : 'ws';
      const open = () => {
        if (disposed || gen !== wsGen) return;
        ws = new WebSocket(`${proto}://${location.host}/api/market/crypto/stream?symbol=${encodeURIComponent(symbol)}&timeframe=${tf}`);
        ws.onmessage = (m) => { const ev = JSON.parse(m.data); const live = qs('#a-live', el);
          if (ev.type === 'candle') { chart?.update({ time: ev.time, open: ev.open, high: ev.high, low: ev.low, close: ev.close, volume: ev.volume }); if (live) live.textContent = '● Live — Binance WebSocket'; }
          else if (ev.type === 'status' && live) live.textContent = ev.state === 'connected' ? '● Live — Binance WebSocket' : ev.state === 'failed' ? 'Live stream unavailable — showing REST data' : 'Reconnecting to Binance…'; };
        ws.onclose = () => { if (!disposed && gen === wsGen) { const live = qs('#a-live', el); if (live) live.textContent = 'Stream interrupted — retrying…'; setTimeout(open, 4000); } };
      }; open();
    }
    pollTimer = setInterval(async () => { try { quote = await api.get('/market/quote/' + encodeURIComponent(symbol), { silent: true }); header(); if (quote.price != null) chart?.trading?.setLast(quote.price); } catch { /* keep last */ } }, isStock ? 20000 : 15000);
  }
  async function sideCards() {
    section(qs('#a-trend', el), () => api.get('/market/analysis/' + encodeURIComponent(symbol)), (a) => { lastPattern = a.pattern; setTimeout(applyPattern, 0); return html`
      <div class="row spread"><span>Trend</span><span class="badge ${a.trend.trend === 'UPTREND' ? 'pos' : a.trend.trend === 'DOWNTREND' ? 'neg' : ''}">${a.trend.trend.replace('_', ' ')}</span></div>
      <p class="muted">${a.trend.reason || ''}</p>
      <div class="row spread"><span>Pattern</span>${patternBadge(a.pattern.pattern)}</div>
      ${patternInfo(a.pattern.pattern).bias !== 'neutral' ? html`<div class="pat-meta"><span class="chip pat-${patternInfo(a.pattern.pattern).bias}">${BIAS_ARROW[patternInfo(a.pattern.pattern).bias]} ${patternInfo(a.pattern.pattern).bias === 'bearish' ? 'Bearish shape' : 'Bullish shape'}</span><span class="chip">${a.pattern.status === 'CONFIRMED' ? 'Confirmed' : 'Still forming'}</span>${a.pattern.match_quality ? html`<span class="chip" title="How closely the shape matches the textbook pattern. Not a chance of success.">${a.pattern.match_quality[0] + a.pattern.match_quality.slice(1).toLowerCase()} match</span>` : ''}</div>` : ''}
      <p class="muted">${a.pattern.description || (a.pattern.pattern === 'NO_PATTERN' ? 'No clear pattern detected.' : '')}</p>
      ${patternInfo(a.pattern.pattern).bias !== 'neutral' ? html`<label class="pat-toggle"><input type="checkbox" id="pat-toggle" ${showPattern ? raw('checked') : ''}> Show pattern on chart</label><div class="hint" id="pat-note" aria-live="polite"></div>` : ''}
      <p class="hint">Rule-based detection on the latest ${a.candles_analyzed} closed 15-minute candles. Educational, not a trading signal.</p>`; });
    if (isStock && !symbol.startsWith('^')) {
      section(qs('#a-info', el), () => api.get('/market/stocks/overview/' + encodeURIComponent(symbol)), (o) => {
        const s = o.stats || {}; const row = (k, v) => (v == null ? '' : html`<tr><td class="muted">${k}</td><td class="num">${v}</td></tr>`);
        return html`<p>${o.company?.name || ''} <span class="muted">${[o.company?.sector, o.company?.industry].filter(Boolean).join(' · ')}</span></p>
          <div class="table-wrap"><table><tbody>${row('Market cap', s.marketCap ? '₹' + num(s.marketCap / 1e7, 0) + ' Cr' : null)}${row('P/E (TTM)', s.peRatio)}${row('Forward P/E', s.forwardPE)}${row('Price / Book', s.priceToBook)}${row('EPS', s.eps)}${row('Dividend yield', s.dividendYield != null ? s.dividendYield + '%' : null)}${row('Beta', s.beta)}${row('52-week high', s.fiftyTwoWeekHigh)}${row('52-week low', s.fiftyTwoWeekLow)}${row('Day range', s.dayLow != null ? `${s.dayLow} – ${s.dayHigh}` : null)}${row('Debt / Equity', s.debtToEquity)}</tbody></table></div>
          ${o.returns ? html`<h3 class="mt">Performance</h3><div class="row">${Object.entries(o.returns).filter(([, v]) => v != null && typeof v !== 'object').map(([k, v]) => html`<span class="badge ${cls(v)}">${k} ${pct(v)}</span>`)}</div>` : ''}
          ${o.analyst?.recommendation ? html`<h3 class="mt">Analysts</h3><p>${o.analyst.recommendation.replaceAll('_', ' ')} · mean target ${o.analyst.target?.mean ?? '—'}${o.analyst.upsidePercent != null ? html` <span class="${cls(o.analyst.upsidePercent)}">(${pct(o.analyst.upsidePercent)})</span>` : ''}</p>` : ''}
          <p class="hint">Fundamentals are best-effort from Yahoo Finance; missing fields are hidden, not estimated.</p>`;
      });
    } else if (isStock) render(qs('#a-info', el), html`<p class="muted">Indices have no company fundamentals. Index data comes from Yahoo Finance and may be delayed.</p>`);
    else render(qs('#a-info', el), skeleton(4)), section(qs('#a-info', el), () => api.get('/market/quote/' + encodeURIComponent(symbol)), (q) => html`<div class="table-wrap"><table><tbody>
      <tr><td class="muted">Last price</td><td class="num">${price(q.price, 'USDT')}</td></tr><tr><td class="muted">24h change</td><td class="num ${cls(q.changePercent)}">${signed(q.change)} (${pct(q.changePercent)})</td></tr>
      <tr><td class="muted">24h high</td><td class="num">${price(q.high)}</td></tr><tr><td class="muted">24h low</td><td class="num">${price(q.low)}</td></tr><tr><td class="muted">24h volume</td><td class="num">${num(q.volume, 2)}</td></tr></tbody></table></div><p class="hint">Source: Binance public API.</p>`);
  }

  on(el, 'change', '#pat-toggle', (_, c) => { showPattern = c.checked; localStorage.setItem('tl-pattern-overlay', showPattern ? '1' : '0'); applyPattern(); });
  on(el, 'click', '[data-tf]', (_, b) => { tf = b.dataset.tf; drawBar(); instrumentSearch(qs('#a-search', el), { market, onSelect: (i) => go(mpath(market, '/analysis/' + encodeURIComponent(i.symbol))), placeholder: 'Switch instrument…' }); load(); });
  on(el, 'click', '[data-type]', (_, b) => { type = b.dataset.type; chart?.setType(type); qsa('[data-type]', el).forEach((x) => x.setAttribute('aria-pressed', String(x === b))); });
  on(el, 'change', '[data-ov]', (_, c) => { c.checked ? overlays.add(c.dataset.ov) : overlays.delete(c.dataset.ov); localStorage.setItem('tl-overlays', JSON.stringify([...overlays])); chart?.setOverlays(overlays); });
  on(el, 'change', '[data-vol]', (_, c) => chart?.setVolume(c.checked));
  on(el, 'click', '[data-tool]', (_, b) => { tool = tool === b.dataset.tool ? null : b.dataset.tool; chart?.setTool(tool); qsa('[data-tool]', el).forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.tool === tool))); setNote(tool && tool !== 'hline' ? 'Click two points on the chart to draw.' : tool ? 'Click on the chart to place the line.' : ''); });
  on(el, 'click', '[data-act]', async (_, b) => {
    const a = b.dataset.act;
    if (a === 'undo') chart?.undoDrawing(); else if (a === 'clear') chart?.clearDrawings();
    else if (a === 'trade') go(mpath(market, '/trade/' + encodeURIComponent(symbol)));
    else if (a === 'alert') go(mpath(market, '/alerts') + '?symbol=' + encodeURIComponent(symbol));
    else if (a === 'watch') { try { await api.post('/watchlist', { symbol, market: quote?.market }); toast('Added to watchlist', 'success'); } catch (e) { toast(e.message, e.status === 409 ? 'info' : 'error'); } }
    else if (a === 'compare') openCompare();
  });
  const openCompare = () => openCompareDialog({ symbol, market });
  load().then(sideCards);
  return () => { disposed = true; ai.destroy(); window.removeEventListener('tl:orders', onOrdersEvt); stopLive(); chart?.dispose(); cmp?.remove(); };
}

export function registerMarketRoutes(route) {
  route('/dashboard', { title: 'Dashboard', view: dashboardView });
  marketRoutes(route, '/overview', { title: 'Market Overview', view: overviewView });
  marketRoutes(route, '/analysis/:symbol?', { title: 'Market Analysis', view: analysisView }, { symbolParam: 'symbol' });
}
