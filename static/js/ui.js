// UI helpers: auto-escaping html`` templates (XSS-safe by default), formatters, toasts, dialogs.
const MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => MAP[c]);
class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = (s) => new Raw(String(s));
const part = (v) => (v instanceof Raw ? v.s : Array.isArray(v) ? v.map(part).join('') : v === false || v == null ? '' : esc(v));
/** Tagged template: every interpolated value is escaped unless wrapped with raw() or produced by another html``. */
export function html(strings, ...vals) {
  let out = '';
  strings.forEach((s, i) => { out += s; if (i < vals.length) out += part(vals[i]); });
  return new Raw(out);
}
export const render = (el, r) => { el.innerHTML = r instanceof Raw ? r.s : esc(r); };
export const qs = (sel, root = document) => root.querySelector(sel);
export const qsa = (sel, root = document) => [...root.querySelectorAll(sel)];
/** Event delegation: on(root,'click','[data-act=x]', (e, el) => ...). */
export function on(root, type, selector, fn) {
  root.addEventListener(type, (e) => { const t = e.target.closest?.(selector); if (t && root.contains(t)) fn(e, t); });
}

// ---------- number formatting (display only; the server owns the real Decimal values) ----------
export const num = (v, max = 2, min = 0) => (v == null || v === '' || Number.isNaN(Number(v))) ? '—'
  : Number(v).toLocaleString('en-IN', { minimumFractionDigits: min, maximumFractionDigits: max });
/** Order/position sizes: whole numbers stay whole, large sizes get 4 decimals, tiny crypto sizes up to 6. */
export const qty = (v) => (v == null || v === '' || Number.isNaN(Number(v)) ? '—' : num(v, Math.abs(Number(v)) >= 1 ? 4 : 6));
export function money(v, cur = '') {
  if (v == null || v === '' || Number.isNaN(Number(v))) return '—';
  const n = Number(v);
  if (cur === 'INR') return '₹' + n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (cur === 'USD') return (n < 0 ? '-$' : '$') + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: Math.abs(n) >= 1 ? 2 : 6 });
  const dp = Math.abs(n) >= 1 ? 2 : 6;
  return n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: dp }) + (cur ? ' ' + cur : '');
}
export const price = (v, cur) => (v == null ? '—' : money(Number(v) < 1 ? Number(v).toFixed(8).replace(/0+$/, '') : v, cur));
export const pct = (v) => (v == null || Number.isNaN(Number(v)) ? '—' : (Number(v) > 0 ? '+' : '') + Number(v).toFixed(2) + '%');
export const cls = (v) => (v == null || Number(v) === 0 || Number.isNaN(Number(v)) ? '' : Number(v) > 0 ? 'pos' : 'neg');
export const signed = (v, cur) => (v == null ? '—' : (Number(v) > 0 ? '+' : '') + money(v, cur));
export function when(iso) { if (!iso) return '—'; const d = new Date(iso); return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }); }
export function ago(iso) {
  if (!iso) return '—'; const s = Math.max(0, (Date.now() - new Date(iso)) / 1000);
  if (s < 60) return 'just now'; if (s < 3600) return Math.floor(s / 60) + ' min ago';
  if (s < 86400) return Math.floor(s / 3600) + ' h ago'; return Math.floor(s / 86400) + ' d ago';
}
const BADGE = { STOCK: ['stock', 'Stock · INR'], US: ['us', 'US · USD'], CRYPTO: ['crypto', 'Crypto · USDT'] };
export const marketBadge = (m) => { const [c, l] = BADGE[m] || BADGE.CRYPTO; return html`<span class="badge ${c}">${l}</span>`; };
export const symLabel = (s) => (s && s.endsWith('USDT') ? s.slice(0, -4) + '/USDT' : s && /\.US$/i.test(s) ? s.slice(0, -3) : s);
export const uuid = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, '') : Math.random().toString(16).slice(2) + Date.now().toString(16));

// ---------- feedback ----------
export function toast(message, type = 'info', ms = 4500) {
  const box = qs('#toasts'); if (!box) return;
  const el = document.createElement('div'); el.className = `toast ${type}`; el.textContent = message; box.appendChild(el);
  setTimeout(() => el.remove(), ms);
}
export const skeleton = (n = 4) => html`<div aria-busy="true" aria-label="Loading">${Array.from({ length: n }, (_, i) => html`<div class="skel" style="width:${90 - i * 12}%"></div>`)}</div>`;
export const empty = (title, text = '') => html`<div class="empty"><strong>${title}</strong>${text}</div>`;
export const errorBox = (msg) => html`<div class="errbox" role="alert"><span>⚠ ${msg}</span><button class="btn btn-ghost btn-sm" data-retry>Retry</button></div>`;

/** Loads a section independently: skeleton → content or an inline error with Retry. */
export async function section(el, loader, draw) {
  const run = async () => {
    render(el, skeleton());
    try { const data = await loader(); if (!el.isConnected) return; render(el, draw(data)); draw.after?.(el, data); }
    catch (e) { if (el.isConnected) { render(el, errorBox(e.message || 'Something went wrong')); qs('[data-retry]', el)?.addEventListener('click', run); } }
  };
  return run();
}

const dlg = () => qs('#dialog');
export function modal(content, { onMount, onClose } = {}) {
  const d = dlg(); render(d, content);
  d.onclose = () => { onClose?.(); };
  if (!d.open) d.showModal();
  qsa('[data-close]', d).forEach((b) => b.addEventListener('click', () => d.close()));
  onMount?.(d); return d;
}
export function confirmDialog(title, message, { confirmText = 'Confirm', danger = false } = {}) {
  return new Promise((resolve) => {
    let result = false;
    modal(html`<h2>${title}</h2><div class="muted">${message}</div>
      <div class="actions"><button class="btn btn-ghost" data-close>Cancel</button><button class="btn ${danger ? 'btn-danger' : ''}" data-ok>${confirmText}</button></div>`,
    { onMount: (d) => qs('[data-ok]', d).addEventListener('click', () => { result = true; d.close(); }), onClose: () => resolve(result) });
  });
}
export const closeModal = () => { const d = dlg(); if (d.open) d.close(); };

/** Reads a <form> into an object (checkboxes → booleans, empty strings → undefined). */
export function formData(form) {
  const o = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === 'checkbox') o[el.name] = el.checked;
    else if (el.type === 'radio') { if (el.checked) o[el.name] = el.value; }
    else if (el.value !== '') o[el.name] = el.value;
  }
  return o;
}
export function setBusy(btn, busy, text) {
  if (!btn) return; btn.disabled = busy;
  if (busy) { if (text !== undefined) { btn.dataset.t ||= btn.textContent; btn.textContent = text; } } else if (btn.dataset.t) btn.textContent = btn.dataset.t;  // always restore the label, even when called as setBusy(btn, false)
}
export const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
export function sortRows(rows, key, dir, numeric = true) {
  return [...rows].sort((a, b) => { const x = a[key], y = b[key]; const c = numeric ? (Number(x) - Number(y)) : String(x).localeCompare(String(y)); return dir === 'asc' ? c : -c; });
}
export function download(path) { const a = document.createElement('a'); a.href = path; a.download = ''; document.body.appendChild(a); a.click(); a.remove(); }
