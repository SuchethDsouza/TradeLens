// "Ask AI" panel for the Market Analysis chart: the user asks about the chart they are looking at (what is happening, what a term means,
// where support/resistance are...). The server computes every number (indicators, visible-window stats, swing levels) and the model only explains them
// (see chart_chat in app/services/ai_service.py). Every exchange is saved as a normal chat (also listed in AI Chat); the id of the chat for each instrument is remembered
// in this browser, so reopening the chart restores the conversation.
import { api } from './api.js';
import { html, raw, render, qs, esc } from './ui.js';
import { markdown } from './ai-markdown.js';

export const AI_ICON = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/></svg>';
const SUGGESTIONS = [
  'What is happening on this chart?',
  'Where are the support and resistance levels?',
  'What does the RSI say right now?',
  'Explain the detected pattern in simple words',
  'What are the main risks here?',
  'What do the moving averages tell me?',
];

/** host: empty element inside the chart card. getCtx(): { symbol, timeframe, market, chart } for what is on screen right now. */
export function mountChartAI(host, { getCtx, symbolLabel = '' }) {
  let cid = null, count = 0, busy = false, ctrl = null, isOpen = false, restored = false;
  const KEY = () => 'tl-chart-conv:' + (getCtx()?.symbol || '');
  const store = { get: () => { try { return Number(localStorage.getItem(KEY())) || null; } catch { return null; } }, set: (v) => { try { v ? localStorage.setItem(KEY(), String(v)) : localStorage.removeItem(KEY()); } catch { /* private mode */ } } };
  host.hidden = true;
  render(host, html`<section class="cai" aria-label="Ask AI about this chart">
    <header class="cai-head"><span class="cai-title"><span class="cai-ic">${raw(AI_ICON)}</span><b>Ask AI about this chart</b><small id="cai-ctx"></small></span>
      <span class="cai-acts"><button type="button" class="cai-x" data-cai="new" title="Start a new chat (the old one stays in your chat history)">New chat</button><button type="button" class="cai-x" data-cai="close" aria-label="Close AI panel">✕</button></span></header>
    <div class="cai-log" id="cai-log" role="log" aria-live="polite" tabindex="0"></div>
    <div class="cai-sugg" id="cai-sugg"></div>
    <form class="cai-form" id="cai-form" autocomplete="off">
      <textarea id="cai-ta" rows="1" maxlength="1000" aria-label="Your question about the chart" placeholder="Ask about this chart… e.g. “Is the trend weakening?”"></textarea>
      <button class="cai-send" id="cai-send" aria-label="Send question" disabled><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg></button>
    </form>
    <div class="cai-foot"><label class="cai-img"><input type="checkbox" id="cai-img" checked> Include a picture of the chart</label><span>Educational, not financial advice. Numbers come from TradeLens data.</span></div>
  </section>`);
  const log = qs('#cai-log', host), ta = qs('#cai-ta', host), send = qs('#cai-send', host), sugg = qs('#cai-sugg', host), ctxEl = qs('#cai-ctx', host);

  const drawSugg = () => { sugg.hidden = count > 0; render(sugg, html`${SUGGESTIONS.map((t) => html`<button type="button" class="cai-chip" data-q="${t}">${t}</button>`)}`); };
  const scrollDown = () => { log.scrollTop = log.scrollHeight; };
  const bubble = (role, inner, extra = '') => { const d = document.createElement('div'); d.className = `cai-msg ${role} ${extra}`.trim(); d.innerHTML = inner; log.appendChild(d); scrollDown(); return d; };
  const empty = () => { if (!count && !log.children.length) log.innerHTML = '<p class="cai-hint">Ask anything about the chart you are looking at — what the candles and indicators mean, where price may find support or resistance, or what a term means. I can see the part of the chart that is on screen, so zoom in on what you care about first.</p>'; };
  const setBusy = (b) => { busy = b; send.disabled = b || !ta.value.trim(); ta.disabled = b; };
  const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 120) + 'px'; };

  async function ask(text) {
    text = String(text || '').trim(); if (!text || busy) return;
    const c = getCtx(); if (!c?.symbol) return;
    log.querySelector('.cai-hint')?.remove();
    bubble('me', esc(text)); const typing = bubble('ai', '<span class="cai-typing"><i></i><i></i><i></i></span>', 'typing');
    ta.value = ''; grow(); drawSugg(); setBusy(true);
    const win = c.chart?.visibleWindow?.();
    const img = qs('#cai-img', host).checked ? c.chart?.screenshot?.() : null;
    ctrl = new AbortController();
    try {
      const r = await api.post('/ai/chart-chat', { symbol: c.symbol, timeframe: c.timeframe, market: c.market || undefined, message: text, conversation_id: cid || undefined,
        view_from: win?.from, view_to: win?.to, images: img ? [img] : undefined }, { signal: ctrl.signal });
      cid = r.conversation.id; store.set(cid); count += 2;
      typing.className = 'cai-msg ai'; typing.innerHTML = `<div class="md">${markdown(r.reply)}</div>`; drawSugg(); scrollDown();
    } catch (e) {
      if (e?.name === 'AbortError') { typing.remove(); return; }
      typing.className = 'cai-msg ai err'; typing.textContent = e.message || 'The AI could not answer right now. Please try again.';
      ta.value = text; grow();   // keep the question so it can be re-sent
    } finally { ctrl = null; setBusy(false); if (isOpen) ta.focus({ preventScroll: true }); }
  }

  host.addEventListener('click', (e) => {
    const q = e.target.closest('[data-q]'); if (q) { ask(q.dataset.q); return; }
    const a = e.target.closest('[data-cai]')?.dataset.cai;
    if (a === 'close') api_close(); else if (a === 'new') { ctrl?.abort(); cid = null; count = 0; store.set(null); log.innerHTML = ''; empty(); drawSugg(); }
  });
  host.addEventListener('submit', (e) => { e.preventDefault(); ask(ta.value); });
  ta.addEventListener('input', () => { send.disabled = busy || !ta.value.trim(); grow(); });
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(ta.value); } if (e.key === 'Escape') api_close(); });

  function refreshCtx() { const c = getCtx(); ctxEl.textContent = c?.symbol ? `${symbolLabel || c.symbol} · ${c.timeframe}` : ''; }
  /** Puts the saved conversation for this instrument back on screen (once per page visit). */
  async function restore() {
    if (restored) return; restored = true; const id = store.get(); if (!id) return;
    try {
      const c = await api.get('/ai/conversations/' + id, { silent: true }); if (!c.messages?.length) return;
      cid = c.id; count = c.messages.length; log.innerHTML = '';
      c.messages.forEach((m) => (m.role === 'user' ? bubble('me', esc(m.content)) : bubble('ai', `<div class="md">${markdown(m.content)}</div>`)));
      drawSugg(); scrollDown();
    } catch { store.set(null); }   // deleted, or not this user's chat: start fresh
  }
  function api_open() { isOpen = true; host.hidden = false; refreshCtx(); empty(); drawSugg(); restore(); host.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); setTimeout(() => ta.focus({ preventScroll: true }), 120); host.dispatchEvent(new CustomEvent('cai:toggle', { bubbles: true, detail: true })); }
  function api_close() { isOpen = false; host.hidden = true; host.dispatchEvent(new CustomEvent('cai:toggle', { bubbles: true, detail: false })); }
  return { open: api_open, close: api_close, toggle: () => (isOpen ? api_close() : api_open()), get isOpen() { return isOpen; }, refresh: refreshCtx, destroy: () => ctrl?.abort() };
}
