// Trading journal: Today's Journal (plan → activate → complete), Trade History, Trade detail.
import { api, qstr } from './api.js';
import { state } from './auth.js';
import { go, replace } from './router.js';
import { html, render, qs, qsa, on, section, empty, errorBox, skeleton, money, num, cls, signed, when, marketBadge, symLabel, toast, modal, closeModal, confirmDialog, formData, setBusy, raw, esc } from './ui.js';
import { instrumentSearch, pageHead, stat } from './components.js';
import { download } from './ui.js';
import { MARKETS, OTHER_LABEL, mpath, marketOfSymbol, marketRoutes } from './market-context.js';

const COND = ['TRENDING', 'RANGING', 'VOLATILE'];
const MOTIVE = ['FOLLOWING_MY_PLAN', 'VALID_OPPORTUNITY', 'FOMO', 'REVENGE_TRADING', 'RECOVERING_LOSSES', 'OTHER'];
const REASONS = ['TARGET_HIT', 'STOP_LOSS', 'MANUAL_EXIT', 'TRAILING_STOP', 'PARTIAL_EXIT', 'OTHER'];
const nice = (s) => (s ? s.replaceAll('_', ' ').toLowerCase().replace(/^./, (c) => c.toUpperCase()) : '—');
const cur = (m) => MARKETS[m]?.currency || 'USDT';
const exportBtns = (market, view = 'journal') => html`<button class="btn btn-ghost" data-export="xlsx" title="Download the ${MARKETS[market].short} ${view === 'history' ? 'trade history' : 'trading journal'} as an Excel workbook">⬇ Excel (.xlsx)</button><button class="btn btn-ghost" data-export="csv" title="Download as CSV (opens in Excel, Google Sheets, Numbers)">⬇ CSV</button>`;
const wireExport = (el, market, view = 'journal', filters = () => '') => on(el, 'click', '[data-export]', (_, b) => download(`/api/journal/export?format=${b.dataset.export}&market=${market}&view=${view}${filters()}`));
const statusBadge = (s) => html`<span class="badge ${s === 'COMPLETED' ? 'pos' : s === 'ACTIVE' ? 'warn' : ''}">${s}</span>`;

/** Client-side preview ONLY — the server recomputes risk/reward in Decimal on save. */
function previewRR(dir, e, s, t, q) {
  e = Number(e); s = Number(s); t = Number(t); q = Number(q);
  if (![e, s, t, q].every((x) => x > 0)) return { msg: 'Fill entry, stop, target and quantity to preview risk/reward.' };
  const ok = dir === 'BUY' ? s < e && t > e : s > e && t < e;
  if (!ok) return { bad: true, msg: dir === 'BUY' ? 'For a BUY trade the stop must be below entry and the target above.' : 'For a SELL trade the stop must be above entry and the target below.' };
  const risk = Math.abs(e - s) * q, reward = Math.abs(t - e) * q;
  return { msg: `Risk ${num(risk, 4)} · Reward ${num(reward, 4)} · R:R ${(reward / risk).toFixed(2)}` };
}

// Plain-language labels for the "reason" suggestions; the stored value stays the old enum so earlier entries and analytics keep working.
const REASON_LABEL = { FOLLOWING_MY_PLAN: 'Following my trading plan', VALID_OPPORTUNITY: 'A good opportunity I spotted', FOMO: 'Fear of missing out (FOMO)',
  REVENGE_TRADING: 'Trying to win back a loss (revenge trade)', RECOVERING_LOSSES: 'Recovering earlier losses', OTHER: 'Other' };
const reasonText = (m) => (m ? (REASON_LABEL[m] || m) : '—');
const reasonValue = (txt) => { const t = (txt || '').trim(); if (!t) return ''; const hit = Object.entries(REASON_LABEL).find(([, l]) => l.toLowerCase() === t.toLowerCase()); return hit ? hit[0] : t.slice(0, 60); };
// Common confirmation signals (indicators and price-action); the user can always type their own.
const INDICATORS = [['Momentum', ['RSI', 'RSI divergence', 'MACD', 'MACD crossover', 'Stochastic', 'CCI']], ['Trend', ['EMA 20/50 crossover', 'EMA 200 trend', 'SMA 50/200 (golden/death cross)', 'ADX trend strength', 'Supertrend', 'Ichimoku cloud']],
  ['Volatility & volume', ['Bollinger Bands', 'ATR', 'VWAP', 'Volume spike', 'OBV']], ['Price action', ['Support / resistance', 'Trendline break', 'Retest of broken level', 'Candlestick pattern', 'Chart pattern (flag, triangle…)', 'Fibonacci retracement', 'Higher-timeframe trend']],
  ['Other', ['News / earnings catalyst']]];

/** Stop/target price from a distance in price units (e.g. entry 145, BUY, stop 5 -> 140). BUY stops and SELL targets sit below entry. */
export function levelFromDistance(direction, entry, distance, kind) {
  const down = (direction === 'BUY') === (kind === 'stop');
  return down ? entry - distance : entry + distance;
}
const roundLevel = (v, stocks) => Number(v.toFixed(stocks ? 2 : v >= 1000 ? 2 : v >= 1 ? 4 : 8));

function planFormHtml(strategies, t = null, symbol = '', market = '') {
  const p = t?.plan || {}; const c = t?.checklist || {}; const edit = !!t; const mk = t?.market || market || 'CRYPTO'; const M = MARKETS[mk];
  const stocks = M.stocks, C = M.currency, unit = stocks ? 'share' : 'coin';
  const sizes = stocks ? ['1', '5', '10', '50'] : ['0.001', '0.01', '0.1', '1'];
  const hint = stocks ? 'The smallest size is 1 share. If you are new, start with 1–10 shares.'
    : 'Many exchanges allow as little as 0.001 BTC or 0.01 ETH — check the “minimum order” on your platform. If you are new, start small, e.g. 0.01.';
  const lvl = (id, name, label, val, amtLabel, ph) => html`<div class="field"><div class="row spread" style="margin-bottom:4px"><label for="pf-${id}" style="margin:0">${label}</label>
      <span class="seg seg-mini" role="group" aria-label="${label} input type"><button type="button" data-mode="${id}:price" aria-pressed="true">Price</button><button type="button" data-mode="${id}:amount" aria-pressed="false">${amtLabel}</button></span></div>
      <input id="pf-${id}" name="${name}" inputmode="decimal" value="${val ?? ''}"><input id="pf-${id}a" inputmode="decimal" placeholder="${ph}" hidden><div class="hint" id="pf-${id}h"></div></div>`;
  return html`<form id="plan-form" novalidate>
    <div class="form-grid"><div class="field"><label>Instrument</label>${edit ? html`<input value="${symLabel(t.symbol)}" disabled>` : html`<div id="pf-sym"></div>`}</div>
    <div class="field"><label for="pf-dir">Direction</label><select id="pf-dir" name="direction" ${edit ? 'disabled' : ''}><option value="BUY" ${t?.direction === 'BUY' ? 'selected' : ''}>Buy (long)</option><option value="SELL" ${t?.direction === 'SELL' ? 'selected' : ''}>Sell (short)</option></select></div>
    <div class="field"><label for="pf-e">Entry price</label><input id="pf-e" name="entry_price" inputmode="decimal" value="${p.entryPrice ?? ''}"></div>
    <div class="field"><label for="pf-q">Quantity</label><input id="pf-q" name="quantity" inputmode="decimal" placeholder="${stocks ? 'e.g. 10' : 'e.g. 0.01'}" value="${p.quantity ?? ''}">
      <div class="hint">${hint}</div><div class="row" style="gap:6px;margin-top:4px"><span class="muted" style="font-size:12px">Quick pick:</span>${sizes.map((x) => html`<button type="button" class="chip" data-qty="${x}">${x}</button>`)}</div></div>
    ${lvl('s', 'stop_loss', 'Stop loss', p.stopLoss, `Risk per ${unit} (${C})`, `${C} below entry for a buy (above for a sell), e.g. 5`)}
    ${lvl('t', 'target_price', 'Target price', p.targetPrice, `Profit per ${unit} (${C})`, `${C} above entry for a buy (below for a sell), e.g. 10`)}
    <div class="field"><label for="pf-st">Strategy</label><input id="pf-st" name="strategy_name" list="pf-st-list" maxlength="80" autocomplete="off" placeholder="Pick one or type your own strategy" value="${strategies.find((s) => s.id === t?.strategyId)?.name ?? ''}">
      <datalist id="pf-st-list">${strategies.map((s) => html`<option value="${s.name}"></option>`)}</datalist><div class="hint">A new name is saved to your own strategy list for next time.</div></div>
    <div class="field"><label for="pf-mc">Market condition</label><select id="pf-mc" name="market_condition"><option value="">— unspecified —</option>${COND.map((x) => html`<option ${t?.marketCondition === x ? 'selected' : ''}>${x}</option>`)}</select></div>
    <div class="field"><label for="pf-mo">Reason for taking this trade</label><input id="pf-mo" name="motivation" list="pf-mo-list" maxlength="60" autocomplete="off" placeholder="Pick one or type your own reason" value="${t?.motivation ? reasonText(t.motivation) : ''}">
      <datalist id="pf-mo-list">${Object.values(REASON_LABEL).map((l) => html`<option value="${l}"></option>`)}</datalist></div>
    <div class="field"><label for="pf-cs">Confirmations <span class="muted">(signals that support the trade)</span></label>
      <div class="row" style="gap:6px;flex-wrap:nowrap"><select id="pf-cs" aria-label="Add an indicator"><option value="">Add an indicator…</option>${INDICATORS.map(([g, list]) => html`<optgroup label="${g}">${list.map((x) => html`<option>${x}</option>`)}</optgroup>`)}</select></div>
      <div class="row" style="gap:6px;margin-top:6px;flex-wrap:nowrap"><input id="pf-cc" placeholder="…or type your own, e.g. Fed meeting" maxlength="40" autocomplete="off"><button type="button" class="btn btn-ghost btn-sm" id="pf-cadd">Add</button></div>
      <div class="row" id="pf-chips" style="gap:6px;margin-top:6px" aria-live="polite"></div></div></div>
    <div class="field"><label for="pf-r">Why do you want to take this trade? <span class="muted">(your analysis in your own words)</span></label><textarea id="pf-r" name="rationale" maxlength="2000" placeholder="e.g. Price broke above resistance on rising volume and RSI is above 60. I'm entering on the retest with the stop below the last swing low.">${t?.rationale || ''}</textarea></div>
    <div class="checks field"><label><input type="checkbox" name="checklist_setup_confirmed" ${c.setupConfirmed ? 'checked' : ''}> My setup matches my strategy rules</label><label><input type="checkbox" name="checklist_risk_acceptable" ${c.riskAcceptable ? 'checked' : ''}> The risk is acceptable for my account</label>
    <label><input type="checkbox" name="checklist_stop_loss_defined" ${c.stopLossDefined ? 'checked' : ''}> Stop loss is defined</label><label><input type="checkbox" name="checklist_target_defined" ${c.targetDefined ? 'checked' : ''}> Target is defined</label></div>
    <div id="pf-rr" class="alert info" aria-live="polite"></div><div id="pf-err" class="alert warn" role="alert" hidden></div>
    <div class="actions"><button type="button" class="btn btn-ghost" data-close>Cancel</button><button class="btn" type="submit">${edit ? 'Save changes' : 'Save plan'}</button></div></form>`;
}
function wirePlanForm(d, strategies, t, onSaved, firstSymbol, market) {
  const f = qs('#plan-form', d); let symbol = firstSymbol || t?.symbol || '';  // only used to prefill the search box
  const mk = t?.market || market || 'CRYPTO', M = MARKETS[mk], stocks = M.stocks;
  if (!t) { const s = instrumentSearch(qs('#pf-sym', d), { market, onSelect: (i) => { symbol = i.symbol; } }); if (symbol) s.set(symbol); }
  const mode = { s: 'price', t: 'price' }, confs = [...(t?.confirmations || [])];
  const num$ = (id) => Number(qs('#' + id, d).value);
  const drawChips = () => render(qs('#pf-chips', d), html`${confs.map((c, i) => html`<span class="chip">${c} <button type="button" class="chip-x" data-rm="${i}" aria-label="Remove ${c}">×</button></span>`)}`);
  const addConf = (v) => { v = (v || '').trim(); if (v && v.length <= 40 && confs.length < 10 && !confs.some((x) => x.toLowerCase() === v.toLowerCase())) { confs.push(v); drawChips(); } };
  drawChips();
  // stop-loss / target can be typed as a price OR as an amount of money; the amount is turned into a price from entry and quantity
  const levels = () => {
    const e = num$('pf-e'), q = num$('pf-q'), dir = f.direction.value;
    for (const id of ['s', 't']) {
      const amt = qs('#pf-' + id + 'a', d), price = qs('#pf-' + id, d), hint = qs('#pf-' + id + 'h', d), kind = id === 's' ? 'stop' : 'target';
      amt.hidden = mode[id] !== 'amount'; price.hidden = mode[id] === 'amount';
      if (mode[id] !== 'amount') { hint.textContent = ''; continue; }
      const a = Number(amt.value);
      if (!(e > 0)) { price.value = ''; hint.textContent = 'Enter the entry price first — the level is calculated from it.'; continue; }
      if (!(a > 0)) { price.value = ''; hint.textContent = ''; continue; }
      const v = levelFromDistance(dir, e, a, kind);
      if (!(v > 0)) { price.value = ''; hint.textContent = 'That is more than the entry price itself. Use a smaller number.'; continue; }
      const r = roundLevel(v, stocks); price.value = String(r);
      hint.innerHTML = `${num(e, 8)} ${r < e ? '−' : '+'} ${num(a, 8)} = <b>${num(r, 8)}</b> → ${kind === 'stop' ? 'stop loss' : 'target'} level`;
    }
  };
  const upd = () => { levels(); const r = previewRR(f.direction.value, f.entry_price.value, f.stop_loss.value, f.target_price.value, f.quantity.value); const b = qs('#pf-rr', d); b.textContent = r.msg; b.className = 'alert ' + (r.bad ? 'warn' : 'info'); };
  f.addEventListener('input', upd); f.addEventListener('change', upd); upd();
  d.addEventListener('click', (e) => {
    const m = e.target.closest('[data-mode]'); if (m) { const [id, md] = m.dataset.mode.split(':'); mode[id] = md; qsa(`[data-mode^="${id}:"]`, d).forEach((b) => b.setAttribute('aria-pressed', String(b === m))); upd(); return; }
    const qb = e.target.closest('[data-qty]'); if (qb) { f.quantity.value = qb.dataset.qty; upd(); return; }
    const rm = e.target.closest('[data-rm]'); if (rm) { confs.splice(Number(rm.dataset.rm), 1); drawChips(); }
  });
  qs('#pf-cs', d).addEventListener('change', (e) => { addConf(e.target.value); e.target.value = ''; });
  qs('#pf-cadd', d).addEventListener('click', () => { const i = qs('#pf-cc', d); addConf(i.value); i.value = ''; i.focus(); });
  qs('#pf-cc', d).addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ',') { e.preventDefault(); addConf(e.target.value); e.target.value = ''; } });
  f.addEventListener('submit', async (e) => {
    e.preventDefault(); const dta = formData(f), err = qs('#pf-err', d); err.hidden = true;
    const sym = !t ? qs('#pf-sym input', d).value.trim().toUpperCase() : t.symbol; // server normalises (BTC/USDT, reliance, …)
    let strategyId;   // typed name -> existing strategy, or create a personal one on the fly
    const sname = (dta.strategy_name || '').trim().replace(/\s+/g, ' ');
    if (sname) {
      const known = strategies.find((s) => s.name.toLowerCase() === sname.toLowerCase());
      if (known) strategyId = known.id;
      else { try { const created = await api.post('/journal/strategies', { name: sname }); strategyId = created.id; strategies.push({ id: created.id, name: created.name, builtIn: false }); strategyCache = null; } catch (ex) { err.textContent = `Could not save the strategy “${sname}”: ${ex.message}`; err.hidden = false; return; } }
    }
    delete dta.strategy_name;
    const body = { ...dta, confirmations: confs.slice(0, 10), motivation: reasonValue(dta.motivation) || undefined, strategy_id: strategyId };
    for (const id of ['s', 't']) if (mode[id] === 'amount' && !qs('#pf-' + id, d).value) { err.textContent = `Enter the ${id === 's' ? 'risk' : 'profit'} amount (and the entry price) so the ${id === 's' ? 'stop loss' : 'target'} level can be calculated.`; err.hidden = false; return; }
    if (!t) { if (!sym) { err.textContent = 'Choose an instrument.'; err.hidden = false; return; }
      if (market && marketOfSymbol(sym) !== market) { err.textContent = `${sym} is not a ${MARKETS[market].short} market instrument. Plan it from the ${OTHER_LABEL(market)} Market journal.`; err.hidden = false; return; }
      body.symbol = sym; } else delete body.direction;
    if (t) { Object.keys(body).forEach((k) => { if (body[k] === undefined) delete body[k]; }); if (!body.confirmations.length) body.confirmations = []; if (!dta.motivation) body.motivation = ''; }
    const b = qs('button[type=submit]', f); setBusy(b, true, 'Saving…');
    try { const r = t ? await api.patch('/journal/trades/' + t.id, body) : await api.post('/journal/trades', body); closeModal(); toast(t ? 'Plan updated' : 'Plan saved', 'success'); onSaved(r); }
    catch (ex) { err.textContent = ex.message; err.hidden = false; setBusy(b, false); }
  });
}
let strategyCache = null;
const getStrategies = async () => (strategyCache ||= (await api.get('/journal/strategies')).items);
async function openPlanModal(t, onSaved, symbol = '', market = '') {
  const strategies = await getStrategies();
  modal(html`<h2>${t ? 'Edit trade plan' : 'New trade plan'}</h2><p class="muted">Document a trade you plan to take — or already took — on <b>any real platform</b>. The journal only records it: it never places an order or uses virtual cash.</p>${planFormHtml(strategies, t, symbol, market)}`, { onMount: (d) => wirePlanForm(d, strategies, t, onSaved, symbol, market) });
}
function openActivate(t, done) {
  modal(html`<h2>Activate trade — ${symLabel(t.symbol)}</h2><p class="muted">Mark that you actually entered. Record your real entry price to compare with the plan (${t.plan.entryPrice}).</p>
    <form id="act"><div class="field"><label for="ae">Actual entry price</label><input id="ae" name="actual_entry_price" inputmode="decimal" value="${t.plan.entryPrice}"></div><div id="ae-err" class="alert warn" hidden></div><div class="actions"><button type="button" class="btn btn-ghost" data-close>Cancel</button><button class="btn">Activate</button></div></form>`, { onMount: (d) => qs('#act', d).addEventListener('submit', async (e) => {
    e.preventDefault(); try { const r = await api.post(`/journal/trades/${t.id}/activate`, { actual_entry_price: formData(e.target).actual_entry_price }); closeModal(); toast('Trade is now active', 'success'); done(r); } catch (ex) { const b = qs('#ae-err', d); b.textContent = ex.message; b.hidden = false; } }) });
}
function openComplete(t, done) {
  modal(html`<h2>Complete trade — ${symLabel(t.symbol)} ${t.direction}</h2><p class="muted">Plan: entry ${t.plan.entryPrice} · stop ${t.plan.stopLoss} · target ${t.plan.targetPrice}</p>
    <form id="cmp"><div class="form-grid"><div class="field"><label for="cx">Exit price</label><input id="cx" name="exit_price" inputmode="decimal" required></div>
    <div class="field"><label for="cr">Exit reason</label><select id="cr" name="exit_reason">${REASONS.map((r) => html`<option value="${r}">${nice(r)}</option>`)}</select></div>
    <div class="field"><label for="cf">Fees (${cur(t.market)})</label><input id="cf" name="fees" inputmode="decimal" value="0"></div><div class="field"><label for="co">Other costs</label><input id="co" name="other_costs" inputmode="decimal" value="0"></div>
    <div class="field"><label for="ca">Did you follow your plan?</label><select id="ca" name="plan_adherence"><option value="">—</option><option value="YES">Yes</option><option value="PARTIALLY">Partially</option><option value="NO">No</option></select></div></div>
    <div class="field"><label for="cn">Reflection</label><textarea id="cn" name="reflection" maxlength="2000" placeholder="What went well? What would you change?"></textarea></div><div id="c-err" class="alert warn" role="alert" hidden></div>
    <div class="actions"><button type="button" class="btn btn-ghost" data-close>Cancel</button><button class="btn">Complete trade</button></div></form>`, { onMount: (d) => qs('#cmp', d).addEventListener('submit', async (e) => {
    e.preventDefault(); const b = qs('button:last-child', e.target); setBusy(b, true, 'Saving…');
    try { const r = await api.post(`/journal/trades/${t.id}/complete`, formData(e.target)); closeModal(); toast(`Trade completed: ${r.actual.result} (${signed(r.actual.netPnl)})`, r.actual.result === 'WIN' ? 'success' : 'info'); done(r); }
    catch (ex) { const bx = qs('#c-err', d); bx.textContent = ex.message; bx.hidden = false; setBusy(b, false); } }) });
}
const delTrade = async (t, done) => { if (await confirmDialog('Delete this trade?', 'The journal entry will be permanently removed. Paper-trading orders are not affected.', { confirmText: 'Delete', danger: true })) { try { await api.del('/journal/trades/' + t.id); toast('Deleted', 'success'); done(); } catch (e) { toast(e.message, 'error'); } } };

const tradeCard = (t) => html`<div class="card"><div class="card-head"><div><b><a href="#${mpath(t.market, '/journal/' + t.id)}">${symLabel(t.symbol)}</a></b> <span class="${t.direction === 'BUY' ? 'pos' : 'neg'}">${t.direction}</span> ${marketBadge(t.market)} ${statusBadge(t.status)}</div></div>
  <div class="row muted" style="font-size:13px"><span>Entry ${t.actual.entryPrice ?? t.plan.entryPrice}</span><span>Stop ${t.plan.stopLoss}</span><span>Target ${t.plan.targetPrice}</span><span>Qty ${t.plan.quantity}</span><span>R:R ${t.plan.riskReward != null ? num(t.plan.riskReward, 2) : '—'}</span></div>
  ${t.rationale ? html`<p class="muted">${t.rationale.slice(0, 140)}${t.rationale.length > 140 ? '…' : ''}</p>` : ''}
  <div class="row mt">${t.status === 'PLANNED' ? html`<button class="btn btn-sm" data-act="activate" data-id="${t.id}">Activate</button><button class="btn btn-ghost btn-sm" data-act="edit" data-id="${t.id}">Edit</button>` : ''}<button class="btn btn-${t.status === 'ACTIVE' ? '' : 'ghost '}btn-sm" data-act="complete" data-id="${t.id}">Complete</button><button class="btn btn-ghost btn-sm" data-act="delete" data-id="${t.id}">Delete</button></div></div>`;

function journalView({ el, query, market }) {
  wireExport(el, market);
  render(el, html`${pageHead('Trading Journal', `Plan ${MARKETS[market].short} market trades, track the ones you are in, and review how they went.`, html`${exportBtns(market)}<button class="btn" id="newplan">＋ New trade plan</button>`)}
    <div class="alert info">The journal is your own record of trades — including ones taken on real platforms. Use ⬇ Excel / CSV to download everything you documented. It is separate from Paper Trading: nothing here places orders or changes virtual cash.</div>
    <h2 class="mb">Active trades</h2><div id="j-act"></div><h2 class="mt mb">Planned</h2><div id="j-plan"></div><h2 class="mt mb">Completed today</h2><div id="j-done"></div>`);
  const cache = new Map(); const reg = (rows) => rows.forEach((t) => cache.set(t.id, t));
  const grid = (rows, none) => (rows.length ? html`<div class="grid g2">${rows.map(tradeCard)}</div>` : html`<div class="card">${empty(none)}</div>`);
  const load = () => {
    section(qs('#j-act', el), async () => { const r = (await api.get('/journal/trades?status=ACTIVE&page_size=50&market=' + market)).items; reg(r); return r; }, (r) => grid(r, 'No active trades'));
    section(qs('#j-plan', el), async () => { const r = (await api.get('/journal/trades?status=PLANNED&page_size=50&market=' + market)).items; reg(r); return r; }, (r) => grid(r, 'No planned trades — create one above.'));
    section(qs('#j-done', el), async () => { const r = (await api.get('/journal/trades?status=COMPLETED&page_size=50&market=' + market)).items; const today = new Date().toDateString(); return r.filter((t) => new Date(t.completedAt).toDateString() === today); }, (r) => r.length ? html`<div class="card"><div class="table-wrap"><table><tbody>${r.map((t) => html`<tr><td><a href="#${mpath(market, '/journal/' + t.id)}">${symLabel(t.symbol)}</a></td><td>${t.direction}</td><td>${statusBadge(t.actual.result || 'DONE')}</td><td class="num ${cls(t.actual.netPnl)}">${signed(t.actual.netPnl, cur(t.market))}</td><td class="muted">${nice(t.planAdherence)}</td></tr>`)}</tbody></table></div></div>` : html`<div class="card">${empty('Nothing completed today')}</div>`);
  };
  load();
  qs('#newplan', el).addEventListener('click', () => openPlanModal(null, load, '', market));
  if (query.new && marketOfSymbol(query.new) === market) openPlanModal(null, load, query.new, market);
  on(el, 'click', '[data-act]', (_, b) => { const t = cache.get(Number(b.dataset.id)); if (!t) return; const a = b.dataset.act;
    if (a === 'activate') openActivate(t, load); else if (a === 'complete') openComplete(t, load); else if (a === 'edit') openPlanModal(t, load, '', market); else if (a === 'delete') delTrade(t, load); });
}

// ---------------------------------------------------------------- HISTORY
// Trade History lists ONLY executed paper trades (the simulator's fills). Journal entries live on the Trading Journal pages.
function historyView({ el, market }) {
  const st = { side: '', result: '', q: '', sort: 'newest', page: 1 };
  const filters = () => ['side', 'result', 'q'].filter((k) => st[k]).map((k) => `&${k}=${encodeURIComponent(st[k])}`).join('');
  const xl = (fmt) => download(`/api/orders/export.${fmt}?market=${market}`);
  render(el, html`${pageHead('Trade History', `Every executed ${MARKETS[market].short} market paper trade (${MARKETS[market].currency}). Journal entries are kept separately in the Trading Journal.`, html`<button class="btn btn-ghost" data-export="xlsx">⬇ Excel (.xlsx)</button><button class="btn btn-ghost" data-export="csv">⬇ CSV</button>`)}<div class="card"><div class="row mb">
    ${[['side', 'Side', ['', 'BUY', 'SELL']], ['result', 'Result', ['', 'WIN', 'LOSS', 'BREAKEVEN']], ['sort', 'Order', ['newest', 'oldest']]].map(([k, l, o]) => html`<div class="field" style="margin:0"><label for="h-${k}">${l}</label><select id="h-${k}" data-f="${k}">${o.map((v) => html`<option value="${v}">${v || 'All'}</option>`)}</select></div>`)}
    <div class="field" style="margin:0"><label for="h-q">Symbol</label><input id="h-q" data-f="q" placeholder="${MARKETS[market].example}"></div></div><div id="h-body"></div></div>`);
  const load = () => section(qs('#h-body', el), () => api.get('/orders/history' + qstr({ market, sort: st.sort, page: st.page, page_size: 15 }) + filters()), (r) => {
    if (!r.items.length) return empty('No paper trades yet', html`Trades you place in <a href="#${mpath(market, '/trade')}">Paper Trading</a> appear here.`);
    const pages = Math.max(1, Math.ceil(r.total / r.pageSize));
    return html`<div class="table-wrap"><table><thead><tr><th>Executed</th><th>Symbol</th><th>Side</th><th>Type</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Value</th><th class="num">Fee</th><th class="num">Realized P&L</th><th>Result</th></tr></thead><tbody>
      ${r.items.map((t) => html`<tr><td>${when(t.executedAt)}</td><td>${symLabel(t.symbol)}</td><td class="${t.side === 'BUY' ? 'pos' : 'neg'}">${t.side}</td><td>${t.trigger ? ({ STOP_LOSS: 'Stop-loss exit', TAKE_PROFIT: 'Take-profit exit', AUTO_SQOFF: 'Intraday auto square-off', MARGIN_CALL: 'Margin call exit' }[t.trigger] || t.trigger) : nice(t.orderType)}${t.product === 'MIS' ? ' · Intraday' : ''}</td><td class="num">${num(t.quantity, 8)}</td><td class="num">${num(t.price, 8)}</td><td class="num">${num(t.value, 2)}</td><td class="num">${num(t.fee, 4)}</td><td class="num ${cls(t.realizedPnl)}">${t.realizedPnl != null ? signed(t.realizedPnl, cur(t.market)) : '—'}</td><td>${t.result || '—'}</td></tr>`)}</tbody></table></div>
      <div class="row spread mt"><span class="muted">${r.total} trade(s) · page ${r.page} of ${pages}</span><div class="row"><button class="btn btn-ghost btn-sm" data-pg="-1" ${r.page <= 1 ? 'disabled' : ''}>Previous</button><button class="btn btn-ghost btn-sm" data-pg="1" ${r.page >= pages ? 'disabled' : ''}>Next</button></div></div>`;
  });
  load();
  const dq = (() => { let t; return () => { clearTimeout(t); t = setTimeout(load, 300); }; })();
  on(el, 'click', '[data-export]', (_, b) => xl(b.dataset.export));
  on(el, 'change', '[data-f]', (_, s) => { st[s.dataset.f] = s.value; st.page = 1; load(); });
  on(el, 'input', '#h-q', (_, i) => { st.q = i.value; st.page = 1; dq(); });
  on(el, 'click', '[data-pg]', (_, b) => { st.page += Number(b.dataset.pg); load(); });
  const refresh = () => load(); window.addEventListener('tl:orders', refresh);
  return () => window.removeEventListener('tl:orders', refresh);
}

// ---------------------------------------------------------------- DETAIL
function detailView({ el, params, market }) {
  const id = params.id; let t;
  const draw = async () => {
    t = await api.get('/journal/trades/' + id);
    if (t.market !== market) { replace(mpath(t.market, '/journal/' + id)); return; }   // never show a crypto trade inside the Indian environment (or the reverse)
    const c = cur(t.market), a = t.actual, p = t.plan;
    const cmp = (label, plan, act, fmt = (x) => x) => html`<tr><td class="muted">${label}</td><td class="num">${plan != null ? fmt(plan) : '—'}</td><td class="num">${act != null ? fmt(act) : '—'}</td></tr>`;
    render(el, html`${pageHead(html`${symLabel(t.symbol)} <span class="${t.direction === 'BUY' ? 'pos' : 'neg'}">${t.direction}</span>`, html`${marketBadge(t.market)} ${statusBadge(t.status)} ${t.isDemo ? html`<span class="badge">from paper order</span>` : ''} · created ${when(t.createdAt)}`,
      html`${t.status === 'PLANNED' ? html`<button class="btn" data-a="activate">Activate</button><button class="btn btn-ghost" data-a="edit">Edit</button>` : ''}${t.status !== 'COMPLETED' ? html`<button class="btn" data-a="complete">Complete</button>` : ''}<button class="btn btn-ghost" data-a="delete">Delete</button>`)}
      <div class="grid g2"><div class="card"><div class="card-head"><h2>Plan vs actual</h2></div><div class="table-wrap"><table><thead><tr><th></th><th class="num">Plan</th><th class="num">Actual</th></tr></thead><tbody>
        ${cmp('Entry price', p.entryPrice, a.entryPrice)}${cmp('Exit price', p.targetPrice, a.exitPrice)}${cmp('Stop loss', p.stopLoss, null)}${cmp('Quantity', p.quantity, p.quantity)}${cmp('Risk', p.riskAmount, null, (x) => money(x, c))}${cmp('Reward / result', p.potentialReward, a.netPnl, (x) => money(x, c))}${cmp('Risk : reward', p.riskReward, a.rMultiple, (x) => x)}</tbody></table></div>
        <p class="hint">Plan column: target/stop/risk-reward as planned. Actual: your real entry/exit and net result; “R” is net P&L divided by planned risk.</p>
        ${a.entrySlippage && Number(a.entrySlippage) !== 0 ? html`<p class="muted">Entry differed from plan by ${a.entrySlippage}.</p>` : ''}</div>
      <div class="card"><div class="card-head"><h2>Outcome</h2></div>${t.status === 'COMPLETED' ? html`<div class="grid g2">${stat('Net P&L', signed(a.netPnl, c), a.result, cls(a.netPnl))}${stat('Gross P&L', signed(a.grossPnl, c), `Fees ${a.fees} · other ${a.otherCosts}`)}${stat('R multiple', a.rMultiple ?? '—')}${stat('Exit reason', nice(a.exitReason), `Plan followed: ${nice(t.planAdherence)}`)}</div>` : empty('Not completed yet', 'Complete the trade to record the result.')}</div></div>
      <div class="grid g2 mt"><div class="card"><div class="card-head"><h2>Context</h2></div><p><b>Strategy:</b> ${t.strategyName || '—'} · <b>Condition:</b> ${nice(t.marketCondition)} · <b>Reason for trade:</b> ${reasonText(t.motivation)}</p>
        <p><b>Confirmations:</b> ${t.confirmations.length ? t.confirmations.join(', ') : '—'}</p><p><b>Rationale:</b> ${t.rationale || '—'}</p>
        <h3>Rule checklist</h3><ul>${[['setupConfirmed', 'Setup confirmed'], ['riskAcceptable', 'Risk acceptable'], ['stopLossDefined', 'Stop loss defined'], ['targetDefined', 'Target defined']].map(([k, l]) => html`<li>${t.checklist[k] ? '✅' : '⬜'} ${l}</li>`)}</ul></div>
      <div class="card"><div class="card-head"><h2>Notes & reflection</h2></div><form id="notes"><textarea name="reflection" maxlength="2000" aria-label="Reflection">${t.reflection || ''}</textarea><div class="row mt"><button class="btn btn-sm">Save notes</button></div></form>
        ${t.status === 'COMPLETED' ? html`<hr style="border-color:var(--border)"><div class="card-head"><h3>AI trade review</h3><button class="btn btn-ghost btn-sm" id="ai-rev">Generate review</button></div><div id="ai-out" class="muted">Uses the verified numbers above. Educational only.</div>` : ''}</div></div>`);
    const reload = () => draw().catch((e) => render(el, errorBox(e.message)));
    qs('#notes', el).addEventListener('submit', async (e) => { e.preventDefault(); try { await api.put(`/journal/trades/${id}/notes`, { reflection: formData(e.target).reflection || '' }); toast('Notes saved', 'success'); } catch (ex) { toast(ex.message, 'error'); } });
    qs('#ai-rev', el)?.addEventListener('click', async (e) => {
      const out = qs('#ai-out', el); setBusy(e.target, true, 'Thinking…');
      try { const r = (await api.post('/ai/review/trade/' + id)).content; render(out, html`<p>${r.summary}</p>${['whatWentWell', 'whatToImprove'].map((k) => (r[k]?.length ? html`<h4>${k === 'whatWentWell' ? 'What went well' : 'What to improve'}</h4><ul>${r[k].map((x) => html`<li>${x}</li>`)}</ul>` : ''))}${r.lesson ? html`<p><b>Lesson:</b> ${r.lesson}</p>` : ''}`); }
      catch (ex) { out.textContent = ex.message; } finally { setBusy(e.target, false); }
    });
    on(el, 'click', '[data-a]', (_, b) => { const a = b.dataset.a; if (a === 'activate') openActivate(t, reload); else if (a === 'complete') openComplete(t, reload); else if (a === 'edit') openPlanModal(t, reload, '', market); else if (a === 'delete') delTrade(t, () => go(mpath(market, '/history'))); });
  };
  return draw();
}

export function registerJournalRoutes(route) {
  marketRoutes(route, '/journal', { title: 'Trading Journal', view: journalView });
  marketRoutes(route, '/journal/:id', { title: 'Trade detail', view: detailView });
  marketRoutes(route, '/history', { title: 'Trade History', view: historyView });
}
