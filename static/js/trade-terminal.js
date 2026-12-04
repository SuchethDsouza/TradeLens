// Paper Trading terminal — ONE page: instrument header, chart (timeframes, chart types, indicators, drawings, compare) and a
// compact order panel. It stays on this page (no jump to Market Analysis). Orders go through the existing /trading/orders API;
// every price is validated again by the server and fills happen at the server price. Nothing here changes trading rules.
import { api, qstr } from './api.js';
import { state } from './auth.js';
import { go } from './router.js';
import { html, raw, render, qs, qsa, on, section, empty, errorBox, skeleton, money, num, qty, cls, signed, marketBadge, symLabel, toast, modal, confirmDialog, uuid, setBusy } from './ui.js';
import { logo } from './logos.js';
import { instrumentSearch, quoteStrip, pageHead } from './components.js';
import { openCompareDialog } from './compare.js';
import { PriceChart, OVERLAY_LIST, compareChart } from './charts.js';
import { ChartTrading } from './chart-trading.js';
import { protectionDialog, projectPnl } from './protection.js';
import { MARKETS, OTHER_LABEL, mpath, symPath, marketOfSymbol } from './market-context.js';
import { POPULAR } from './market.js';

const TFS = ['1m', '5m', '15m', '1h', '4h', '1D', '1W', '1M'];
/** Lot size per market: 1 lot = 25 shares for stocks (Indian and US), 1 whole token for crypto. Change it here only. */
export const LOT_SIZE = { STOCK: 25, US: 25, CRYPTO: 1 };

/** Price a take-profit / stop-loss must sit at so the position ends with `pnl` after fees (inverse of projectPnl). */
export function levelFromAmount(qty, entry, pnl, feeRate, short) {
  return short ? (qty * entry * (1 - feeRate) - pnl) / (qty * (1 + feeRate)) : (pnl + qty * entry * (1 + feeRate)) / (qty * (1 - feeRate));
}
/** Which order type a "when price is" level means, given the side and the current price. */
export function orderTypeFor(side, level, current) {
  if (side === 'BUY') return level < current ? 'LIMIT' : 'STOP';    // buy lower = limit, buy on a break higher = stop
  return level > current ? 'LIMIT' : 'STOP';                        // sell higher = limit, sell on a break lower = stop
}

export function tradeTerminalView({ el, params, market }) {
  const M = MARKETS[market];
  if (!params.symbol) {
    render(el, html`${pageHead('Paper Trading', `Simulated ${M.short} market orders with virtual money — chart and order panel on one page.`, html`<span class="sim-tag">Virtual money only</span>`)}
      <div class="card"><div id="tt-s"></div><h3 class="mt">Popular</h3><div class="row mt">${POPULAR[market].filter(([s]) => !s.startsWith('^')).map(([s, n]) => html`<a class="chip" href="#${mpath(market, '/trade/' + encodeURIComponent(s))}">${n} <span class="muted">${symLabel(s)}</span></a>`)}</div></div>`);
    instrumentSearch(qs('#tt-s', el), { market, onSelect: (i) => go(mpath(market, '/trade/' + encodeURIComponent(i.symbol))) }).focus();
    return;
  }
  const symbol = params.symbol.toUpperCase();
  if (symbol.startsWith('^')) { render(el, html`${pageHead('Paper Trading')}<div class="card">${empty('Indices cannot be traded', 'Pick a stock from the search.')}</div>`); return; }
  const stockMkt = M.stocks;   // Indian or US equities: whole shares, polled prices, market hours
  const LOT = LOT_SIZE[market] || 1;   // shares (or tokens) in one lot

  // ---- state
  let tf = state.user?.profile.defaultTimeframe || '15m', type = 'candles', tool = null;
  const overlays = new Set(JSON.parse(localStorage.getItem('tl-overlays') || '["sma20"]'));
  let chart = null, ws = null, wsGen = 0, pollTimer = null, disposed = false, cmp = null;
  let quote = null, accounts = [], positions = [], reqId = uuid();
  const P = { product: market === 'STOCK' && localStorage.getItem('tl-product') === 'MIS' ? 'MIS' : 'CNC', oneClick: localStorage.getItem('tl-oneclick') === '1', side: 'BUY', unit: 'qty', qty: '', whenOn: false, price: '', tpslOn: false, tpslMode: 'price', tp: '', sl: '', tpA: '', slA: '' };

  render(el, html`<div id="tt-head"></div><div id="tt-warn"></div>
    <div class="terminal mt"><div class="card tt-chart"><div class="toolbar" id="tt-bar"></div><div class="chart-box" id="tt-chart"></div><div id="tt-note" class="muted" style="font-size:12px;margin-top:6px"></div></div>
      <div class="card op" id="op" aria-label="Order panel">${skeleton(8)}</div></div>
    <div class="grid g2 mt"><div class="card"><div class="card-head"><h2>Open positions</h2></div><div id="t-pos"></div></div><div class="card"><div class="card-head"><h2>Pending orders</h2></div><div id="t-pend"></div></div></div>`);

  // ---- chart toolbar
  const bar = qs('#tt-bar', el);
  const mountSearch = () => instrumentSearch(qs('#tt-sw', el), { market, onSelect: (i) => go(mpath(market, '/trade/' + encodeURIComponent(i.symbol))), placeholder: 'Switch instrument…' });
  const drawBar = () => { render(bar, html`<div class="search" id="tt-sw" style="width:230px"></div>
    <div class="seg" role="group" aria-label="Timeframe">${TFS.map((t) => html`<button data-tf="${t}" aria-pressed="${t === tf}">${t}</button>`)}</div>
    <div class="seg" role="group" aria-label="Chart type">${[['candles', 'Candles'], ['line', 'Line'], ['area', 'Area']].map(([k, l]) => html`<button data-type="${k}" aria-pressed="${k === type}">${l}</button>`)}</div>
    <details><summary class="btn btn-ghost btn-sm" style="list-style:none;cursor:pointer">Indicators ▾</summary><div class="card" style="position:absolute;z-index:10;margin-top:4px">${OVERLAY_LIST.map((o) => html`<label style="display:flex;gap:8px;color:var(--text)"><input type="checkbox" data-ov="${o.id}" ${overlays.has(o.id) ? raw('checked') : ''}> <span style="color:${o.color}">●</span> ${o.label}</label>`)}<label style="display:flex;gap:8px;color:var(--text)"><input type="checkbox" data-vol checked> Volume</label></div></details>
    <div class="seg" role="group" aria-label="Drawing tools">${[['trend', '╱ Trend'], ['hline', '— H-line'], ['vline', '| V-line'], ['rect', '▭ Box']].map(([k, l]) => html`<button data-tool="${k}" aria-pressed="${tool === k}" title="Click on the chart to draw">${l}</button>`)}</div>
    <button class="btn btn-ghost btn-sm" data-act="undo">Undo</button><button class="btn btn-ghost btn-sm" data-act="clear">Clear drawings</button>
    <button class="btn btn-ghost btn-sm" data-act="compare">Compare…</button>`); mountSearch(); };
  drawBar();
  const setNote = (t) => { const n = qs('#tt-note', el); if (n) n.textContent = t || ''; };

  // ---- header (like the analysis header, but Trade just jumps to the order panel)
  const header = () => render(qs('#tt-head', el), html`<div class="card"><div class="row spread"><div><h1 style="margin:0" class="sym-h1">${logo(quote.symbol, quote.name, '', 34)}${symLabel(quote.symbol)} ${marketBadge(quote.market)}</h1>${quoteStrip(quote)}</div>
    <div class="row"><button class="btn btn-buy" data-act="focus">Trade</button><button class="btn btn-ghost" data-act="watch">★ Watchlist</button><button class="btn btn-ghost" data-act="alert">🔔 Alert</button></div></div>
    ${stockMkt ? html`<div class="hint" style="margin-top:6px">Yahoo Finance data can be delayed and is polled, not streamed. ${quote.note || ''}</div>` : html`<div class="hint" id="tt-live" style="margin-top:6px">24h statistics from Binance.</div>`}</div>`);

  // ---- helpers for the order panel
  const acct = () => accounts.find((a) => a.market === quote.market);
  const posOf = () => positions.find((p) => p.symbol === quote.symbol) || null;
  // ---- Intraday (MIS): Indian market only. Margin = value / leverage; cheaper brokerage; auto square-off at the cut-off (IST).
  const canMis = market === 'STOCK';
  const mis = () => canMis && P.product === 'MIS';
  const icfg = () => acct()?.intraday || { leverage: '5', feeRate: '0.0003', feeCap: '20', cutoff: '15:20' };
  const levX = () => (mis() ? Number(icfg().leverage) || 5 : 1);
  const feeRt = () => (mis() ? Number(icfg().feeRate) : Number(acct().feeRate));
  const feeOf = (value) => (mis() ? Math.min(value * feeRt(), Number(icfg().feeCap)) : value * feeRt());
  /** Cash needed to open `q` shares at `px`: margin (value / leverage) + fee. Invest: the full value + fee. */
  const needFor = (q, px) => (q * px) / levX() + feeOf(q * px);
  const istNow = () => { const f = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Kolkata', weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).formatToParts(new Date()); const g = (t) => f.find((x) => x.type === t)?.value; return { wd: g('weekday'), mins: Number(g('hour')) * 60 + Number(g('minute')) }; };
  const pastCutoff = () => { const [h, m] = icfg().cutoff.split(':').map(Number), n = istNow(); return !['Sat', 'Sun'].includes(n.wd) && n.mins >= h * 60 + m; };
  const cutoffLabel = () => { const [h, m] = icfg().cutoff.split(':').map(Number); return `${((h + 11) % 12) + 1}:${String(m).padStart(2, '0')} ${h >= 12 ? 'PM' : 'AM'} IST`; };
  const heldProduct = () => { const p = posOf(); return p ? (p.product || 'CNC') : null; };
  /** Shares the user already owns under Invest (long-term holding). Invest can only SELL these; selling first needs Intraday. */
  const investOwn = () => { const p = posOf(); return p && p.side !== 'SHORT' && (p.product || 'CNC') === 'CNC' ? Number(p.quantity) : 0; };
  const sellBlocked = () => !mis() && investOwn() <= 0;   // no selling without a holding, in every market (only Indian Intraday can sell first)
  const oppSize = () => { const p = posOf(); return p && ((P.side === 'SELL' && p.side !== 'SHORT') || (P.side === 'BUY' && p.side === 'SHORT')) ? Number(p.quantity) : 0; };
  const fmt = (v) => (v == null || !isFinite(v) ? '—' : Number(v).toLocaleString(quote.currency === 'INR' ? 'en-IN' : 'en-US', { minimumFractionDigits: 2, maximumFractionDigits: Number(v) < 1 ? 6 : 2 }));
  const unitName = () => (P.unit === 'lots' ? 'Lot(s)' : stockMkt ? 'Share(s)' : symbol.replace(/USDT$/, ''));
  const qtyNum = () => { const n = Number(P.qty); return n > 0 ? n * (P.unit === 'lots' ? LOT : 1) : 0; };
  const qtyStr = () => (P.unit === 'lots' ? String(Number((Number(P.qty) * LOT).toFixed(8))) : P.qty.trim());
  const unitWord = (n) => (stockMkt ? (n === 1 ? 'share' : 'shares') : symbol.replace(/USDT$/, ''));
  /** "1 lot = 25 shares" plus, once a quantity is typed, what that comes to ("10 lots = 250 shares"). */
  const lotHint = () => { const n = Number(P.qty), base = `1 lot = ${num(LOT, 8)} ${unitWord(LOT)}`; return n > 0 && /^\d+$/.test(String(P.qty).trim()) ? `${base} · ${num(n, 0)} lot${n === 1 ? '' : 's'} = ${num(n * LOT, 8)} ${unitWord(n * LOT)}` : base; };
  const levelPx = () => (P.whenOn ? Number(P.price) : Number(quote.price));
  const otype = () => (!P.whenOn ? 'MARKET' : orderTypeFor(P.side, Number(P.price), Number(quote.price)));
  const roundPx = (v) => Number(v.toFixed(stockMkt ? 2 : 6));
  /** Take-profit / stop-loss prices from the panel (either typed as prices or derived from the amounts typed). */
  function levels(qty, px, short, fr) {
    if (P.tpslMode === 'price') return { tp: Number(P.tp) || 0, sl: Number(P.sl) || 0 };
    const tpA = Number(P.tpA), slA = Number(P.slA);
    return { tp: tpA > 0 && qty > 0 ? roundPx(levelFromAmount(qty, px, tpA, fr, short)) : 0, sl: slA > 0 && qty > 0 ? roundPx(levelFromAmount(qty, px, -slA, fr, short)) : 0 };
  }

  const marketClosed = () => stockMkt && !!quote && (quote.marketOpen === false || quote.isDelayed === true);
  /** Client-side mirror of the server rules, so the user sees the reason (and the maximum) before anything is sent.
   *  Returns an error message, or '' when the order looks valid. The server re-checks everything. */
  function validateOrder() {
    const a = acct(), raw = String(P.qty).trim();
    if (mis() && heldProduct() === 'CNC') return `You already hold ${symLabel(quote.symbol)} as an Invest holding — sell it first before trading it intraday.`;
    if (canMis && !mis() && heldProduct() === 'MIS') return `You already hold ${symLabel(quote.symbol)} as an intraday position — close it before buying it under Invest.`;
    if (!raw) return 'Enter a quantity.';
    if (!/^\d+(\.\d+)?$/.test(raw)) return 'Quantity must be a plain positive number (digits only, no signs or letters).';
    if (P.unit === 'lots' && !/^\d+$/.test(raw)) return 'Lots must be a whole number.';
    const q = qtyNum();
    if (!(q > 0)) return 'Quantity must be greater than zero.';
    if (stockMkt && !Number.isInteger(q)) return 'Stocks trade in whole shares — enter a whole-number quantity.';
    if (!stockMkt && (raw.split('.')[1] || '').length > 8) return 'Quantity can have at most 8 decimal places.';
    const cap = Number(a.maxOrderQty || 0);
    if (cap && q > cap) return `The maximum quantity per order is ${cap.toLocaleString('en-US')} ${stockMkt ? 'shares' : symbol.replace(/USDT$/, '')}.`;
    if (P.whenOn && !/^\d+(\.\d+)?$/.test(String(P.price).trim())) return 'Enter a valid price for “When Price is”.';
    if (P.whenOn && !(Number(P.price) > 0)) return 'The order price must be greater than zero.';
    const px = levelPx() > 0 ? levelPx() : Number(quote.price), opp = oppSize(), opens = q - Math.min(q, opp);
    if (!mis() && P.side === 'SELL') {   // Invest / spot: only what you already own can be sold (market or "when price is", at any price)
      const own = investOwn();
      if (q > own) { const unit = stockMkt ? 'share(s)' : 'coin(s)'; return own > 0 ? `You can sell at most ${num(own, 8)} ${unit} — that's what you hold.${canMis ? ' To sell without owning, switch to Intraday.' : ''}` : `You don't own ${symLabel(quote.symbol)}, so you can't sell it. Buy it first${canMis ? ', or switch to Intraday to sell first and buy back the same day' : ' — short selling is not available in this market'}.`; }
    }
    if (mis() && opens > 0 && pastCutoff()) return `Intraday orders that open a position are not accepted after ${cutoffLabel()} — positions are squared off automatically. You can still close an open position.`;
    if (opens > 0) {   // opening / adding (also a short) needs cash for margin (intraday) or value (delivery) + fee
      const fr = feeRt(), lv = levX(), need = needFor(opens, px), cash = Number(a.cash);
      if (need > cash) {
        const mx = stockMkt ? Math.floor(cash / (px * (1 / lv + fr))) : Math.floor((cash / (px * (1 + fr))) * 1e8) / 1e8, mxLots = Math.floor(mx / LOT);
        return `Insufficient funds: this needs ${money(need, quote.currency)}${mis() ? ' margin' : ''} but only ${money(cash, quote.currency)} is available. You can afford at most ${num(mx, 8)} ${unitName() === 'Lot(s)' ? 'share(s)' : unitName()}${P.unit === 'lots' ? ` (${mxLots} lot${mxLots === 1 ? '' : 's'})` : ''}${opp ? ` beyond your ${num(opp, 8)} position` : ''} at this price.`;
      }
    }
    return '';
  }

  function drawPanel() {
    const box = qs('#op', el); if (!box) return;
    if (!quote || !accounts.length) { render(box, skeleton(8)); return; }
    if (sellBlocked() && P.side === 'SELL') P.side = 'BUY';   // Invest with nothing owned: SELL is not offered
    const opp = oppSize(), buy = P.side === 'BUY', sw = (key, on, off = false) => html`<button type="button" class="sw" role="switch" aria-checked="${on}" data-sw="${key}" ${off ? raw('disabled') : ''}><i></i></button>`;
    render(box, html`
      ${canMis ? html`<div class="seg op-unit op-product" role="group" aria-label="Product type" style="margin-bottom:8px"><button type="button" data-product="CNC" aria-pressed="${!mis()}" title="Invest: pay the full value and hold as long as you like. You can only sell shares you already own.">Invest</button><button type="button" data-product="MIS" aria-pressed="${mis()}" title="Intraday (MIS): trade with margin, auto square-off before the close">Intraday</button></div>
      ${mis() ? html`<div class="op-box intraday-box" id="op-intraday"><div class="op-row"><b>Intraday · ${levX()}x margin</b><span class="badge warn">MIS</span></div><div class="hint" style="margin:4px 0 0">Pay only 1/${levX()} of the order value as margin. Brokerage ${(Number(icfg().feeRate) * 100).toFixed(2)}% (max ${money(icfg().feeCap, quote.currency)}) per order. Open positions are <b>squared off automatically at ${cutoffLabel()}</b>, and a loss of ${num(Number(icfg().marginCallPct || 90), 0)}% of the margin triggers an immediate exit.</div><div class="hint" id="op-margin-line" style="margin:6px 0 0"></div></div>` : ''}` : ''}
      <div class="op-row"><label>One Click Order</label>${sw('oneClick', P.oneClick)}</div>
      ${P.oneClick ? html`<div class="hint" style="margin:-6px 0 10px">One-click ON: pressing SELL or BUY places the order immediately, with no confirmation.</div>` : ''}
      <div class="op-sides" role="group" aria-label="Side"><button type="button" class="sell" data-side="SELL" aria-pressed="${!buy}" ${sellBlocked() ? raw(canMis ? 'disabled title="You do not own this share under Invest. Buy it first, or switch to Intraday to sell first."' : 'disabled title="You do not own this. Buy it first — short selling is not available in this market."') : ''}><small>SELL</small><b data-px>${fmt(quote.price)}</b></button><button type="button" class="buy" data-side="BUY" aria-pressed="${buy}"><small>BUY</small><b data-px>${fmt(quote.price)}</b></button></div>
      <div class="seg op-unit" role="group" aria-label="Unit"><button type="button" data-unit="qty" aria-pressed="${P.unit === 'qty'}">Quantity</button><button type="button" data-unit="lots" aria-pressed="${P.unit === 'lots'}">Lots</button></div>
      <div class="op-amt"><div class="row" style="gap:6px;flex-wrap:nowrap"><input id="op-qty" aria-label="Order quantity" aria-describedby="op-err" inputmode="decimal" autocomplete="off" placeholder="${stockMkt ? '10' : '0.01'}" value="${P.qty}"><span class="op-unit-name">${unitName()}</span></div></div>
      <div id="op-err" class="op-err" role="alert" aria-live="assertive" hidden></div>
      ${P.unit === 'lots' ? html`<div class="hint" id="op-lot-hint">${lotHint()}</div>` : ''}
      <div class="op-row muted" style="margin-top:8px"><span id="op-req"></span><b id="op-pct"></b></div>
      <input type="range" id="op-slider" min="0" max="100" step="1" value="0" aria-label="${opp ? 'Percent of position' : 'Percent of available cash'}">
      <div class="op-box">
        <div class="op-row"><b>${buy ? 'Buy' : 'Sell'} When Price is</b>${sw('whenOn', P.whenOn)}</div>
        ${P.whenOn ? html`<div class="op-amt"><label for="op-price">Price (${quote.currency})</label><input id="op-price" inputmode="decimal" autocomplete="off" value="${P.price}"></div>
          <div class="hint" id="op-wtype"></div><div class="op-row" style="margin-top:6px"><span class="muted">Current price:</span><b data-px>${fmt(quote.price)}</b></div>` : ''}
      </div>
      <div class="op-box">
        <div class="op-row"><b>TP/SL</b>${opp ? html`<span class="hint" style="margin:0">only for orders that open a position</span>` : sw('tpslOn', P.tpslOn)}</div>
        ${!opp && P.tpslOn ? html`<div class="seg op-unit" role="group" aria-label="TP/SL input"><button type="button" data-tm="price" aria-pressed="${P.tpslMode === 'price'}">Price</button><button type="button" data-tm="amount" aria-pressed="${P.tpslMode === 'amount'}">Amount</button></div>
          <div class="hint">Final amounts may differ from the input values.</div>
          <div class="op-amt"><label for="op-tp">${P.tpslMode === 'price' ? 'Take Profit Level' : `Profit to take (${quote.currency})`}</label><input id="op-tp" inputmode="decimal" autocomplete="off" value="${P.tpslMode === 'price' ? P.tp : P.tpA}"></div><div class="hint" id="op-tp-est"></div>
          <div class="op-amt"><label for="op-sl">${P.tpslMode === 'price' ? 'Stop Loss Level' : `Loss to accept (${quote.currency})`}</label><input id="op-sl" inputmode="decimal" autocomplete="off" value="${P.tpslMode === 'price' ? P.sl : P.slA}"></div><div class="hint" id="op-sl-est"></div>` : ''}
      </div>
      <button type="button" class="op-place ${buy ? 'buy' : 'sell'}" id="op-place"><span>Place ${buy ? 'Buy' : 'Sell'} Order at<b id="op-place-px"></b></span><span aria-hidden="true">↗</span></button>
      <div id="op-est" class="hint" aria-live="polite" style="margin-top:8px"></div>
      <p class="hint">Available: <b>${money(acct().cash, acct().currency)}</b> · ${mis() ? `Fee ${(feeRt() * 100).toFixed(2)}% (max ${money(icfg().feeCap, quote.currency)}) per order. Selling first opens an intraday <b>short</b>.` : `Fee ${(Number(acct().feeRate) * 100).toFixed(2)}% per trade. ${canMis ? 'Invest: you can only sell shares you already own. To sell first, use <b>Intraday</b>.' : `You can only sell ${stockMkt ? 'shares' : 'coins'} you already hold. Short selling and intraday are not available here.`}`}</p>`);
    calc(); applyErr();
  }

  /** Re-computes every derived number WITHOUT re-rendering the inputs (so typing is never interrupted). */
  function calc() {
    if (!quote || !qs('#op-place', el)) return;
    const a = acct(), fr = feeRt(), qty = qtyNum(), px = levelPx(), opp = oppSize(), p = posOf();
    qsa('[data-px]', el).forEach((n) => { n.textContent = fmt(quote.price); });
    qs('#op-place-px', el).textContent = ' ' + fmt(P.whenOn && px > 0 ? px : quote.price);
    if (P.whenOn) { const w = qs('#op-wtype', el); if (w) w.textContent = px > 0 ? (otype() === 'LIMIT' ? `Limit order — fills at ${fmt(px)} or better.` : `Stop order — triggers when the price ${P.side === 'BUY' ? 'rises to' : 'falls to'} ${fmt(px)}, then fills at market.`) : 'Enter the price for this order.'; }
    const closing = Math.min(qty, opp), opens = qty - closing, fee = feeOf(qty * (px || Number(quote.price)));
    const refPx = px > 0 ? px : Number(quote.price);
    qs('#op-req', el).innerHTML = opens > 0 ? `${mis() ? 'Required margin' : 'Required cash'} <b>${money(needFor(opens, refPx), quote.currency)}</b>` : qty > 0 && opp ? 'Closes your position — no extra cash needed' : 'Required cash <b>—</b>';
    const base = opp ? opp : Number(a.cash) / (refPx * (1 / levX() + fr));
    const pctv = qty > 0 && base > 0 ? Math.min(100, (qty / base) * 100) : 0;
    qs('#op-pct', el).textContent = pctv ? pctv.toFixed(pctv < 10 ? 2 : 1) + '%' : '0%'; qs('#op-slider', el).value = String(Math.round(pctv));
    // TP/SL projections (only when this order opens a position)
    if (!opp && P.tpslOn) {
      const short = P.side === 'SELL', { tp, sl } = levels(qty, refPx, short, fr), cur = quote.currency;
      const line = (id, lvl, label, good) => { const n = qs(id, el); if (!n) return; if (!lvl || !qty) { n.textContent = `Estimated ${label}: ${money(0, cur)}`; return; }
        const wrong = good ? (short ? lvl >= refPx : lvl <= refPx) : (short ? lvl <= refPx : lvl >= refPx);   // TP must be on the profit side of the entry, SL on the loss side
        if (wrong) { n.innerHTML = `<span class="neg">${good ? 'Take profit' : 'Stop loss'} must be ${(good ? !short : short) ? 'above' : 'below'} ${fmt(refPx)}</span>`; return; }
        const r = projectPnl(qty, refPx, lvl, fr, short); n.innerHTML = `Estimated ${label}: <b class="${good ? 'pos' : 'neg'}">${signed(r.toFixed(2), cur)}</b>${P.tpslMode === 'amount' ? ` · level ${fmt(lvl)}` : ''}`; };
      line('#op-tp-est', tp, 'Profit', true); line('#op-sl-est', sl, 'Loss', false);
    }
    const ml = qs('#op-margin-line', el);
    if (ml) ml.innerHTML = opens > 0 ? `Exposure <b>${money(opens * refPx, quote.currency)}</b> · margin <b>${money((opens * refPx) / levX(), quote.currency)}</b> (${levX()}x)` : `Exposure up to <b>${money(Number(a.cash) * levX(), quote.currency)}</b> with your available cash`;
    const est = [];
    if (qty > 0) { est.push(`Order value <b>${money(qty * refPx, quote.currency)}</b>`, `fee ≈ ${money(fee, quote.currency)}`); if (closing > 0 && p) { const r = (refPx - Number(p.avgEntryPrice)) * closing * (p.side === 'SHORT' ? -1 : 1); est.push(`closes ${num(closing, 8)} of your ${p.side.toLowerCase()} · result ≈ <b class="${r >= 0 ? 'pos' : 'neg'}">${signed(r.toFixed(6), quote.currency)}</b> before fees`); } }
    qs('#op-est', el).innerHTML = est.join(' · ');
  }

  // ---- placing an order
  let errMsg = '';   // survives the panel being redrawn by price polling
  const qtyProblem = (m) => /quantit|lots|shares|units|funds|decimal places|whole/i.test(m);
  function applyErr() {
    const e = qs('#op-err', el), qi = qs('#op-qty', el), bad = !!errMsg && qtyProblem(errMsg);
    if (e) { e.textContent = errMsg ? '⚠ ' + errMsg : ''; e.hidden = !errMsg; }
    qi?.closest('.op-amt')?.classList.toggle('invalid', bad);
    if (qi) { if (bad) qi.setAttribute('aria-invalid', 'true'); else qi.removeAttribute('aria-invalid'); }
  }
  const err = (m) => { errMsg = m || ''; if (!qs('#op-err', el)) { if (m) toast(m, 'warn'); return; } applyErr(); if (m && qtyProblem(m)) qs('#op-qty', el)?.focus({ preventScroll: true }); };
  let placing = false;
  async function place() {
    if (placing) return;   // a double click can never send two orders
    err('');
    const bad = validateOrder(); if (bad) return err(bad);
    const amt = qtyNum();
        const ot = otype(), px = levelPx(), short = P.side === 'SELL', lv = !oppSize(), fr = feeRt(), where = ot === 'MARKET' ? 'the current price' : 'your order price';
    let sl = 0, tp = 0;
    if (lv && P.tpslOn) { ({ tp, sl } = levels(amt, px, short, fr));
      if (sl && !(sl > 0 && (short ? sl > px : sl < px))) return err(`Stop-loss must be a price ${short ? 'above' : 'below'} ${where} (${px}).`);
      if (tp && !(tp > 0 && (short ? tp < px : tp > px))) return err(`Take-profit must be a price ${short ? 'below' : 'above'} ${where} (${px}).`);
      if (sl && tp && (short ? tp >= sl : sl >= tp)) return err(short ? 'Take-profit must be below the stop-loss for a short.' : 'Stop-loss must be below take-profit.'); }
    if (!P.oneClick) {
      const ok = await confirmDialog(`Confirm ${mis() ? 'INTRADAY ' : ''}${short && lv ? 'SELL (short)' : P.side} order`, html`<p><b>${P.side} ${qtyStr()} ${symLabel(quote.symbol)}</b> · ${ot}${ot !== 'MARKET' ? ' @ ' + P.price : ''}</p><p>Estimated value ${money(amt * px, quote.currency)} (virtual money).${ot === 'MARKET' ? ' The final price is set by the server when the order executes.' : ''}</p>${mis() ? html`<p><span class="badge warn">INTRADAY · MIS</span> Margin blocked ≈ <b>${money(needFor(amt, px), quote.currency)}</b> for ${money(amt * px, quote.currency)} exposure (${levX()}x). Unless you close it earlier, the position is <b>squared off automatically at ${cutoffLabel()}</b>.</p>` : ''}${short && lv ? html`<p class="muted">This opens a <b>short</b>: you profit if the price falls and lose if it rises. The order value is held as collateral until you buy back.</p>` : ''}${sl || tp ? html`<p>${sl ? html`Stop-loss <b class="neg">${sl}</b>` : ''}${sl && tp ? ' · ' : ''}${tp ? html`Take-profit <b class="pos">${tp}</b>` : ''} — the whole position is sold automatically when the server price reaches a level.</p>` : ''}`, { confirmText: `Place ${P.side.toLowerCase()} order` });
      if (!ok) return;
    }
    const btn = qs('#op-place', el); setBusy(btn, true, 'Placing…'); placing = true;
    try {
      const r = await api.post('/trading/orders', { symbol: quote.symbol, side: P.side, order_type: ot, quantity: qtyStr(), limit_price: ot === 'MARKET' ? undefined : String(P.price), product: mis() ? 'MIS' : undefined, stop_loss: sl ? String(sl) : undefined, take_profit: tp ? String(tp) : undefined, client_request_id: reqId });
      reqId = uuid(); const o = r.order;
      toast(o.status === 'FILLED' ? `${o.side} ${qty(o.quantity)} ${symLabel(o.symbol)} filled at ${num(o.executedPrice, 8)}${o.note ? ' — ' + o.note : ''}` : (o.note && o.note.startsWith('Queued') ? `Market closed — order queued as pending. It will execute when the market opens.` : `Order placed (${o.status.toLowerCase()})`), 'success', 7000);
      Object.assign(P, { qty: '', price: '', tp: '', sl: '', tpA: '', slA: '' });
      await refreshAll();
    } catch (ex) {
      if (ex.status && ex.status < 500) reqId = uuid();   // keep the id after a network failure so a retry can never double-submit
      drawPanel(); err(ex.message);
    } finally { placing = false; }
  }

  // ---- positions / pending orders / accounts (also feeds the chart's order lines)
  async function refreshAll() {
    if (disposed) return;
    const [pos, ord, acc] = await Promise.allSettled([api.get('/portfolio/positions' + qstr({ market }), { silent: true }), api.get('/orders' + qstr({ status: 'PENDING', page_size: 50, market }), { silent: true }), api.get('/trading/accounts', { silent: true })]);
    if (disposed) return;
    if (pos.status === 'fulfilled') positions = pos.value.items;
    if (acc.status === 'fulfilled') accounts = acc.value;
    renderTables(pos.status === 'fulfilled' ? pos.value.items : null, ord.status === 'fulfilled' ? ord.value.items : null);
    if (ord.status === 'fulfilled') chart?.trading?.setState({ position: posOf(), orders: ord.value.items.filter((o) => o.symbol === quote?.symbol) });
    if (quote) drawPanel();
  }
  function renderTables(rows, pend) {
    if (rows) render(qs('#t-pos', el), rows.length ? html`<div class="table-wrap"><table><thead><tr><th>Symbol</th><th class="num">Qty</th><th class="num">P&L</th><th class="num" title="Stop-loss / take-profit">SL / TP</th><th></th></tr></thead><tbody>${rows.map((p) => html`<tr><td><a href="#${symPath('trade', p.symbol)}">${symLabel(p.symbol)}</a>${p.side === 'SHORT' ? html` <span class="badge neg">SHORT</span>` : ''}${p.product === 'MIS' ? html` <span class="badge warn" title="Intraday · ${p.leverage}x · margin ${p.margin} · auto square-off ${p.autoSquareOff} IST">MIS ${p.leverage}x</span>` : ''}</td><td class="num">${qty(p.quantity)}</td><td class="num ${cls(p.unrealizedPnl)}">${signed(p.unrealizedPnl, p.currency)}</td><td class="num" style="font-size:12px"><span class="neg">${p.stopLoss ? num(p.stopLoss, 8) : '—'}</span> / <span class="pos">${p.takeProfit ? num(p.takeProfit, 8) : '—'}</span></td><td class="nowrap"><button class="btn btn-ghost btn-sm" data-protect="${p.symbol}">SL/TP</button> <button class="btn btn-ghost btn-sm" data-close="${p.symbol}">Close</button></td></tr>`)}</tbody></table></div>` : empty('No open positions'));
    if (pend) render(qs('#t-pend', el), pend.length ? html`<div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Order</th><th class="num">Trigger</th><th></th></tr></thead><tbody>${pend.map((o) => html`<tr><td>${symLabel(o.symbol)}</td><td class="${o.side === 'BUY' ? 'pos' : 'neg'}">${o.side} ${o.orderType} ${qty(o.quantity)}${o.product === 'MIS' ? html` <span class="badge warn">MIS</span>` : ''}</td><td class="num">${num(o.limitPrice, 8)}</td><td><button class="btn btn-ghost btn-sm" data-cancel="${o.id}">Cancel</button></td></tr>`)}</tbody></table></div><p class="hint">Checked by the server every few seconds — even when this page is closed.</p>` : empty('No pending orders'));
  }

  // ---- chart + live data
  async function load() {
    stopLive(); chart?.dispose(); chart = null; render(qs('#tt-chart', el), skeleton(8));
    const [q, h] = await Promise.allSettled([api.get('/market/quote/' + encodeURIComponent(symbol)), api.get(`/market/history/${encodeURIComponent(symbol)}${qstr({ timeframe: tf, limit: 500 })}`)]);
    if (disposed) return;
    if (q.status === 'fulfilled') {
      quote = q.value; header();
      if (marketClosed()) render(qs('#tt-warn', el), html`<div class="alert warn mt">The ${M.short} market is closed (or this price is delayed). <b>Orders you place now are queued as pending</b> and execute automatically at the market price when the market opens.</div>`);
      await refreshAll(); drawPanel();
    } else if (!quote) { render(qs('#tt-head', el), html`<div class="card">${errorBox(q.reason.message)}</div>`); qs('[data-retry]', el)?.addEventListener('click', load); render(qs('#op', el), empty('Order panel unavailable', 'The price could not be loaded.')); }
    if (h.status === 'rejected') { render(qs('#tt-chart', el), html`<div style="padding:20px">${errorBox(h.reason.message)}</div>`); qs('#tt-chart [data-retry]', el)?.addEventListener('click', load); setNote(''); return; }
    render(qs('#tt-chart', el), '');
    chart = new PriceChart(qs('#tt-chart', el), { storageKey: `${symbol}:${tf}` });
    chart.type = type; chart.setType(type); chart.overlays = new Set(overlays);
    chart.setData(h.value.candles); chart.setOverlays(overlays); chart.setTool(tool);
    setNote([h.value.note, `${h.value.candles.length} candles · ${h.value.source}`, tool && tool !== 'hline' ? 'Click two points on the chart to draw.' : ''].filter(Boolean).join(' · '));
    api.post('/market/recent', { symbol, name: symbol }).catch(() => {});
    if (quote) {   // order / position / SL / TP lines on the chart; drag levels, × to cancel
      chart.trading = new ChartTrading(chart, { symbol: quote.symbol, market: quote.market, currency: quote.currency, onChange: refreshAll, getProduct: () => (mis() ? 'MIS' : undefined) });
      if (quote.price != null) chart.trading.setLast(quote.price);
      chart.trading.setState({ position: posOf(), orders: [] }); refreshAll();
    }
    startLive();
  }
  function stopLive() { wsGen++; if (ws) { ws.onclose = null; ws.close(); ws = null; } clearInterval(pollTimer); }
  function startLive() {
    if (!stockMkt) {   // Binance WebSocket relayed by the server
      const gen = ++wsGen, proto = location.protocol === 'https:' ? 'wss' : 'ws';
      const open = () => {
        if (disposed || gen !== wsGen) return;
        ws = new WebSocket(`${proto}://${location.host}/api/market/crypto/stream?symbol=${encodeURIComponent(symbol)}&timeframe=${tf}`);
        ws.onmessage = (m) => { const ev = JSON.parse(m.data), live = qs('#tt-live', el);
          if (ev.type === 'candle') { chart?.update({ time: ev.time, open: ev.open, high: ev.high, low: ev.low, close: ev.close, volume: ev.volume }); if (quote) { quote.price = String(ev.close); calc(); } if (live) live.textContent = '● Live — Binance WebSocket'; }
          else if (ev.type === 'status' && live) live.textContent = ev.state === 'connected' ? '● Live — Binance WebSocket' : ev.state === 'failed' ? 'Live stream unavailable — showing REST data' : 'Reconnecting to Binance…'; };
        ws.onclose = () => { if (!disposed && gen === wsGen) { const live = qs('#tt-live', el); if (live) live.textContent = 'Stream interrupted — retrying…'; setTimeout(open, 4000); } };
      }; open();
    }
    pollTimer = setInterval(async () => { try { const q = await api.get('/market/quote/' + encodeURIComponent(symbol), { silent: true }); quote = q; header(); if (q.price != null) chart?.trading?.setLast(q.price); calc(); } catch { /* keep last */ } }, stockMkt ? 20000 : 15000);
  }

  // ---- events
  const redraw = () => { drawPanel(); };
  on(el, 'click', '[data-tf]', (_, b) => { tf = b.dataset.tf; drawBar(); load(); });
  on(el, 'click', '[data-type]', (_, b) => { type = b.dataset.type; chart?.setType(type); qsa('[data-type]', el).forEach((x) => x.setAttribute('aria-pressed', String(x === b))); });
  on(el, 'change', '[data-ov]', (_, c) => { c.checked ? overlays.add(c.dataset.ov) : overlays.delete(c.dataset.ov); localStorage.setItem('tl-overlays', JSON.stringify([...overlays])); chart?.setOverlays(overlays); });
  on(el, 'change', '[data-vol]', (_, c) => chart?.setVolume(c.checked));
  on(el, 'click', '[data-tool]', (_, b) => { tool = tool === b.dataset.tool ? null : b.dataset.tool; chart?.setTool(tool); qsa('[data-tool]', el).forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.tool === tool))); setNote(tool && tool !== 'hline' ? 'Click two points on the chart to draw.' : tool ? 'Click on the chart to place the line.' : ''); });
  on(el, 'click', '[data-act]', async (_, b) => {
    const a = b.dataset.act;
    if (a === 'undo') chart?.undoDrawing(); else if (a === 'clear') chart?.clearDrawings();
    else if (a === 'focus') { qs('#op', el)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); qs('#op-qty', el)?.focus({ preventScroll: true }); }
    else if (a === 'alert') go(mpath(market, '/alerts') + '?symbol=' + encodeURIComponent(symbol));
    else if (a === 'watch') { try { await api.post('/watchlist', { symbol, market: quote?.market }); toast('Added to watchlist', 'success'); } catch (e) { toast(e.message, e.status === 409 ? 'info' : 'error'); } }
    else if (a === 'compare') openCompare();
  });
  // order panel
  on(el, 'click', '[data-side]', (_, b) => { const first = P.side !== b.dataset.side; P.side = b.dataset.side; if (P.oneClick) { place(); return; } if (first) redraw(); });
  on(el, 'click', '[data-sw]', (_, b) => {
    const k = b.dataset.sw; if (b.disabled) return;
    P[k] = !P[k]; if (k === 'oneClick') localStorage.setItem('tl-oneclick', P.oneClick ? '1' : '0');
    redraw();
  });
  on(el, 'click', '[data-unit]', (_, b) => { if (P.unit === b.dataset.unit) return; const q = Number(P.qty); if (q > 0) { const v = P.unit === 'lots' ? q * LOT : Math.floor(q / LOT); P.qty = v > 0 ? String(Number(v.toFixed(8))) : ''; } P.unit = b.dataset.unit; redraw(); });
  on(el, 'click', '[data-product]', (_, b) => { const v = b.dataset.product; if (P.product === v) return; P.product = v; localStorage.setItem('tl-product', v); err(''); redraw(); });
  on(el, 'click', '[data-tm]', (_, b) => { P.tpslMode = b.dataset.tm; redraw(); });
  on(el, 'input', '#op-qty', (_, i) => { if (errMsg) err(''); P.qty = i.value; const h = qs('#op-lot-hint', el); if (h) h.textContent = lotHint(); calc(); });
  on(el, 'input', '#op-price', (_, i) => { P.price = i.value; calc(); });
  on(el, 'input', '#op-tp', (_, i) => { P[P.tpslMode === 'price' ? 'tp' : 'tpA'] = i.value; calc(); });
  on(el, 'input', '#op-sl', (_, i) => { P[P.tpslMode === 'price' ? 'sl' : 'slA'] = i.value; calc(); });
  on(el, 'input', '#op-slider', (_, s) => {   // % of the position being closed, else of what the available cash can open
    const a = acct(), fr = feeRt(), px = levelPx() > 0 ? levelPx() : Number(quote.price), opp = oppSize(), p = Number(s.value) / 100;
    let q = opp > 0 ? opp * p : (Number(a.cash) / (px * (1 / levX() + fr))) * p * 0.999;
    q = stockMkt ? Math.floor(q) : Math.floor(q * 1e6) / 1e6;
    if (P.unit === 'lots') q = Math.floor(q / LOT) * LOT;   // whole lots only
    const shown = q / (P.unit === 'lots' ? LOT : 1); P.qty = shown > 0 ? String(Number(shown.toFixed(8))) : ''; const i = qs('#op-qty', el); if (i) i.value = P.qty; calc();
  });
  on(el, 'click', '#op-place', () => place());
  on(el, 'click', '[data-protect]', (_, b) => { const p = positions.find((x) => x.symbol === b.dataset.protect); if (p) protectionDialog(p, { onSaved: () => refreshAll() }); });
  on(el, 'click', '[data-cancel]', async (_, b) => { try { await api.del('/orders/' + b.dataset.cancel); toast('Order cancelled', 'success'); refreshAll(); } catch (e) { toast(e.message, 'error'); } });
  on(el, 'click', '[data-close]', async (_, b) => {
    if (!(await confirmDialog('Close position?', `${positions.find((x) => x.symbol === b.dataset.close)?.side === 'SHORT' ? 'Buy back' : 'Sell'} your entire ${symLabel(b.dataset.close)} position at the current market price.`, { confirmText: 'Close position' }))) return;
    try { const r = await api.post('/trading/positions/close', { symbol: b.dataset.close, client_request_id: uuid() }); toast(`Closed at ${num(r.order.executedPrice, 8)} · realized ${signed(r.order.realizedPnl)}`, 'success'); refreshAll(); } catch (e) { toast(e.message, 'error'); }
  });
  const onOrders = () => refreshAll(); window.addEventListener('tl:orders', onOrders);

  const openCompare = () => openCompareDialog({ symbol, market });

  load();
  return () => { disposed = true; window.removeEventListener('tl:orders', onOrders); stopLive(); chart?.dispose(); cmp?.remove(); };
}
