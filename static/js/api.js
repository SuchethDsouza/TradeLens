// Thin fetch wrapper for the FastAPI backend. Cookies carry the session; nothing secret lives in JS.
export class ApiError extends Error {
  constructor(status, message, extra = {}) { super(message); this.status = status; Object.assign(this, extra); }
}
export const events = new EventTarget();

function detailText(d) {
  if (typeof d === 'string') return d;
  if (Array.isArray(d)) return d.map((e) => `${(e.loc || []).filter((x) => x !== 'body').join('.')}: ${(e.msg || '').replace(/^Value error, /, '')}`).join('; ');
  return 'Request failed';
}

async function request(method, path, body, { silent = false, signal } = {}) {
  let res;
  try {
    res = await fetch('/api' + path, { method, signal, credentials: 'same-origin', headers: body !== undefined ? { 'Content-Type': 'application/json' } : {}, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch (e) {
    if (e?.name === 'AbortError') throw e; // a superseded request, not a failure
    throw new ApiError(0, 'Cannot reach the TradeLens server. Check that it is running and try again.');
  }
  if (res.status === 204) return null;
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('json') ? await res.json().catch(() => null) : await res.text();
  if (!res.ok) {
    const err = new ApiError(res.status, detailText(data?.detail ?? data) || res.statusText, { code: data?.code });
    if (res.status === 401 && !silent) events.dispatchEvent(new CustomEvent('auth:expired'));
    if (res.status === 403 && res.headers.get('X-Password-Change-Required')) events.dispatchEvent(new CustomEvent('auth:password-change'));
    throw err;
  }
  return data;
}

export const api = {
  get: (p, o) => request('GET', p, undefined, o),
  post: (p, b = {}, o) => request('POST', p, b, o),
  put: (p, b = {}, o) => request('PUT', p, b, o),
  patch: (p, b = {}, o) => request('PATCH', p, b, o),
  del: (p, o) => request('DELETE', p, undefined, o),
};
export const qstr = (o) => { const p = new URLSearchParams(); Object.entries(o).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, v); }); const s = p.toString(); return s ? '?' + s : ''; };
