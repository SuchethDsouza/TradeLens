// Trading layer for the Market Analysis chart (XM / TradingView style).
//  * hover "+" at the price axis (or right-click) -> menu: Sell/Buy limit/stop at that price, set stop-loss/take-profit, draw a line
//  * pending orders, your open position, its stop-loss and take-profit are drawn as lines with a chip: quantity | P&L or type | ×
//  * stop-loss / take-profit lines can be DRAGGED to a new price; × cancels an order, removes a level, or closes the position
// Everything is simulated (virtual money). All prices are validated again by the server; the browser never sets an execution price.
import { api } from './api.js';
import { themed } from './charts.js';
import { num, signed, toast, uuid, confirmDialog, esc } from './ui.js';

const BASE = { buy: '#64B5F6', sell: '#FF5252', sl: '#FFB74D', tp: '#00C853' };
const COLORS = new Proxy(BASE, { get: (o, k) => themed(o[k]) });   // light theme gets darker shades; dark keeps the originals
const fmtP = (v) => { const a = Math.abs(v); return a >= 100 ? v.toFixed(2) : a >= 1 ? v.toFixed(4) : Number(v.toPrecision(5)).toString(); };
const show = (v) => Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: Math.abs(v) >= 100 ? 2 : 6 });
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const ICON = {
  down: '<svg viewBox="0 0 16 16" width="14" height="14"><path d="M3 6l5 5 5-5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>',
  up: '<svg viewBox="0 0 16 16" width="14" height="14"><path d="M3 10l5-5 5 5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>',
  line: '<svg viewBox="0 0 16 16" width="14" height="14"><path d="M1 8h14" stroke="currentColor" stroke-width="1.6"/><circle cx="8" cy="8" r="2" fill="var(--card)" stroke="currentColor" stroke-width="1.4"/></svg>',
  shield: '<svg viewBox="0 0 16 16" width="14" height="14"><path d="M8 1.5l5 2v4c0 3-2.2 5.2-5 7-2.8-1.8-5-4-5-7v-4z" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>',
};

export class ChartTrading {
  constructor(pc, { symbol, market, currency, onChange, getProduct }) {
    Object.assign(this, { pc, symbol, market, currency, onChange, getProduct });
    this.position = null; this.orders = []; this.rows = []; this.groups = []; this.owners = new Map(); this.busy = false; this.hoverPrice = null; this.hovering = false;
    this.last = pc.candles?.length ? pc.candles[pc.candles.length - 1].close : null;
    const mk = (tag, cls_, parent = null) => { const e = document.createElement(tag); e.className = cls_; (parent || pc.box).appendChild(e); return e; };
    this.layer = mk('div', 'tl-ot');
    this.plus = mk('button', 'tl-plus', this.layer); this.plus.type = 'button'; this.plus.textContent = '+'; this.plus.hidden = true;
    this.plus.title = 'Place an order or draw a line at this price';
    this.menu = mk('div', 'tl-menu', this.layer); this.menu.hidden = true;
    pc.hooks.rebuild = () => this._build();
    pc.hooks.tick = (c) => this.setLast(c.close);
    pc.hooks.dispose = () => this.dispose();

    this._on = (t, ev, fn, opt) => { t.addEventListener(ev, fn, opt); (this._offs ||= []).push(() => t.removeEventListener(ev, fn, opt)); };
    this._on(pc.box, 'mousemove', (e) => this._hover(e));
    this._on(pc.box, 'mouseleave', () => { this.hovering = false; if (this.menu.hidden) this.plus.hidden = true; });
    this._on(pc.box, 'contextmenu', (e) => { const g = this._geom(); const r = pc.box.getBoundingClientRect(); const x = e.clientX - r.left, y = e.clientY - r.top;
      if (pc.tool || x > g.plotW || y > g.plotH) return; e.preventDefault(); this._openMenu(y, x); });
    this._on(this.plus, 'click', (e) => { e.stopPropagation(); this._openMenu(this._plusY, this._geom().plotW - 26); });
    this._on(document, 'pointerdown', (e) => { if (!this.menu.hidden && !this.menu.contains(e.target) && e.target !== this.plus) this._closeMenu(); }, true);
    this._on(window, 'keydown', (e) => {
      if (e.key === 'Escape') this._closeMenu();
      if (e.altKey && e.key.toLowerCase() === 'h' && this.hovering && this.hoverPrice != null) { e.preventDefault(); pc.addHLineAt(this.hoverPrice); }
    });
    this._on(pc.box, 'wheel', () => this._closeMenu(), { passive: true });
    this._build();
    this._loop = this._loop.bind(this); this._raf = requestAnimationFrame(this._loop);
  }

  // ------------------------------------------------------------------ state from the server
  setState({ position, orders }) {
    if (this.busy) return;  // never rebuild while the user is dragging a level
    this.position = position || null; this.orders = orders || [];
    this._build();
  }
  setLast(price) { if (Number.isFinite(Number(price))) this.last = Number(price); }
  dispose() {
    cancelAnimationFrame(this._raf); this._offs?.forEach((f) => f()); this._offs = [];
    this.layer.remove(); this._disposed = true;
  }

  // ------------------------------------------------------------------ geometry
  _geom() {
    const box = this.pc.box;
    let axis = 60, ts = 26;
    try { axis = this.pc.main.priceScale().width() || 60; } catch { /* default */ }
    try { ts = this.pc.chart.timeScale().height() || 26; } catch { /* default */ }
    return { plotW: box.clientWidth - axis, plotH: box.clientHeight - ts };
  }
  _price(y) { const p = this.pc.main.coordinateToPrice(y); return p == null || !Number.isFinite(p) ? null : p; }

  // ------------------------------------------------------------------ lines + chips
  // Every position / pending BUY order is an "owner": an entry row plus optional stop-loss and take-profit rows, joined by a bracket.
  _items() {
    const items = [], p = this.position; this.owners = new Map();
    const group = (o, entry, qty) => {  // entry: the row for the order / position itself; adds its SL / TP rows and quick buttons
      this.owners.set(o.key, o);
      const pnl = (at) => signed(((at - o.entryPrice) * qty * (o.short ? -1 : 1)).toFixed(2), this.currency);
      entry.owner = o.key; entry.quick = ['tp', 'sl'].filter((k) => !(k === 'sl' ? o.sl : o.tp)); entry.quickFn = (k) => this._quick(o, k);
      items.push(entry);
      if (o.sl) items.push({ key: o.key + ':sl', owner: o.key, kind: 'sl', price: Number(o.sl), drag: true, q: () => num(qty, 8), t: (r) => pnl(r.price), color: () => COLORS.sl,
        title: 'Stop-loss — drag to move. Shows the result if it triggers (before fees). × removes it.', x: () => this._saveLevels(o, { stop_loss: null }) });
      if (o.tp) items.push({ key: o.key + ':tp', owner: o.key, kind: 'tp', price: Number(o.tp), drag: true, q: () => num(qty, 8), t: (r) => pnl(r.price), color: () => COLORS.tp,
        title: 'Take-profit — drag to move. Shows the result if it triggers (before fees). × removes it.', x: () => this._saveLevels(o, { take_profit: null }) });
    };
    if (p) {
      const qty = Number(p.quantity), avg = Number(p.avgEntryPrice), short = p.side === 'SHORT', dir = short ? -1 : 1;
      const o = { key: 'pos', kind: 'position', short, entryPrice: avg, sl: p.stopLoss ?? null, tp: p.takeProfit ?? null, ref: () => this.last ?? avg };
      group(o, { key: 'pos', kind: 'pos', price: avg, solid: true, q: () => (short ? '−' : '') + num(qty, 8),
        t: () => (this.last == null ? '—' : signed(((this.last - avg) * qty * dir).toFixed(2), this.currency)),
        color: () => (((this.last ?? avg) - avg) * dir >= 0 ? css('--pos') : css('--neg')),
        title: `Open ${short ? 'SHORT' : 'long'} position — live profit/loss before fees. TP / SL add a level in one click. × closes the whole position.`, x: () => this._closePosition() }, qty);
    }
    for (const od of this.orders) {
      if (!od.limitPrice) continue;
      const buy = od.side === 'BUY', price = Number(od.limitPrice), qty = Number(od.quantity);
      const closes = p && ((od.side === 'SELL' && p.side !== 'SHORT') || (od.side === 'BUY' && p.side === 'SHORT'));  // reduces / closes the open position: no levels
      const entry = { key: 'o' + od.id, kind: buy ? 'buy' : 'sell', price, q: () => num(od.quantity, 8),
        t: () => `${buy ? 'Buy' : 'Sell'} ${od.orderType === 'LIMIT' ? 'Limit' : 'Stop'}`, color: () => (buy ? COLORS.buy : COLORS.sell),
        title: closes ? 'Pending order that closes your position — × cancels it.' : 'Pending order — TP / SL add a level in one click. × cancels the order.', x: () => this._cancel(od.id) };
      if (!closes) group({ key: 'o' + od.id, kind: 'order', id: od.id, short: !buy, entryPrice: price, sl: od.stopLoss ?? null, tp: od.takeProfit ?? null, ref: () => price }, entry, qty);
      else items.push(entry);
    }
    return items;
  }
  _clearRows() {
    for (const r of this.rows) { try { this.pc.main.removePriceLine(r.line); } catch { /* series rebuilt */ } r.chip.remove(); }
    for (const g of this.groups || []) g.el.remove();
    this.rows = []; this.groups = [];
  }
  _build() {
    if (this._disposed) return;
    this._clearRows();
    // keep the price axis wide enough to show our levels (within 30% of the last price, so one far-away level can't squash the chart)
    this.pc.main.applyOptions({ autoscaleInfoProvider: (orig) => {
      const r = orig(); if (!r || this.busy || !this.rows.length) return r;
      const ref = this.last ?? (r.priceRange.minValue + r.priceRange.maxValue) / 2;
      const near = this.rows.map((x) => x.price).filter((v) => Math.abs(v - ref) <= ref * 0.3);
      if (near.length) { const pad = (r.priceRange.maxValue - r.priceRange.minValue) * 0.04; r.priceRange = { minValue: Math.min(r.priceRange.minValue, ...near) - pad, maxValue: Math.max(r.priceRange.maxValue, ...near) + pad }; }
      return r;
    } });
    const byOwner = new Map();
    for (const it of this._items()) {
      const color = it.color();
      const line = this.pc.main.createPriceLine({ price: it.price, color, lineWidth: 1, lineStyle: it.kind === 'sl' || it.kind === 'tp' ? 1 : it.solid ? 0 : 2, axisLabelVisible: true, title: '' });
      const chip = document.createElement('div'); chip.className = 'tl-chip'; chip.title = it.title;
      const quick = (it.quick || []).map((k) => `<button type="button" class="qb ${k}" data-q="${k}" title="${k === 'sl' ? 'Add a stop-loss (1% against the position) — then drag it' : 'Add a take-profit (2% in its favour) — then drag it'}">${k.toUpperCase()}</button>`).join('');
      chip.innerHTML = `${quick}<div class="cb${it.drag ? ' drag' : ''}"><span class="q"></span><span class="t"></span><button type="button" class="x" aria-label="Remove">×</button></div>`;
      this.layer.appendChild(chip);
      const cb = chip.querySelector('.cb');
      const row = { ...it, line, chip, cb, qEl: cb.children[0], tEl: cb.children[1], shown: { q: '', t: '', c: '' }, x: 0 };
      cb.querySelector('.x').addEventListener('click', (e) => { e.stopPropagation(); it.x(); });
      chip.querySelectorAll('[data-q]').forEach((b) => b.addEventListener('click', (e) => { e.stopPropagation(); b.disabled = true; it.quickFn(b.dataset.q); }));
      if (it.drag) cb.addEventListener('pointerdown', (e) => this._startDrag(e, row, cb));
      this.rows.push(row);
      if (it.owner) { if (!byOwner.has(it.owner)) byOwner.set(it.owner, []); byOwner.get(it.owner).push(row); }
    }
    for (const rows of byOwner.values()) {  // bracket: vertical connector with a handle at the entry and at each level (drag the SL / TP handles)
      if (rows.length < 2) continue;
      const el = document.createElement('div'); el.className = 'tl-bracket'; this.layer.insertBefore(el, this.layer.firstChild);
      el.innerHTML = '<i class="v"></i>' + rows.map(() => '<b class="dot"></b>').join('');
      const g = { rows, el, v: el.querySelector('.v'), dots: [...el.querySelectorAll('.dot')] };
      rows.forEach((r, k) => { if (r.drag) { g.dots[k].classList.add('drag'); g.dots[k].addEventListener('pointerdown', (e) => this._startDrag(e, r, g.dots[k])); } });
      this.groups.push(g);
    }
  }
  _loop() {
    if (this._disposed) return;
    this._raf = requestAnimationFrame(this._loop);
    if (!this.rows.length) return;
    const { plotW, plotH } = this._geom(), vis = [];
    for (const r of this.rows) {
      const y = this.pc.main.priceToCoordinate(r.price);
      const q = r.q(r), t = r.t(r), c = r.color();
      if (q !== r.shown.q) { r.qEl.textContent = q; r.shown.q = q; }
      if (t !== r.shown.t) { r.tEl.textContent = t; r.shown.t = t; }
      if (c !== r.shown.c) { r.chip.style.setProperty('--c', c); if (r.kind === 'pos') r.line.applyOptions({ color: c }); r.shown.c = c; }
      r.y = y;
      if (y == null || y < 8 || y > plotH - 8) { r.chip.style.display = 'none'; continue; }
      r.chip.style.display = ''; vis.push(r);
    }
    vis.sort((a, b) => a.y - b.y);
    // Alignment: every chip shares ONE right edge, a fixed gap left of the bracket (so Entry / Stop-loss / Take-profit read as a tidy column).
    // Chips whose price levels are close together are pushed apart vertically (never sideways), then the whole stack is kept inside the plot.
    const GAP = 14, H = 26, right = plotW - 40 - GAP, minY = 12, maxY = plotH - 12;
    for (const r of vis) { r.w = r.chip.offsetWidth || 150; r.x = Math.max(8, Math.round(right - r.w)); r.dy = 0; }
    for (let i = 1; i < vis.length; i++) {  // top -> bottom: keep at least H px between chip centres
      const gap = (vis[i].y + vis[i].dy) - (vis[i - 1].y + vis[i - 1].dy);
      if (gap < H) vis[i].dy += H - gap;
    }
    const over = vis.length ? (vis[vis.length - 1].y + vis[vis.length - 1].dy) - maxY : 0;
    if (over > 0) {  // bottom of the stack ran off the plot: shift it back up, then re-check the top
      for (let i = vis.length - 1; i >= 0; i--) {
        const lim = i === vis.length - 1 ? maxY : vis[i + 1].y + vis[i + 1].dy - H;
        vis[i].dy = Math.min(vis[i].dy, lim - vis[i].y);
      }
    }
    for (const r of vis) {
      r.chip.style.transform = `translate(${r.x}px, ${Math.round(Math.max(minY, r.y + r.dy) - 12)}px)`;
    }
    for (const g of this.groups) {  // bracket between entry / stop-loss / take-profit
      const ys = g.rows.map((r) => r.y);
      if (ys.some((y) => y == null)) { g.el.style.display = 'none'; continue; }
      const top = Math.max(0, Math.min(...ys)), bot = Math.min(plotH, Math.max(...ys));
      if (bot - top < 2) { g.el.style.display = 'none'; continue; }
      g.el.style.display = ''; g.el.style.transform = `translate(${plotW - 40}px, ${top}px)`; g.v.style.height = (bot - top) + 'px';
      g.rows.forEach((r, k) => { const d = g.dots[k], inside = r.y >= 0 && r.y <= plotH; d.style.display = inside ? '' : 'none'; if (inside) d.style.transform = `translate(-5px, ${r.y - top - 5}px)`; });
      g.el.style.setProperty('--c', g.rows[0].shown.c || COLORS.buy);
    }
  }

  // ------------------------------------------------------------------ dragging stop-loss / take-profit
  _startDrag(e, row, handle) {
    if (e.target.closest('.x') || e.button > 0) return;
    e.preventDefault(); e.stopPropagation();
    const startY = e.clientY, orig = row.price; let moved = false;
    handle.setPointerCapture(e.pointerId); row.chip.classList.add('dragging'); this.busy = true;
    const move = (ev) => {
      if (!moved && Math.abs(ev.clientY - startY) < 4) return; moved = true;
      const pr = this._price(ev.clientY - this.pc.box.getBoundingClientRect().top);
      if (pr == null || pr <= 0) return;
      row.price = pr; row.line.applyOptions({ price: pr });
    };
    const done = async (ev) => {
      handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', done); handle.removeEventListener('pointercancel', done);
      row.chip.classList.remove('dragging'); this.busy = false;
      if (!moved || ev.type === 'pointercancel') { row.price = orig; row.line.applyOptions({ price: orig }); return; }
      const price = fmtP(row.price), owner = this.owners.get(row.owner);
      const ok = await this._saveLevels(owner, row.kind === 'sl' ? { stop_loss: price } : { take_profit: price });
      if (!ok) { row.price = orig; row.line.applyOptions({ price: orig }); }
    };
    handle.addEventListener('pointermove', move); handle.addEventListener('pointerup', done); handle.addEventListener('pointercancel', done);
  }

  // ------------------------------------------------------------------ server actions
  _quick(owner, which) {  // one-click level: stop-loss 1% against, take-profit 2% in favour of the position (then drag to fine-tune)
    const ref = owner.ref(); if (!Number.isFinite(ref)) return;
    const k = owner.short ? -1 : 1;  // a short's stop is ABOVE the price and its target BELOW
    return this._saveLevels(owner, which === 'sl' ? { stop_loss: fmtP(ref * (1 - 0.01 * k)) } : { take_profit: fmtP(ref * (1 + 0.02 * k)) });
  }
  async _saveLevels(owner, change) {
    if (!owner) return false;
    const body = { stop_loss: owner.sl ?? null, take_profit: owner.tp ?? null, ...change };
    const url = owner.kind === 'position' ? `/trading/positions/${encodeURIComponent(this.position.symbol)}/protection` : `/orders/${owner.id}/protection`;
    try {
      await api.put(url, body);
      toast('Stop-loss / take-profit updated', 'success', 2500); await this.onChange?.(); window.dispatchEvent(new Event('tl:orders')); return true;
    } catch (e) { toast(e.message, 'error', 6000); await this.onChange?.(); return false; }
  }
  async _cancel(id) {
    try { await api.del('/orders/' + id); toast('Order cancelled', 'success', 2500); await this.onChange?.(); window.dispatchEvent(new Event('tl:orders')); } catch (e) { toast(e.message, 'error'); }
  }
  async _closePosition() {
    const p = this.position; if (!p) return;
    if (!(await confirmDialog('Close position?', `${p.side === 'SHORT' ? 'Buy back' : 'Sell'} your entire ${p.symbol} ${p.side === 'SHORT' ? 'short ' : ''}position at the current market price.`, { confirmText: 'Close position' }))) return;
    try {
      const r = await api.post('/trading/positions/close', { symbol: p.symbol, client_request_id: uuid() });
      toast(`Closed at ${num(r.order.executedPrice, 8)} · realized ${signed(r.order.realizedPnl)}`, 'success'); await this.onChange?.(); window.dispatchEvent(new Event('tl:orders'));
    } catch (e) { toast(e.message, 'error'); }
  }
  async _order(side, type, price, qty) {
    try {
      const r = await api.post('/trading/orders', { symbol: this.symbol, side, order_type: type, quantity: String(qty), limit_price: fmtP(price), product: this.getProduct?.(), client_request_id: uuid() });
      const o = r.order;
      toast(o.status === 'FILLED' ? `${side} ${qty} filled at ${num(o.executedPrice, 8)}` : `${side} ${type.toLowerCase()} order placed at ${show(price)}`, 'success', 4000);
      await this.onChange?.(); window.dispatchEvent(new Event('tl:orders'));
    } catch (e) { toast(e.message, 'error', 7000); }
  }

  // ------------------------------------------------------------------ hover "+" and the order menu
  _hover(e) {
    this.hovering = true;
    if (!this.menu.hidden || e.target.closest('.tl-chip, .tl-menu, .tl-plus')) return;
    const r = this.pc.box.getBoundingClientRect(), y = e.clientY - r.top, g = this._geom();
    this.hoverPrice = y >= 0 && y <= g.plotH ? this._price(y) : null;
    if (this.pc.tool || this.hoverPrice == null) { this.plus.hidden = true; return; }
    this._plusY = y; this.plus.hidden = false;
    this.plus.style.transform = `translate(${g.plotW - 26}px, ${y - 11}px)`;
  }
  _qty() {
    const key = 'tl-qty:' + this.market; let v = '';
    try { v = localStorage.getItem(key) || ''; } catch { /* ignore */ }
    return v || (this.market !== 'CRYPTO' ? '1' : '0.01');
  }
  _closeMenu() { this.menu.hidden = true; }
  _openMenu(y, x) {
    const price = this._price(y); if (price == null) return;
    this.menuPrice = price; this.menuY = y; this.plus.hidden = false;
    const { plotW, plotH } = this._geom();
    this.menu.hidden = false;
    this._renderMenu();
    const w = this.menu.offsetWidth, h = this.menu.offsetHeight;
    const left = Math.max(4, Math.min(x - w - 10, plotW - w - 4)), top = Math.max(4, Math.min(y - 14, plotH - h - 4));
    this.menu.style.transform = `translate(${left}px, ${top}px)`;
  }
  _renderMenu() {
    const price = this.menuPrice, last = this.last ?? price, above = price > last;
    const p = this.position, short = p?.side === 'SHORT', sym = esc(this.symbol);
    const qtyNow = () => { const n = Number(this.menu.querySelector('.q-in').value); return this.market !== 'CRYPTO' ? Math.floor(n) : n; };
    const q0 = this._qty();
    // A SELL must be covered by a long holding you already own (only Indian Intraday can sell first); legacy shorts can still be covered by a BUY.
    const canSell = this.getProduct?.() === 'MIS' || (!!p && !short && (p.product || 'CNC') === 'CNC' && Number(p.quantity) > 0);
    const allRows = above
      ? [{ ic: ICON.down, kind: 'sell', type: 'LIMIT', label: (q) => `Sell ${q} ${sym} @ ${show(price)} limit`, tip: 'Sells part or all of your holding when the price rises to this level (take profit).' },
         { ic: ICON.up, kind: 'buy', type: 'STOP', label: (q) => `Buy ${q} ${sym} @ ${show(price)} stop`, tip: 'Buys when the price rises to this level: breakout entry (or a stop that covers a short).' }]
      : [{ ic: ICON.up, kind: 'buy', type: 'LIMIT', label: (q) => `Buy ${q} ${sym} @ ${show(price)} limit`, tip: 'Buys when the price falls to this level: opens a long (or covers a short at a profit).' },
         { ic: ICON.down, kind: 'sell', type: 'STOP', label: (q) => `Sell ${q} ${sym} @ ${show(price)} stop`, tip: 'Sells part or all of your holding when the price falls to this level (stop that exits a long).' }];
    const rows = canSell ? allRows : allRows.filter((r) => r.kind !== 'sell');   // no naked selling: hide SELL entries when nothing is held
    // For a long, a level above the price is the take-profit and below is the stop-loss; for a short it is the other way round.
    const levelKind = p ? (above ? (short ? 'stop_loss' : 'take_profit') : (short ? 'take_profit' : 'stop_loss')) : null;
    const levelRow = p ? { ic: ICON.shield, level: levelKind, label: `Set ${levelKind === 'stop_loss' ? 'stop-loss' : 'take-profit'} at ${show(price)}`, tip: 'Closes your whole position automatically at this level.' } : null;
    this.menu.innerHTML = `<div class="tl-menu-head"><label>Quantity <input class="q-in" inputmode="decimal" autocomplete="off" value="${esc(q0)}"></label><span class="muted">${this.market === 'STOCK' ? 'whole shares' : this.currency}</span></div>
      ${rows.map((r, i) => `<button type="button" class="tl-mi ${r.kind}" data-i="${i}" title="${esc(r.tip)}"><span class="ic">${r.ic}</span><span class="lb"></span></button>`).join('')}
      ${levelRow ? `<div class="tl-sep"></div><button type="button" class="tl-mi lvl" data-lvl title="${esc(levelRow.tip)}"><span class="ic">${levelRow.ic}</span><span>${levelRow.label}</span></button>` : ''}
      <div class="tl-sep"></div><button type="button" class="tl-mi" data-line><span class="ic">${ICON.line}</span><span>Draw Horizontal Line at ${show(price)}</span><kbd>Alt + H</kbd></button>`;
    const refresh = () => {
      const q = qtyNow();
      rows.forEach((r, i) => {
        const b = this.menu.querySelector(`[data-i="${i}"]`);
        b.querySelector('.lb').innerHTML = r.label(Number.isFinite(q) && q > 0 ? q : '—'); b.title = r.tip;
      });
    };
    refresh();
    const qin = this.menu.querySelector('.q-in');
    qin.addEventListener('input', refresh);
    qin.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') this._closeMenu(); });
    this.menu.querySelectorAll('[data-i]').forEach((b) => b.addEventListener('click', async () => {
      const q = qtyNow(), r = rows[Number(b.dataset.i)];
      if (!(q > 0)) { toast('Enter a quantity greater than zero.', 'warn'); return; }
      try { localStorage.setItem('tl-qty:' + this.market, String(q)); } catch { /* ignore */ }
      this._closeMenu(); await this._order(r.kind === 'buy' ? 'BUY' : 'SELL', r.type, price, q);
    }));
    this.menu.querySelector('[data-lvl]')?.addEventListener('click', async () => { this._closeMenu(); await this._saveLevels(this.owners.get('pos'), { [levelRow.level]: fmtP(price) }); });
    this.menu.querySelector('[data-line]').addEventListener('click', () => { this._closeMenu(); this.pc.addHLineAt(price); });
  }
}
