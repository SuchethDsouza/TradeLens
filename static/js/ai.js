// AI ChatBot — a ChatGPT-style assistant: conversations you can search, rename, delete and edit; model choice; chart analysis inside the chat.
// Numbers are computed server-side and handed to the model; the model only explains them (see app/services/ai_service.py).
// Layout: .cb = [conversation panel | chat]. On phones the panel is a drawer and Model / Settings / Saved insights are full-screen pages;
// the Android Back button closes them (each opened layer pushes one history entry).
import { api, qstr } from './api.js';
import { state, applyTheme, isAdmin } from './auth.js';
import { html, raw, render, qs, qsa, esc, toast, confirmDialog, modal, when } from './ui.js';
import { instrumentSearch } from './components.js';
import { MARKETS, mpath, marketOfSymbol, marketRoutes } from './market-context.js';
import { markdown } from './ai-markdown.js';

// ------------------------------------------------------------------ small helpers
const P = {
  menu: '<path d="M4 7h16M4 12h16M4 17h10"/>', compose: '<path d="M12 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-6"/><path d="M17.5 3.5a2.1 2.1 0 013 3L11 16l-4 1 1-4z"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>', send: '<path d="M12 19V5M5 12l7-7 7 7"/>',
  mic: '<rect x="9" y="3" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0014 0M12 18v3"/>', plus: '<path d="M12 5v14M5 12h14"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>', back: '<path d="M15 5l-7 7 7 7"/>', copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 012-2h9"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>', refresh: '<path d="M20 11a8 8 0 10-2.3 5.7"/><path d="M20 4v7h-7"/>',
  edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 013 3L7 19l-4 1 1-4z"/>', trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 002 2h6a2 2 0 002-2l1-12M9 7V4h6v3"/>',
  dots: '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>', sliders: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
  bookmark: '<path d="M6 4h12v17l-6-4-6 4z"/>', chart: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
  spark: '<path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z"/><path d="M19 15l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"/>',
  chat: '<path d="M21 12a8 8 0 01-11.8 7L4 20l1.2-4.4A8 8 0 1121 12z"/>', image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M21 16l-5-5-9 9"/>',
};
const ic = (n, s = 20) => raw(`<svg viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[n]}</svg>`);
const LENS = raw('<svg class="cb-lens" viewBox="0 0 64 64" aria-hidden="true"><defs><linearGradient id="cb-g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--cb-a1)"/><stop offset="1" style="stop-color:var(--cb-a2)"/></linearGradient></defs><circle class="ring" cx="32" cy="32" r="29" fill="none" stroke-width="3.5" stroke-linecap="round" transform="rotate(-90 32 32)"/><g class="bars" stroke-linecap="round"><path d="M22 21v22M32 16v30M42 24v18" stroke="var(--cb-muted)" stroke-width="2.5"/><rect x="18.5" y="27" width="7" height="11" rx="2" style="fill:var(--cb-a1)"/><rect x="28.5" y="21" width="7" height="17" rx="2" style="fill:var(--cb-a2)"/><rect x="38.5" y="28" width="7" height="9" rx="2" style="fill:var(--cb-a1)"/></g></svg>');
const hello = () => { const h = new Date().getHours(); return h >= 5 && h < 12 ? 'Good morning' : h >= 12 && h < 18 ? 'Good afternoon' : 'Good evening'; };
const initials = (n) => String(n || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('') || '?';
const modelLabel = (id) => (id ? 'Gemini ' + String(id).replace(/^gemini-/, '').split('-').map((w) => (/^\d/.test(w) ? w : w[0].toUpperCase() + w.slice(1))).join(' ').replace('Flash Lite', 'Flash-Lite') : '');
const tfList = ['15m', '1h', '4h', '1D', '1W'];
const store = { get: (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } } };

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* insecure context (plain http on a LAN): fall back */ }
  const ta = document.createElement('textarea'); ta.value = text; ta.style.cssText = 'position:fixed;opacity:0'; document.body.appendChild(ta); ta.select();
  let ok = false; try { ok = document.execCommand('copy'); } catch { /* ignore */ } ta.remove(); return ok;
}
function dayGroup(iso) {
  const d = new Date(iso), t = new Date(); const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(t) - day(d)) / 86400000);
  return diff <= 0 ? 'Today' : diff === 1 ? 'Yesterday' : diff < 8 ? 'Previous 7 days' : 'Earlier';
}
/** Shrinks a photo/screenshot to at most 1600 px and re-encodes as JPEG: small enough to store and send. data: URLs only, because the CSP forbids blob: images. */
function imageToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onerror = () => reject(new Error('unreadable'));
    fr.onload = () => {
      const img = new Image();
      img.onerror = () => reject(new Error('unreadable'));
      img.onload = () => {
        const k = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight)), w = Math.max(1, Math.round(img.naturalWidth * k)), h = Math.max(1, Math.round(img.naturalHeight * k));
        const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, w, h); g.drawImage(img, 0, 0, w, h);
        resolve(c.toDataURL('image/jpeg', 0.88));
      };
      img.src = fr.result;
    };
    fr.readAsDataURL(file);
  });
}

// Saved insights (trade reviews from the journal and chart analyses) keep their original structured layout.
const list = (arr) => (arr?.length ? html`<ul>${arr.map((x) => html`<li>${x}</li>`)}</ul>` : '');
function insightBody(i) {
  const c = i.content || {};
  if (i.kind === 'TRADE') return html`<p>${c.summary}</p>${list(c.whatWentWell)}${list(c.whatToImprove)}${c.lesson ? html`<p><b>Lesson:</b> ${c.lesson}</p>` : ''}`;
  if (i.kind === 'CHART') return html`<p>${c.summary}</p>${list(c.observations)}${c.risks?.length ? html`<b>Risks</b>${list(c.risks)}` : ''}${c.indicatorNotes?.length ? html`<b>Indicators</b>${list(c.indicatorNotes)}` : ''}${c.facts ? html`<details><summary>Verified data sent to the AI</summary><pre>${JSON.stringify(c.facts, null, 2)}</pre></details>` : ''}`;
  return html`<p>${c.summary}</p>${c.strengths?.length ? html`<b>Strengths</b>${list(c.strengths)}` : ''}${c.weaknesses?.length ? html`<b>Weaknesses</b>${list(c.weaknesses)}` : ''}${c.patterns?.length ? html`<b>Patterns</b>${list(c.patterns)}` : ''}${c.focusForNextPeriod?.length ? html`<b>Focus next</b>${list(c.focusForNextPeriod)}` : ''}`;
}

// ------------------------------------------------------------------ the view
function aiView({ el, query, market }) {
  const M = MARKETS[market], me = state.user || {}, first = String(me.fullName || '').split(' ')[0];
  const S = { status: null, prefs: { model: null, replyLength: 'balanced', useContext: true }, models: null, convs: [], q: '', cid: null, title: '', messages: [], pending: null, busy: false,
    images: [], editing: null, tok: 0, fresh: new Set(), loading: false };
  const $ = (sel) => qs(sel, el);
  const layers = [], mdCache = new Map();
  const small = window.matchMedia('(max-width: 900px)');
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  const cleanups = [];
  const listen = (t, ev, fn, o) => { t.addEventListener(ev, fn, o); cleanups.push(() => t.removeEventListener(ev, fn, o)); };
  if (history.state?.tlAi) history.replaceState(null, '');   // a layer entry left behind by an earlier visit
  document.body.classList.add('is-chat');

  const suggestions = [
    { icon: 'chat', text: 'Explain how RSI works and how to read it' },
    { icon: 'bookmark', text: `How is my ${M.short} paper account doing?` },
    { icon: 'sliders', text: 'What does a stop-loss do, and where should I place one?' },
    { icon: 'chart', text: 'Analyse a chart', sheet: true },
  ];

  render(el, html`<div class="cb" id="cb">
    <aside class="cb-panel" id="cb-panel" aria-label="Chats">
      <div class="cb-panel-top"><button class="cb-new" data-act="new">${ic('compose')}New chat</button><button class="cb-ib cb-only-small" data-act="close-layer" aria-label="Close chats">${ic('close')}</button></div>
      <div class="cb-search">${ic('search', 18)}<input id="cb-q" type="search" placeholder="Search chats" aria-label="Search chats" autocomplete="off"></div>
      <nav class="cb-hist" id="cb-hist" aria-label="Chat history"></nav>
      <div class="cb-foot">
        <button class="cb-nav" data-act="screen" data-s="insights">${ic('bookmark')}Saved insights</button>
        <button class="cb-nav" data-act="screen" data-s="models">${ic('spark')}Model<small id="cb-nav-model"></small></button>
        <button class="cb-nav cb-me" data-act="screen" data-s="settings" aria-label="Settings and profile"><span class="cb-av">${initials(me.fullName)}</span><span class="cb-who"><b>${me.fullName || 'Account'}</b><span>${me.email || ''}</span></span>${ic('sliders', 18)}</button>
      </div>
    </aside>
    <section class="cb-main" id="cb-main">
      <header class="cb-head">
        <button class="cb-ib cb-only-small" data-act="panel" aria-label="Open chats">${ic('menu')}</button>
        <div class="cb-title" id="cb-title">New chat</div>
        <button class="cb-pill" id="cb-pill" data-act="screen" data-s="models" aria-label="Choose model"></button>
        <button class="cb-ib cb-only-small" data-act="new" aria-label="New chat">${ic('compose')}</button>
      </header>
      <div class="cb-scroll" id="cb-scroll"><div id="cb-notice"></div><div class="cb-thread" id="cb-thread" role="log" aria-label="Conversation"></div></div>
      <div class="cb-composer">
        <form class="cb-box" id="cb-form" autocomplete="off">
          <div class="cb-prev" id="cb-prev"></div>
          <div class="cb-row">
            <button type="button" class="cb-ib" id="cb-plus" data-act="plus" aria-label="Add attachment or analyse a chart" aria-haspopup="menu" aria-expanded="false">${ic('plus')}</button>
            <textarea id="cb-ta" rows="1" maxlength="4000" aria-label="Message" placeholder="Ask a question"></textarea>
            <button type="button" class="cb-ib cb-mic" id="cb-mic" data-act="mic" aria-label="Voice input" hidden>${ic('mic')}</button>
            <button class="cb-send" id="cb-send" aria-label="Send message" disabled>${ic('send')}</button>
          </div>
        </form>
        <input type="file" id="cb-file" accept="image/png,image/jpeg,image/webp" multiple hidden>
        <div class="cb-fine">AI can make mistakes. It explains data and can’t trade for you. Not financial advice.</div>
      </div>
    </section>
    <div class="cb-scrim" data-act="close-layer"></div>
    <section class="cb-screen" id="cb-screen" aria-hidden="true" inert></section>
    <section class="cb-sheet" id="cb-sheet" role="dialog" aria-modal="true" aria-label="Analyse a chart" inert></section>
    <div class="cb-sr" id="cb-live" aria-live="polite"></div>
  </div>`);

  // ---------------------------------------------------------------- layers (drawer, pages, sheet) + Android Back
  const SCREENS = ['models', 'settings', 'insights'];
  const topScreen = () => [...layers].reverse().find((l) => SCREENS.includes(l));
  function applyLayers() {
    const scr = topScreen(), panel = layers.includes('panel'), sheet = layers.includes('sheet');
    $('#cb').classList.toggle('panel-open', panel); $('#cb').classList.toggle('sheet-open', sheet);
    const s = $('#cb-screen'); s.classList.toggle('open', !!scr); s.inert = !scr; s.setAttribute('aria-hidden', String(!scr));
    $('#cb-sheet').classList.toggle('open', sheet); $('#cb-sheet').inert = !sheet;
    $('#cb-panel').inert = small.matches && !panel;
    $('#cb-main').inert = !!scr || (small.matches && panel) || sheet;
  }
  const pushLayer = (name) => { layers.push(name); history.pushState({ tlAi: name }, ''); applyLayers(); };
  const popLayer = () => { if (layers.length) history.back(); };   // popstate does the visual work, so the Back button and our close buttons behave the same
  listen(window, 'popstate', () => { if (layers.length) { layers.pop(); applyLayers(); } });
  listen(small, 'change', applyLayers);
  const closePanelIfOpen = () => { if (layers.includes('panel')) popLayer(); };

  // ---------------------------------------------------------------- small popup menus (chat options, "+")
  let menu = null;
  const closeMenu = () => { menu?.remove(); menu = null; qsa('[aria-expanded="true"]', el).forEach((b) => b.setAttribute('aria-expanded', 'false')); };
  function showMenu(btn, items, up = false) {
    closeMenu(); const cb = $('#cb'), r = btn.getBoundingClientRect(), c = cb.getBoundingClientRect();
    const m = document.createElement('div'); m.className = 'cb-menu'; m.setAttribute('role', 'menu');
    m.innerHTML = items.map((it, i) => `<button role="menuitem" data-i="${i}" class="${it.danger ? 'danger' : ''}">${ic(it.icon, 18).s}${esc(it.label)}</button>`).join('');
    cb.appendChild(m); const w = m.offsetWidth, h = m.offsetHeight;
    let top = up ? r.top - c.top - h - 8 : r.bottom - c.top + 6; if (!up && top + h > c.height - 8) top = r.top - c.top - h - 6;
    m.style.left = Math.min(Math.max(8, r.left - c.left), c.width - w - 8) + 'px'; m.style.top = Math.max(8, top) + 'px';
    btn.setAttribute('aria-expanded', 'true');
    m.addEventListener('click', (e) => { const b = e.target.closest('button[data-i]'); if (b) { const it = items[Number(b.dataset.i)]; closeMenu(); it.run(); } });
    menu = m; m.querySelector('button').focus();
  }
  listen(document, 'pointerdown', (e) => { if (menu && !menu.contains(e.target) && !e.target.closest('[aria-expanded="true"]')) closeMenu(); });
  listen(document, 'keydown', (e) => {
    if (e.key !== 'Escape' || !el.isConnected) return;
    if (menu) { closeMenu(); return; }
    if (S.editing != null) { S.editing = null; drawThread(); return; }
    if (layers.length) popLayer();
  });

  // ---------------------------------------------------------------- header, notice, history list
  const modelId = () => S.models?.selected || S.prefs.model || S.status?.model;
  function drawHead() {
    $('#cb-title').textContent = S.title || 'New chat';
    const off = S.status && !S.status.available;
    const pill = $('#cb-pill'); pill.classList.toggle('off', !!off);
    render(pill, off ? html`<span class="cb-gem">${ic('spark', 13)}</span><span>Not set up</span>` : html`<span class="cb-gem">${ic('spark', 13)}</span><span>${modelId() ? html`<span class="cb-gname">Gemini </span>${modelLabel(modelId()).replace(/^Gemini /, '')}` : 'Model'}</span>`);
    $('#cb-nav-model').textContent = off ? '' : modelLabel(modelId());
  }
  function drawNotice() {
    const s = S.status; const n = $('#cb-notice');
    render(n, s && !s.available ? html`<div class="cb-notice" role="status"><b>The assistant isn’t available.</b> ${s.message || ''} ${isAdmin() ? html`<a href="#/admin/ai">Open AI settings</a>` : ''}</div>` : '');
  }
  function drawHistory() {
    const h = $('#cb-hist');
    if (!S.convs.length) { render(h, html`<div class="cb-none">${S.q ? `No chats match “${S.q}”.` : 'Your chats will appear here.'}</div>`); return; }
    const groups = []; S.convs.forEach((c) => { const g = dayGroup(c.updatedAt); (groups.find((x) => x[0] === g) || (groups.push([g, []]), groups[groups.length - 1]))[1].push(c); });
    render(h, html`${groups.map(([g, items]) => html`<div class="cb-grp">${g}</div>${items.map((c) => html`<div class="cb-item ${c.id === S.cid ? 'on' : ''}"><button class="cb-open" data-act="open" data-id="${c.id}" ${c.id === S.cid ? raw('aria-current="true"') : ''} title="${c.title}">${c.title}</button><button class="cb-ib cb-more" data-act="more" data-id="${c.id}" aria-label="Options for ${c.title}" aria-haspopup="menu" aria-expanded="false">${ic('dots', 18)}</button></div>`)}`)}`);
  }
  async function loadHistory() {
    try { S.convs = (await api.get('/ai/conversations' + qstr({ market, q: S.q }))).items; } catch (e) { toast(e.message, 'error'); }
    drawHistory();
  }
  function upsert(c) { S.convs = [c, ...S.convs.filter((x) => x.id !== c.id)]; drawHistory(); drawHead(); }
  const setUrl = () => history.replaceState(history.state, '', '#' + mpath(market, '/ai') + (S.cid ? '?c=' + S.cid : ''));

  // ---------------------------------------------------------------- the thread
  const md = (t) => { let h = mdCache.get(t); if (h === undefined) { h = markdown(t); if (mdCache.size > 300) mdCache.clear(); mdCache.set(t, h); } return h; };
  const picsHTML = (imgs) => (imgs?.length ? html`<div class="cb-imgs">${imgs.map((u, i) => html`<button type="button" data-act="zoom" data-src="${u}" aria-label="View attached image ${i + 1}"><img src="${u}" alt="Attached image ${i + 1}"></button>`)}</div>` : '');
  const act = (a, icon, label, id = '') => html`<button class="cb-act" data-act="${a}" ${id !== '' ? raw(`data-id="${id}"`) : ''} aria-label="${label}" title="${label}">${ic(icon, 17)}</button>`;
  const bot = html`<div class="cb-bot" aria-hidden="true">${ic('spark', 16)}</div>`;
  function messageHTML(m, i) {
    const enter = S.fresh.has(m.id) ? 'enter' : '';
    if (m.role === 'user') {
      if (S.editing === m.id) return html`<div class="cb-msg user"><div class="cb-edit"><textarea id="cb-edit-ta" rows="1" maxlength="4000" aria-label="Edit your message">${m.content}</textarea><div class="cb-edit-acts"><button class="cb-btn" data-act="edit-cancel">Cancel</button><button class="cb-btn pri" data-act="edit-save">Save and send</button></div></div></div>`;
      return html`<div class="cb-msg user ${enter}"><div class="cb-col">${picsHTML(m.images)}<div class="cb-bubble">${m.content}</div><div class="cb-acts">${act('copy', 'copy', 'Copy message', m.id)}${!m.kind && !S.busy ? act('edit', 'edit', 'Edit message', m.id) : ''}</div></div></div>`;
    }
    const last = i === S.messages.length - 1;
    return html`<div class="cb-msg assistant ${enter}">${bot}<div class="cb-col"><div class="cb-answer md">${raw(md(m.content))}</div><div class="cb-acts">${act('copy', 'copy', 'Copy answer', m.id)}${last && !m.kind && !S.busy ? act('regen', 'refresh', 'Regenerate answer') : ''}</div></div></div>`;
  }
  function pendingHTML() {
    const p = S.pending; if (!p) return '';
    const j = p.job;
    return html`${j.text && !j.hideUser ? html`<div class="cb-msg user"><div class="cb-col">${picsHTML(j.images)}<div class="cb-bubble">${j.text}</div></div></div>` : ''}
      <div class="cb-msg assistant">${bot}<div class="cb-col">${p.error ? html`<div class="cb-answer err" role="alert"><p>${p.error}</p><button class="cb-btn" data-act="retry">Try again</button></div>` : html`<div class="cb-answer" role="status" aria-label="The assistant is typing"><span class="cb-typing"><i></i><i></i><i></i></span></div>`}</div></div>`;
  }
  const heroHTML = () => html`<div class="cb-hero">${LENS}<h2>${hello()}${first ? ', ' + first : ''}</h2><p>Ask about an indicator, a strategy or your ${M.short} paper trades. I explain verified data. I can’t place trades.</p>
    ${S.status?.available ? html`<div class="cb-chips">${suggestions.map((s, i) => html`<button class="cb-chip" data-act="suggest" data-i="${i}">${ic(s.icon, 18)}<span>${s.text}</span></button>`)}</div>` : ''}</div>`;
  function drawThread({ keepScroll = false } = {}) {
    const sc = $('#cb-scroll'), top = sc.scrollTop;
    render($('#cb-thread'), S.loading ? html`<div aria-busy="true"><div class="cb-skel" style="width:46%;margin-left:auto"></div><div class="cb-skel" style="width:82%"></div><div class="cb-skel" style="width:64%"></div></div>`
      : !S.messages.length && !S.pending ? heroHTML() : html`${S.messages.map(messageHTML)}${pendingHTML()}`);
    S.fresh = new Set();
    if (S.editing != null) { const t = $('#cb-edit-ta'); if (t) { grow(t); t.focus(); t.setSelectionRange(t.value.length, t.value.length); } }
    if (keepScroll) sc.scrollTop = top;
    updateComposer();
  }
  function scrollEnd(instant = false) { const sc = $('#cb-scroll'); if (instant) sc.style.scrollBehavior = 'auto'; sc.scrollTop = sc.scrollHeight; if (instant) requestAnimationFrame(() => { sc.style.scrollBehavior = ''; }); }

  // ---------------------------------------------------------------- composer
  const ta = $('#cb-ta'), send = $('#cb-send'), prev = $('#cb-prev'), file = $('#cb-file'), mic = $('#cb-mic');
  function grow(t) { t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, t.id === 'cb-edit-ta' ? 240 : 160) + 'px'; }
  function updateComposer() {
    const on = !!S.status?.available;
    ta.disabled = !on; $('#cb-plus').disabled = !on;
    ta.placeholder = !S.status ? 'Ask a question' : !on ? 'The assistant isn’t set up yet' : S.images.length ? 'Ask about the image' : 'Ask a question';
    send.disabled = !(on && ta.value.trim() && !S.busy); send.classList.toggle('busy', S.busy);
  }
  function drawPreviews() {
    render(prev, html`${S.images.map((u, i) => html`<div class="cb-th"><img src="${u}" alt="Image ${i + 1} to send"><button type="button" data-act="unattach" data-i="${i}" aria-label="Remove image ${i + 1}">${ic('close', 13)}</button></div>`)}`);
    updateComposer();
  }
  const enterSends = () => window.matchMedia('(pointer: fine)').matches && store.get('tl-ai-enter', '1') !== '0';
  ta.addEventListener('input', () => { grow(ta); updateComposer(); });
  ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && enterSends()) { e.preventDefault(); $('#cb-form').requestSubmit(); } });
  ta.addEventListener('paste', (e) => { const f = [...(e.clipboardData?.files || [])].filter((x) => x.type.startsWith('image/')); if (f.length) { e.preventDefault(); attach(f); } });
  $('#cb-form').addEventListener('submit', (e) => { e.preventDefault(); sendMessage(); });
  file.addEventListener('change', () => { attach([...file.files]); file.value = ''; });

  async function attach(files) {
    if (!S.status?.supportsImages) { toast(isAdmin() ? 'Image attachments need the AI assistant to be set up. Add a Gemini API key in Admin → AI Settings.' : 'Image attachments need the AI assistant to be set up. Ask an administrator to add a Gemini API key.', 'info', 8000); return; }
    for (const f of files) {
      if (S.images.length >= 3) { toast('You can attach up to 3 images.', 'warn'); break; }
      if (!/^image\/(png|jpeg|webp)$/.test(f.type)) { toast('Only PNG, JPEG or WebP images can be attached.', 'warn'); continue; }
      try { const u = await imageToDataUrl(f); if (u.length * 0.75 > 3_900_000) { toast('That image is too large even after shrinking it.', 'error'); continue; } S.images.push(u); }
      catch { toast('That image could not be read.', 'error'); }
    }
    drawPreviews();
  }

  let rec = null;
  if (SR) mic.hidden = false;
  function toggleMic() {
    if (rec) { rec.stop(); return; }
    rec = new SR(); rec.lang = navigator.language || 'en-US'; rec.interimResults = true; rec.continuous = false;
    const base = ta.value ? ta.value.replace(/\s*$/, ' ') : '';
    rec.onresult = (e) => { let t = ''; for (const r of e.results) t += r[0].transcript; ta.value = (base + t).slice(0, 4000); grow(ta); updateComposer(); };
    rec.onerror = (e) => {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') toast('Microphone access is blocked. Allow it in your browser’s site settings.', 'warn', 7000);
      else if (e.error !== 'aborted' && e.error !== 'no-speech') toast('Voice input stopped (' + e.error + ').', 'warn');
    };
    rec.onend = () => { rec = null; mic.classList.remove('live'); mic.setAttribute('aria-label', 'Voice input'); ta.focus(); };
    try { rec.start(); mic.classList.add('live'); mic.setAttribute('aria-label', 'Stop voice input'); } catch { rec = null; }
  }
  cleanups.push(() => { try { rec?.abort(); } catch { /* ignore */ } });

  // ---------------------------------------------------------------- talking to the server
  const live = (t) => { $('#cb-live').textContent = t; };
  function applyReply(job, env) {
    if (job.kind === 'edit') S.messages = [...S.messages.slice(0, job.index), env.userMessage, env.assistantMessage];
    else if (job.kind === 'regen') S.messages = [...S.messages, env.assistantMessage];
    else S.messages = [...S.messages, env.userMessage, env.assistantMessage];
    S.cid = env.conversation.id; S.title = env.conversation.title; S.fresh = new Set([env.assistantMessage.id]); setUrl();
  }
  /** One request/answer round: shows the typing indicator, then the reply. If the user opens another chat meanwhile, the reply is kept server-side and only the list refreshes. */
  async function run(job) {
    const tok = S.tok; S.busy = true; S.pending = { job, error: null }; drawThread(); scrollEnd();
    try {
      const env = await job.call();
      upsert(env.conversation);
      if (tok === S.tok) { S.pending = null; applyReply(job, env); live('The assistant replied.'); }
    } catch (e) {
      if (tok === S.tok) {
        if (job.snapshot) { S.messages = job.snapshot; S.pending = null; toast(e.message || 'Something went wrong.', 'error', 7000); }   // edit / regenerate: put everything back
        else S.pending.error = e.message || 'Something went wrong.';
      }
    } finally { S.busy = false; }
    if (tok === S.tok) { drawHead(); drawHistory(); drawThread(); scrollEnd(); }
    updateComposer();
  }
  function sendMessage(text = ta.value) {
    text = text.trim(); if (!text || S.busy || !S.status?.available) return;
    const images = S.images; S.images = []; ta.value = ''; grow(ta); drawPreviews();
    const cid = S.cid;
    run({ kind: 'send', text, images, call: () => api.post('/ai/chat', { message: text, conversation_id: cid || undefined, market, images: images.length ? images : undefined }) });
  }
  function saveEdit() {
    const t = $('#cb-edit-ta')?.value.trim(), i = S.messages.findIndex((m) => m.id === S.editing);
    if (!t || i < 0 || S.busy) return;
    const snapshot = S.messages, id = S.editing; S.editing = null;
    S.messages = [...snapshot.slice(0, i), { ...snapshot[i], content: t }];
    run({ kind: 'edit', index: i, hideUser: true, snapshot, call: () => api.post(`/ai/chat/messages/${id}/edit`, { message: t }) });
  }
  function regenerate() {
    if (S.busy || !S.cid) return; const snapshot = S.messages, cid = S.cid; S.messages = snapshot.slice(0, -1);
    run({ kind: 'regen', hideUser: true, snapshot, call: () => api.post(`/ai/conversations/${cid}/regenerate`) });
  }

  // ---------------------------------------------------------------- conversations
  function newChat({ keepPanel = false } = {}) {
    S.tok++; S.cid = null; S.title = ''; S.messages = []; S.pending = null; S.editing = null; S.loading = false; S.busy = false;
    setUrl(); drawHead(); drawHistory(); drawThread(); if (!keepPanel) closePanelIfOpen(); if (!small.matches) ta.focus();
  }
  async function openConversation(id, { quiet = false } = {}) {
    const tok = ++S.tok; S.cid = id; S.messages = []; S.pending = null; S.editing = null; S.busy = false; S.loading = true; drawThread(); drawHistory(); if (!quiet) closePanelIfOpen();
    try {
      const c = await api.get('/ai/conversations/' + id); if (tok !== S.tok) return;
      S.title = c.title; S.messages = c.messages; S.loading = false; setUrl();
    } catch (e) { if (tok !== S.tok) return; S.loading = false; S.cid = null; S.title = ''; toast(e.message, 'error'); setUrl(); }
    drawHead(); drawHistory(); drawThread(); scrollEnd(true);
  }
  function askName(current) {
    return new Promise((resolve) => {
      let out = null;
      modal(html`<h2>Rename chat</h2><form id="cb-rn"><input name="t" value="${current}" maxlength="120" aria-label="Chat name" required autocomplete="off"><div class="actions"><button type="button" class="btn btn-ghost" data-close>Cancel</button><button class="btn">Save</button></div></form>`,
        { onMount: (d) => { const f = qs('#cb-rn', d), i = qs('input', f); i.focus(); i.select(); f.addEventListener('submit', (e) => { e.preventDefault(); out = i.value.trim(); d.close(); }); }, onClose: () => resolve(out) });
    });
  }
  async function renameConv(c) {
    const t = await askName(c.title); if (!t || t === c.title) return;
    try { const r = await api.patch('/ai/conversations/' + c.id, { title: t }); S.convs = S.convs.map((x) => (x.id === c.id ? { ...x, ...r } : x)); if (c.id === S.cid) S.title = r.title; drawHistory(); drawHead(); }
    catch (e) { toast(e.message, 'error'); }
  }
  async function deleteConv(c) {
    if (!(await confirmDialog('Delete this chat?', html`“${c.title}” and all its messages will be removed. This can’t be undone.`, { confirmText: 'Delete', danger: true }))) return;
    try { await api.del('/ai/conversations/' + c.id); S.convs = S.convs.filter((x) => x.id !== c.id); if (c.id === S.cid) newChat({ keepPanel: true }); else drawHistory(); }
    catch (e) { toast(e.message, 'error'); }
  }

  // ---------------------------------------------------------------- chart analysis sheet
  function openSheet() {
    if (!S.status?.available) return;
    const def = tfList.includes(state.user?.profile?.defaultTimeframe) ? state.user.profile.defaultTimeframe : '1D'; let tf = def, sel = null;
    const sheet = $('#cb-sheet');
    render(sheet, html`<div class="cb-grab"></div><h2>Analyse a chart</h2><p class="cb-lead">TradeLens calculates the indicators and patterns. The assistant explains them in this chat.</p>
      <label>Instrument</label><div id="cb-sym" class="field"></div>
      <label>Timeframe</label><div class="cb-tfs" role="group" aria-label="Timeframe">${tfList.map((t) => html`<button type="button" data-tf="${t}" aria-pressed="${t === tf}">${t}</button>`)}</div>
      <button class="cb-btn pri" id="cb-go">Analyse chart</button>`);
    instrumentSearch($('#cb-sym'), { market, onSelect: (i) => { sel = i; } });
    sheet.onclick = (e) => { const b = e.target.closest('[data-tf]'); if (b) { tf = b.dataset.tf; qsa('[data-tf]', sheet).forEach((x) => x.setAttribute('aria-pressed', String(x === b))); } };
    $('#cb-go').onclick = () => {
      const input = qs('#cb-sym input', sheet), typed = input.value.trim().toUpperCase(); if (!typed) { toast('Choose an instrument first.', 'warn'); input.focus(); return; }
      const symbol = sel && input.value === sel.display ? sel.symbol : typed;
      if (marketOfSymbol(symbol) !== market) { toast(`${typed} is not a ${M.short} market instrument.`, 'warn'); return; }
      if (S.busy) { toast('Wait for the current answer to finish.', 'info'); return; }
      popLayer(); const cid = S.cid;
      run({ kind: 'chart', text: `Analyse ${symbol} on the ${tf} chart`, call: async () => (await api.post('/ai/chart-analysis', { symbol, market, timeframe: tf, in_chat: true, conversation_id: cid || undefined })).chat });
    };
    pushLayer('sheet'); setTimeout(() => qs('#cb-sym input', sheet)?.focus(), 320);
  }

  // ---------------------------------------------------------------- full-screen pages
  const screenShell = (title, body) => html`<header class="cb-sh"><button class="cb-ib" data-act="close-layer" aria-label="Back">${ic('back')}</button><h2>${title}</h2></header><div class="cb-sb" id="cb-sb"><div class="cb-sc">${body}</div></div>`;
  const loadingBody = html`<div aria-busy="true"><div class="cb-skel" style="width:100%;height:72px"></div><div class="cb-skel" style="width:100%;height:72px"></div></div>`;
  const failBody = (msg, retry) => html`<div class="cb-errbox" role="alert"><span>${msg}</span><button class="cb-btn" data-act="${retry}">Retry</button></div>`;
  const drawScreen = (name, body) => { const s = $('#cb-screen'); const sc = qs('#cb-sb', s)?.scrollTop || 0; render(s, screenShell({ models: 'Model', settings: 'Settings', insights: 'Saved insights' }[name], body)); if (sc) qs('#cb-sb', s).scrollTop = sc; };

  const modelsBody = () => {
    const m = S.models; if (!m) return loadingBody;
    if (!m.available) return html`<p class="cb-lead">The assistant isn’t set up yet, so there are no models to choose from.</p><div class="cb-notice">${m.message || ''} ${isAdmin() ? html`<a href="#/admin/ai">Open AI settings</a>` : ''}</div>`;
    return html`<p class="cb-lead">Free Gemini models available on this server. Your choice applies to every chat you start or continue.</p>
      <div role="radiogroup" aria-label="Model" class="cb-sc">${m.models.map((x) => html`<button class="cb-model" role="radio" aria-checked="${x.id === m.selected}" data-act="pick-model" data-id="${x.id}">
        <span class="cb-gem" aria-hidden="true">${ic('spark', 22)}</span><span class="cb-model-t"><b>${x.label}${x.isDefault ? html`<span class="cb-tag">Server default</span>` : ''}<span class="cb-tag">${x.tier === 'lite' ? 'Fastest' : 'Balanced'}</span></b><span>${x.description}</span><span>Google Gemini</span></span>
        <span class="cb-radio" aria-hidden="true">${ic('check', 15)}</span></button>`)}</div>`;
  };
  async function openModels() {
    drawScreen('models', modelsBody());
    try { S.models = await api.get('/ai/models'); drawHead(); } catch (e) { drawScreen('models', failBody(e.message, 'retry-models')); return; }
    if (topScreen() === 'models') drawScreen('models', modelsBody());
  }
  async function pickModel(id) {
    const before = S.models.selected; S.models.selected = id; drawScreen('models', modelsBody());
    try { S.prefs = await api.put('/ai/preferences', { model: id }); drawHead(); }
    catch (e) { S.models.selected = before; drawScreen('models', modelsBody()); toast(e.message, 'error'); }
  }

  const seg = (name, cur, opts) => html`<div class="cb-seg" role="group" aria-label="${name}">${opts.map(([v, l]) => html`<button type="button" data-act="${name === 'Theme' ? 'theme' : 'length'}" data-v="${v}" aria-pressed="${v === cur}">${l}</button>`)}</div>`;
  const sw = (k, on, label) => html`<button class="sw" role="switch" aria-checked="${on}" aria-label="${label}" data-act="switch" data-k="${k}"><i></i></button>`;
  const settingsBody = () => {
    const s = S.status, theme = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark', p = S.prefs;
    return html`<div class="cb-gh">Profile</div><div class="cb-group"><div class="cb-rowi"><span class="cb-av">${initials(me.fullName)}</span><div class="t"><b>${me.fullName || 'Account'}</b><span>${me.email || ''}</span></div><a class="cb-link" href="#/settings">Account</a></div></div>
      <div class="cb-gh">Appearance</div><div class="cb-group"><div class="cb-rowi"><div class="t"><b>Theme</b><span>Applies to the whole app.</span></div>${seg('Theme', theme, [['dark', 'Dark'], ['light', 'Light']])}</div></div>
      <div class="cb-gh">Chat preferences</div><div class="cb-group">
        <div class="cb-rowi"><div class="t"><b>Reply length</b><span>How much detail the assistant gives.</span></div>${seg('Reply length', p.replyLength, [['concise', 'Concise'], ['balanced', 'Balanced'], ['detailed', 'Detailed']])}</div>
        <div class="cb-rowi"><div class="t"><b>Use my trading data</b><span>Lets the assistant see your paper-account and journal figures to answer questions about your results. Turn off to keep them private.</span></div>${sw('use_context', p.useContext, 'Use my trading data')}</div>
        <div class="cb-rowi cb-enter-row"><div class="t"><b>Enter sends the message</b><span>On computers. On phones, Enter always adds a new line.</span></div>${sw('enter', store.get('tl-ai-enter', '1') !== '0', 'Enter sends the message')}</div></div>
      <div class="cb-gh">AI connection</div><div class="cb-group">
        <div class="cb-rowi"><div class="t"><b>Status</b><span>${s ? (s.available ? `Google Gemini · ${modelLabel(s.model)}${s.supportsImages ? '' : ' · text only'}` : s.message) : 'Checking…'}</span></div><span class="cb-st ${s?.available ? 'on' : 'off'}"><i></i>${s?.available ? 'Connected' : 'Not set up'}</span></div>
        <div class="cb-rowi"><div class="t"><b>API key</b><span>The Gemini key is stored encrypted on the server and managed by an administrator. It is never shown here.</span></div>${isAdmin() ? html`<a class="cb-link" href="#/admin/ai">Manage</a>` : ''}</div></div>
      <div class="cb-gh">Data</div><div class="cb-group"><div class="cb-rowi"><div class="t"><b>Delete all chats</b><span>Removes every conversation, in every market.</span></div><button class="cb-btn danger" data-act="clear-all">Delete all</button></div></div>
      <div class="cb-gh">About</div><div class="cb-group"><div class="cb-rowi"><div class="t"><b>TradeLens assistant</b><span>Powered by Google Gemini. It explains data that TradeLens calculates, can’t place trades and never guarantees profits. For education only, not financial advice.</span></div></div></div>`;
  };
  const openSettings = () => drawScreen('settings', settingsBody());
  async function setPref(changes, revert) {
    try { S.prefs = await api.put('/ai/preferences', changes); } catch (e) { revert(); toast(e.message, 'error'); }
    if (topScreen() === 'settings') openSettings();
  }

  function openInsights() {
    drawScreen('insights', loadingBody);
    api.get('/ai/insights' + qstr({ market })).then((r) => {
      if (topScreen() !== 'insights') return;
      drawScreen('insights', r.items.length ? html`<p class="cb-lead">Trade reviews and chart analyses for the ${M.label}.</p>${r.items.map((i) => html`<div class="cb-ins"><h3><span>${i.kind}${i.periodStart ? ' · ' + i.periodStart + ' → ' + i.periodEnd : ''}${i.tradeId ? html` · <a href="#${mpath(market, '/journal/' + i.tradeId)}">trade #${i.tradeId}</a>` : ''}</span><small>${when(i.createdAt)}</small></h3>${insightBody(i)}</div>`)}`
        : html`<div class="cb-none"><b>No saved insights yet</b><br>Trade reviews from your journal and chart analyses for the ${M.label} are saved here.</div>`);
    }).catch((e) => { if (topScreen() === 'insights') drawScreen('insights', failBody(e.message, 'retry-insights')); });
  }
  function openScreen(name) {
    if (topScreen()) return;
    pushLayer(name);
    ({ models: openModels, settings: openSettings, insights: openInsights })[name]();
    setTimeout(() => qs('#cb-screen .cb-ib')?.focus(), 320);
  }

  // ---------------------------------------------------------------- clicks
  const byId = (id) => S.messages.find((m) => m.id === Number(id));
  el.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-act]'); if (!t || !el.contains(t)) return;
    const a = t.dataset.act, id = t.dataset.id;
    switch (a) {
      case 'new': newChat(); break;
      case 'panel': pushLayer('panel'); setTimeout(() => qs('.cb-new', el)?.focus({ preventScroll: true }), 300); break;
      case 'close-layer': popLayer(); break;
      case 'open': if (Number(id) !== S.cid || S.loading) openConversation(Number(id)); else closePanelIfOpen(); break;
      case 'more': {
        if (t.getAttribute('aria-expanded') === 'true') { closeMenu(); break; }
        const c = S.convs.find((x) => x.id === Number(id)); if (!c) break;
        showMenu(t, [{ label: 'Rename', icon: 'edit', run: () => renameConv(c) }, { label: 'Delete', icon: 'trash', danger: true, run: () => deleteConv(c) }]); break;
      }
      case 'plus':
        if (t.getAttribute('aria-expanded') === 'true') { closeMenu(); break; }
        showMenu(t, [{ label: 'Attach image', icon: 'image', run: () => (S.status?.supportsImages ? file.click() : attach([])) }, { label: 'Analyse a chart', icon: 'chart', run: openSheet }], true); break;
      case 'mic': toggleMic(); break;
      case 'unattach': S.images.splice(Number(t.dataset.i), 1); drawPreviews(); break;
      case 'zoom': modal(html`<img class="cb-lightbox" src="${t.dataset.src}" alt="Attached image"><div class="actions"><button class="btn btn-ghost" data-close>Close</button></div>`); break;
      case 'suggest': { const s = suggestions[Number(t.dataset.i)]; if (s.sheet) openSheet(); else sendMessage(s.text); break; }
      case 'copy': { const m = byId(id); if (m && await copyText(m.content)) { t.innerHTML = ic('check', 17).s; setTimeout(() => { if (t.isConnected) t.innerHTML = ic('copy', 17).s; }, 1400); } else toast('Could not copy.', 'error'); break; }
      case 'edit': if (!S.busy) { S.editing = Number(id); drawThread({ keepScroll: true }); } break;
      case 'edit-cancel': S.editing = null; drawThread({ keepScroll: true }); break;
      case 'edit-save': saveEdit(); break;
      case 'regen': regenerate(); break;
      case 'retry': { const j = S.pending?.job; if (j && !S.busy) { S.pending = null; run(j); } break; }
      case 'screen': openScreen(t.dataset.s); break;
      case 'retry-models': openModels(); break;
      case 'retry-insights': openInsights(); break;
      case 'pick-model': pickModel(id); break;
      case 'theme': { const v = t.dataset.v; applyTheme(v); window.dispatchEvent(new Event('tl:theme')); openSettings(); if (state.user) api.patch('/users/me', { theme: v }).then((u) => { state.user = u; }).catch(() => { /* applied locally */ }); break; }
      case 'length': { const before = S.prefs.replyLength; S.prefs = { ...S.prefs, replyLength: t.dataset.v }; openSettings(); setPref({ reply_length: t.dataset.v }, () => { S.prefs.replyLength = before; }); break; }
      case 'switch': {
        if (t.dataset.k === 'enter') { store.set('tl-ai-enter', store.get('tl-ai-enter', '1') === '0' ? '1' : '0'); openSettings(); break; }
        const before = S.prefs.useContext; S.prefs = { ...S.prefs, useContext: !before }; openSettings(); setPref({ use_context: !before }, () => { S.prefs.useContext = before; }); break;
      }
      case 'clear-all':
        if (await confirmDialog('Delete all chats?', 'Every conversation in every market will be removed. This can’t be undone.', { confirmText: 'Delete all', danger: true })) {
          try { await api.del('/ai/conversations'); S.convs = []; newChat({ keepPanel: true }); toast('All chats deleted.', 'success'); } catch (ex) { toast(ex.message, 'error'); }
        } break;
      default: break;
    }
  });
  el.addEventListener('click', (e) => {   // copy button on code blocks
    const b = e.target.closest('[data-copy-code]'); if (!b) return;
    copyText(b.closest('.md-code')?.querySelector('code')?.textContent || '').then((ok) => { b.textContent = ok ? 'Copied' : 'Failed'; setTimeout(() => { if (b.isConnected) b.textContent = 'Copy'; }, 1400); });
  });
  let searchTimer; $('#cb-q').addEventListener('input', (e) => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { S.q = e.target.value.trim(); loadHistory(); }, 250); });
  cleanups.push(() => clearTimeout(searchTimer));

  // ---------------------------------------------------------------- start
  applyLayers(); drawHead(); drawHistory(); drawThread();
  api.get('/ai/status').then((s) => { S.status = s; }, (e) => { S.status = { available: false, message: e.message }; })
    .then(() => { drawHead(); drawNotice(); drawThread(); });
  api.get('/ai/preferences').then((p) => { S.prefs = p; }, () => { /* defaults */ });
  loadHistory().then(() => { const c = Number(query?.c); if (c) openConversation(c, { quiet: true }); });

  return () => { document.body.classList.remove('is-chat'); cleanups.forEach((f) => f()); closeMenu(); };
}
export function registerAIRoutes(route) { marketRoutes(route, '/ai', { title: 'AI ChatBot', view: aiView }); }
