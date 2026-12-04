// DOM + formatting helpers. All untrusted text is inserted with textContent (never innerHTML).

export function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, val] of Object.entries(attrs || {})) {
    if (val === undefined || val === null || val === false) continue;
    if (key === 'class') node.className = val;
    else if (key === 'text') node.textContent = val;
    else if (key.startsWith('on') && typeof val === 'function') node.addEventListener(key.slice(2), val);
    else if (key === 'dataset') Object.assign(node.dataset, val);
    else node.setAttribute(key, val === true ? '' : String(val));
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

export function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }

export function safeUrl(url) {
  try {
    const u = new URL(url, window.location.origin);
    return (u.protocol === 'https:' || u.protocol === 'http:') ? u.href : null;
  } catch { return null; }
}

export function externalLink(url, text, attrs = {}) {
  const href = safeUrl(url);
  if (!href) return el('span', { text });
  return el('a', { href, target: '_blank', rel: 'noopener noreferrer', text, ...attrs });
}

export const NA = 'n/a';
export const NM = 'N/M';

const nf = (opts) => new Intl.NumberFormat('en-IN', opts);

export function fmtNumber(v, digits = 2) {
  return v === null || v === undefined || Number.isNaN(v) ? NA : nf({ maximumFractionDigits: digits, minimumFractionDigits: digits }).format(v);
}
export function fmtPercent(fraction, digits = 1) {
  return fraction === null || fraction === undefined ? NA : `${nf({ maximumFractionDigits: digits, minimumFractionDigits: digits }).format(fraction * 100)}%`;
}
export function fmtPctPoints(pct, digits = 2) { // value already in percent units
  return pct === null || pct === undefined ? NA : `${pct > 0 ? '+' : ''}${fmtNumber(pct, digits)}%`;
}
export function fmtMultiple(v) { return v === null || v === undefined ? NA : `${fmtNumber(v, 1)}x`; }

// Statement amounts: INR in crore, everything else in millions.
export function statementScale(currency) {
  return currency === 'INR' ? { div: 1e7, label: 'INR crore (1 crore = 10 million)' } : { div: 1e6, label: `${currency || 'reporting currency'} millions` };
}
export function fmtScaled(v, currency, digits = 2) {
  if (v === null || v === undefined) return NA;
  return fmtNumber(v / statementScale(currency).div, digits);
}
export function fmtMoney(v, currency) {
  if (v === null || v === undefined) return NA;
  const abs = Math.abs(v), sign = v < 0 ? '-' : '';
  if (currency === 'INR') {
    if (abs >= 1e7) return `${sign}INR ${fmtNumber(abs / 1e7, 0)} Cr`;
    return `${sign}INR ${fmtNumber(abs, 0)}`;
  }
  for (const [d, s] of [[1e12, 'T'], [1e9, 'B'], [1e6, 'M']]) if (abs >= d) return `${sign}${currency || ''} ${fmtNumber(abs / d, 2)}${s}`.trim();
  return `${sign}${currency || ''} ${fmtNumber(abs, 0)}`.trim();
}
export function fmtPrice(v, currency) { return v === null || v === undefined ? NA : `${currency === 'INR' ? '₹' : (currency ? currency + ' ' : '')}${fmtNumber(v, 2)}`; }

export function fmtValue(value, unit, currency) {
  if (value === null || value === undefined) return NA;
  switch (unit) {
    case 'percent': return fmtPercent(value);
    case 'multiple': return fmtMultiple(value);
    case 'ratio': return fmtNumber(value, 2);
    case 'per_share': return fmtNumber(value, 2);
    default: return fmtMoney(value, currency);
  }
}
export function fmtDateTime(iso) {
  if (!iso) return NA;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
}
export function signClass(v) { return v === null || v === undefined ? 'neutral' : v > 0 ? 'pos' : v < 0 ? 'neg' : 'neutral'; }

export function metaLine(meta) {
  if (!meta) return null;
  const parts = [`Source: ${meta.source}`, `retrieved ${fmtDateTime(meta.retrieved_at)}`];
  const status = el('span', { class: `badge ${meta.cache_status}`, text: meta.cache_status === 'fresh' ? 'fresh fetch' : meta.cache_status === 'cached' ? `cached (${meta.age_seconds}s old)` : `stale cache (${meta.age_seconds}s old)` });
  const box = el('div', { class: 'source-line', 'data-testid': 'source-line' }, [parts.join(' · ') + ' · ', status]);
  if (meta.notice) box.append(el('div', { class: 'alert warn', role: 'status', text: meta.notice }));
  return box;
}

export function alertBox(kind, message, extra = {}) {
  return el('div', { class: `alert ${kind}`, role: kind === 'error' ? 'alert' : 'status', ...extra, text: message });
}
export function loading(text = 'Loading...') {
  return el('div', { class: 'muted', role: 'status' }, [el('span', { class: 'spinner block', 'aria-hidden': 'true' }), text]);
}
export function emptyState(text) { return el('div', { class: 'empty', text }); }

export function table(headers, rows, opts = {}) {
  const head = el('tr', {}, headers.map((h) => el('th', { scope: 'col', text: h })));
  const body = rows.map((cells) => el('tr', { class: cells.className || '' }, cells.map((c) => {
    if (c && c.nodeType) return c;
    return el('td', { text: c === null || c === undefined ? NA : c, class: c === NA ? 'na' : '' });
  })));
  const t = el('table', {}, [opts.caption ? el('caption', { text: opts.caption }) : null, el('thead', {}, head), el('tbody', {}, body)]);
  return el('div', { class: 'table-wrap' }, t);
}

export function downloadCsv(filename, rows) {
  const esc = (v) => {
    let s = v === null || v === undefined ? '' : String(v);
    if (/^[=+\-@]/.test(s) && Number.isNaN(Number(s))) s = `'${s}`; // neutralise spreadsheet formulas
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  // UTF-8 BOM + CRLF so Excel opens the file with the right encoding and one record per row.
  const blob = new Blob(['\uFEFF' + rows.map((r) => r.map(esc).join(',')).join('\r\n') + '\r\n'], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = el('a', { href: url, download: filename });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function debounce(fn, ms) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}
