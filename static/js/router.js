// Hash router: #/path/:param?query. Works with refresh + browser back/forward without server fallbacks.
import { render, errorBox, skeleton, html } from './ui.js';
import { setContext } from './market-context.js';

const routes = [];
let current = { dispose: null, token: 0 };
export const hooks = { guard: null, afterRender: null };

export function route(pattern, def) {
  // "/analysis/:symbol?" -> /analysis(?:/([^/]+))? ; "/journal/:id" -> /journal/([^/]+)
  const keys = [];
  const src = pattern.split('/').filter(Boolean).map((seg) => {
    const m = /^:(\w+)(\?)?$/.exec(seg);
    if (!m) return '/' + seg.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    keys.push(m[1]);
    return m[2] ? '(?:/([^/]+))?' : '/([^/]+)';
  }).join('');
  routes.push({ pattern, re: new RegExp('^' + (src || '/') + '$'), keys, ...def });
}
export function parseHash() {
  const raw = location.hash.slice(1) || '/';
  const [path, query = ''] = raw.split('?');
  return { path: path.replace(/\/+$/, '') || '/', query: Object.fromEntries(new URLSearchParams(query)) };
}
export const go = (path) => { if (location.hash === '#' + path) return resolve(); location.hash = path; };
export const replace = (path) => { history.replaceState(null, '', '#' + path); return resolve(); };

function match(path) {
  for (const r of routes) {
    const m = r.re.exec(path); if (!m) continue;
    const params = {}; r.keys.forEach((k, i) => { params[k] = m[i + 1] ? decodeURIComponent(m[i + 1]) : undefined; });
    return { r, params };
  }
  return null;
}

export async function resolve() {
  const { path, query } = parseHash();
  const found = match(path);
  const token = ++current.token;
  try { current.dispose?.(); } catch { /* ignore */ } current.dispose = null;
  const redirect = hooks.guard?.(found?.r, path);
  if (redirect && redirect !== path) { return replace(redirect); }
  if (!found) { return replace('/dashboard'); }
  // Market-aware redirects: legacy URLs -> the right market, or a symbol that belongs to the other market.
  const to = found.r.redirect?.({ params: found.params, query, path });
  if (to && to !== path) { return replace(to); }
  const market = setContext(found.r.market);   // COMMON | STOCK | CRYPTO — set before the view renders
  // Fresh container per navigation: drops every event listener the previous page attached to it
  // (pages use delegated handlers on this element) and disconnects stale async section loaders.
  let el = document.getElementById(found.r.public ? 'public' : 'view');
  const fresh = el.cloneNode(false); el.replaceWith(fresh); el = fresh;
  hooks.afterRender?.(found.r, path);
  render(el, skeleton(6));
  try {
    const dispose = await found.r.view({ el, params: found.params, query, path, market: market === 'COMMON' ? null : market });
    if (token !== current.token) { dispose?.(); return; }
    current.dispose = typeof dispose === 'function' ? dispose : null;
  } catch (e) {
    if (token !== current.token) return;
    render(el, html`<div class="card">${errorBox(e.message || 'This page failed to load.')}</div>`);
  }
  if (!found.r.public) { el.focus({ preventScroll: true }); window.scrollTo(0, 0); }
}
window.addEventListener('hashchange', resolve);
