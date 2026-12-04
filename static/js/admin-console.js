// Admin Console — its own shell (sidebar, top bar, breadcrumbs) and six modules, all talking to the existing /api/admin/* endpoints.
// The server is the only gatekeeper: every endpoint checks the administrator role. Hiding things here is just UI.
import { api } from './api.js';
import { state, logout, toggleTheme } from './auth.js';
import { go } from './router.js';
import { passwordProblems } from './auth-pages.js';
import { ICONS } from './nav.js';
import { html, raw, render, qs, qsa, on, section, empty, errorBox, skeleton, toast, modal, closeModal, confirmDialog, formData, setBusy, debounce } from './ui.js';

// ---------------------------------------------------------------- helpers (pure ones are exported for tests)
export const ACTION_LABEL = {
  'admin.login': 'Signed in', 'admin.password_change': 'Changed their password', 'user.create': 'Created a user account', 'user.role': 'Changed a user’s role',
  'user.enable': 'Activated a user account', 'user.disable': 'Deactivated a user account', 'user.reset_password': 'Reset a user’s password', 'user.delete': 'Deleted a user account',
  'announcement.create': 'Created an announcement', 'announcement.update': 'Edited an announcement', 'announcement.publish': 'Published an announcement',
  'announcement.unpublish': 'Unpublished an announcement', 'announcement.delete': 'Deleted an announcement', 'notification.send': 'Sent a notification', 'ai.config': 'Changed AI settings',
  'ai.key_save': 'Saved the Gemini API key', 'ai.model': 'Changed the AI model', 'ai.key_test': 'Tested the Gemini API key', 'ai.key_remove': 'Removed the Gemini API key',
  'google.config': 'Changed Google login settings', 'google.test': 'Tested the Google login connection', 'google.remove': 'Removed the saved Google login settings',
  'email.config': 'Changed email & password-reset settings', 'email.test': 'Sent a test email', 'email.remove': 'Removed the saved email settings',
};
export const actionLabel = (a) => ACTION_LABEL[a] || String(a || '').replace(/[._]/g, ' ');
// Turns a raw User-Agent string into a readable device name, e.g. "Chrome on Windows" or "Chrome on Pixel 8 (Android 15)".
export function deviceName(ua) {
  const s = String(ua || '').trim();
  if (!s) return 'Unknown device';
  const browser = /Edg(?:e|A|iOS)?\//.test(s) ? 'Edge' : /OPR\/|Opera/.test(s) ? 'Opera' : /Firefox\/|FxiOS\//.test(s) ? 'Firefox'
    : /SamsungBrowser\//.test(s) ? 'Samsung Internet' : /Chrome\/|CriOS\//.test(s) ? 'Chrome' : /Safari\//.test(s) ? 'Safari' : '';
  let os = '';
  const android = s.match(/Android ([\d.]+)(?:; ([^;)]+))?/);
  if (android) os = android[2] && !/^(wv|Mobile)$/i.test(android[2].trim()) ? `${android[2].trim()} (Android ${android[1]})` : `Android ${android[1]}`;
  else if (/iPhone/.test(s)) os = 'iPhone'; else if (/iPad/.test(s)) os = 'iPad';
  else if (/Windows/.test(s)) os = 'Windows'; else if (/Macintosh|Mac OS X/.test(s)) os = 'Mac';
  else if (/CrOS/.test(s)) os = 'ChromeOS'; else if (/Linux/.test(s)) os = 'Linux';
  if (browser && os) return `${browser} on ${os}`;
  if (os) return `${os} device`;
  return browser || s.slice(0, 60);
}
// ---------------------------------------------------------------- 5d. Email & Reset
// The admin enters the mail (SMTP) server once, sends a real test email, and chooses how forgotten-password emails work:
// a reset link, a 6-digit code, or both. The SMTP password is stored encrypted and never sent back (only a masked hint).
export const EMAIL_PRESETS = {
  gmail: { host: 'smtp.gmail.com', port: 587, security: 'starttls', note: 'Gmail: turn on 2-Step Verification, then create a 16-character App Password at myaccount.google.com/apppasswords and paste it as the password. The username and From address are your Gmail address.' },
  outlook: { host: 'smtp-mail.outlook.com', port: 587, security: 'starttls', note: 'Outlook / Microsoft 365: username and From address are your full email address.' },
  brevo: { host: 'smtp-relay.brevo.com', port: 587, security: 'starttls', note: 'Brevo: use the SMTP login and SMTP key from your Brevo account; the From address must be a verified sender.' },
};
export function emailBadge(cfg) {
  if (!cfg?.configured) return ['Not set up', 'neg'];
  if (!cfg.enabled) return ['Reset emails off', 'warn'];
  const t = cfg.lastTest, s = cfg.lastSend;
  if (s && !s.ok && (!t || new Date(s.at) > new Date(t.at))) return ['Last email failed', 'neg'];
  if (!t) return ['Not tested', 'warn'];
  return t.ok ? ['Working', 'pos'] : ['Test failed', 'neg'];
}

function emailView({ el }) {
  const body = shell(el, '/admin/email', 'Email & Reset', 'Set up the mail server so users who forget their password get an email with a reset link or a 6-digit code.');
  let cfg = null;
  render(body, html`<div class="adm-two"><div class="adm-col">
    <section class="adm-card"><div class="adm-card-h"><h2>Mail server (SMTP)</h2><span id="e-badge"></span></div><div id="e-state">${skeleton(2)}</div>
      <form id="e-form" novalidate autocomplete="off">
        <div class="field"><label for="e-preset">Quick fill</label><select id="e-preset"><option value="">Choose a provider…</option><option value="gmail">Gmail</option><option value="outlook">Outlook / Microsoft 365</option><option value="brevo">Brevo</option></select>
          <div class="hint" id="e-preset-note">Or fill the fields below by hand for any other provider.</div></div>
        <div class="field"><label for="e-host">Mail server host</label><input id="e-host" type="text" spellcheck="false" autocomplete="off" placeholder="smtp.gmail.com"></div>
        <div class="field"><label for="e-port">Port</label><input id="e-port" type="number" min="1" max="65535" placeholder="587"></div>
        <div class="field"><label for="e-security">Security</label><select id="e-security"><option value="starttls">STARTTLS (port 587)</option><option value="ssl">SSL / TLS (port 465)</option><option value="none">None (only for a trusted local relay)</option></select></div>
        <div class="field"><label for="e-user">Username</label><input id="e-user" type="text" spellcheck="false" autocomplete="off" placeholder="you@gmail.com"></div>
        <div class="field"><label for="e-pass">Password</label><input id="e-pass" type="password" autocomplete="new-password" spellcheck="false" placeholder="App password">
          <div class="hint" id="e-pass-hint">Stored encrypted and never shown again.</div></div>
        <div class="field"><label for="e-from">From address</label><input id="e-from" type="text" spellcheck="false" autocomplete="off" placeholder="you@gmail.com"></div>
        <div class="field"><label for="e-fromname">From name</label><input id="e-fromname" type="text" autocomplete="off" placeholder="TradeLens"></div>
        <h3 class="adm-sub">Forgot-password emails</h3>
        <label class="adm-check"><input type="checkbox" id="e-enabled"> Let users reset a forgotten password by email</label>
        <fieldset class="adm-radios"><legend>What should the email contain?</legend>
          <label><input type="radio" name="e-method" value="link"> Reset link</label><label><input type="radio" name="e-method" value="otp"> 6-digit code</label><label><input type="radio" name="e-method" value="both"> Both</label></fieldset>
        <div class="field"><label for="e-minutes">Valid for (minutes)</label><input id="e-minutes" type="number" min="5" max="120" placeholder="30"></div>
        <div class="field"><label for="e-base">Site address used in the link</label><input id="e-base" type="text" spellcheck="false" autocomplete="off" placeholder="${location.origin}">
          <div class="hint">The address people open TradeLens on. Reset links are built from this, so set it to your real address (it is not taken from the browser, which keeps the link safe from forgery).</div></div>
        <div id="e-err" class="alert warn" role="alert" hidden></div>
        <div class="adm-formactions"><button class="btn" type="submit" id="e-save">Save settings</button><button class="btn btn-danger" type="button" id="e-remove" hidden>Remove saved settings</button></div>
      </form></section></div>
    <div class="adm-col"><section class="adm-card"><div class="adm-card-h"><h2>Send a test email</h2></div>
      <p class="muted">Sends a real message with the values in the form (nothing needs to be saved first) and shows the exact reason if the mail server says no.</p>
      <div class="field"><label for="e-to">Send the test to</label><input id="e-to" type="email" autocomplete="off" placeholder="${state.user?.email || 'you@example.com'}"></div>
      <div class="adm-formactions"><button class="btn btn-ghost" type="button" id="e-test">Send test email</button></div><div id="e-result" style="margin-top:12px"></div></section>
      <section class="adm-card"><div class="adm-card-h"><h2>Last real reset email</h2></div><div id="e-last"></div></section></div></div>`);

  const $ = (id) => qs(id, el);
  const showErr = (m) => { const e = $('#e-err'); e.textContent = m || ''; e.hidden = !m; };
  const method = () => qs('input[name="e-method"]:checked', el)?.value || 'both';
  const values = () => ({ host: $('#e-host').value.trim(), port: Number($('#e-port').value) || 587, security: $('#e-security').value, username: $('#e-user').value.trim(),
    from_addr: $('#e-from').value.trim(), from_name: $('#e-fromname').value.trim() || 'TradeLens', base_url: $('#e-base').value.trim(), method: method(),
    minutes: Number($('#e-minutes').value) || 30, enabled: $('#e-enabled').checked });
  const drawBadge = () => { const [t, tone] = emailBadge(cfg); render($('#e-badge'), html`<span class="badge ${tone}">${t}</span>`); };
  const drawLast = () => {
    const s = cfg.lastSend;
    render($('#e-last'), s ? html`<div class="alert ${s.ok ? 'info' : 'warn'}" role="status"><b>${s.ok ? 'Delivered to the mail server.' : 'Failed.'}</b><div class="adm-detail">${s.message}</div><div class="muted adm-detail">${fmt(s.at)}</div></div>`
      : html`<p class="muted">No reset email has been sent yet. When a user asks for one, the result appears here — so a mail problem is never silent.</p>`);
  };
  const drawState = () => {
    render($('#e-state'), !cfg.configured
      ? html`<div class="alert warn"><b>Email is not set up.</b> Users who press “Forgot password” will not receive anything until you save a mail server here.</div>`
      : cfg.source === 'environment'
        ? html`<div class="alert info"><b>Using the server’s <code>SMTP_*</code> settings.</b> Fill in the host below and save to manage them here instead. The reset options at the bottom apply either way.</div>`
        : html`<div class="alert ${cfg.enabled ? 'info' : 'warn'}"><b>${cfg.enabled ? 'Reset emails are ON.' : 'Saved, but reset emails are switched off.'}</b> Password: ${cfg.password.configured ? html`<code>${cfg.password.hint}</code> (encrypted)` : 'not set'}.</div>
          ${cfg.password.unreadable ? html`<div class="alert warn" role="alert">The saved password can no longer be read, because the server’s <code>SECRET_KEY</code> changed. Enter it again and save.</div>` : ''}`);
    $('#e-remove').hidden = cfg.source !== 'database';
    $('#e-pass-hint').textContent = cfg.password.configured ? `A password is saved (${cfg.password.hint}). Leave this empty to keep it, or type a new one to replace it.` : 'Stored encrypted and never shown again.';
    drawBadge(); drawLast();
  };
  const fillForm = () => {
    $('#e-host').value = cfg.host || ''; $('#e-port').value = cfg.port || 587; $('#e-security').value = cfg.security || 'starttls'; $('#e-user').value = cfg.username || '';
    $('#e-from').value = cfg.configured ? cfg.fromAddr || '' : ''; $('#e-fromname').value = cfg.fromName || 'TradeLens'; $('#e-base').value = cfg.baseUrl || ''; $('#e-minutes').value = cfg.minutes || 30;
    $('#e-pass').value = ''; $('#e-enabled').checked = !!cfg.enabled; const r = qs(`input[name="e-method"][value="${cfg.method || 'both'}"]`, el); if (r) r.checked = true;
  };
  const drawTest = (t) => render($('#e-result'), t ? html`<div class="alert ${t.ok ? 'info' : 'warn'}" role="status"><b>${t.ok ? 'Accepted.' : 'Not working yet.'}</b><div class="adm-detail">${t.message}</div><div class="muted adm-detail">${fmt(t.checkedAt || t.at)}</div></div>` : '');
  const reload = async () => { cfg = await api.get('/admin/email-config'); drawState(); };

  api.get('/admin/email-config').then((c) => { cfg = c; drawState(); fillForm(); drawTest(c.lastTest); }).catch((e) => { render($('#e-state'), errorBox(e.message)); });

  $('#e-preset').addEventListener('change', (e) => {
    const p = EMAIL_PRESETS[e.target.value]; if (!p) return;
    $('#e-host').value = p.host; $('#e-port').value = p.port; $('#e-security').value = p.security; $('#e-preset-note').textContent = p.note;
  });
  $('#e-port').addEventListener('change', () => { const p = Number($('#e-port').value); if (p === 465) $('#e-security').value = 'ssl'; else if (p === 587) $('#e-security').value = 'starttls'; });
  $('#e-user').addEventListener('change', () => { if (!$('#e-from').value) $('#e-from').value = $('#e-user').value.trim(); });

  $('#e-test').addEventListener('click', async (e) => {
    if (!cfg) return; const v = values(); showErr('');
    if (!v.host && !cfg.host) return showErr('Enter the mail server host first.');
    const b = e.currentTarget; setBusy(b, true, 'Sending…'); render($('#e-result'), html`<p class="muted" aria-busy="true">Contacting the mail server — this can take a few seconds…</p>`);
    try {
      const to = $('#e-to').value.trim();
      const r = await api.post('/admin/email-config/test', { ...(to ? { to } : {}), host: v.host, port: v.port, security: v.security, username: v.username, from_addr: v.from_addr, from_name: v.from_name, ...($('#e-pass').value ? { password: $('#e-pass').value } : {}) });
      drawTest(r); try { await reload(); } catch { /* result already on screen */ }
    } catch (ex) { drawTest(null); showErr(ex.message); }
    setBusy(b, false);
  });

  $('#e-form').addEventListener('submit', async (e) => {
    e.preventDefault(); if (!cfg) return; showErr('');
    const v = values(), pw = $('#e-pass').value;
    if (v.enabled && !v.host && !cfg.configured) return showErr('Enter the mail server host — without one, no email can be sent.');
    if (v.enabled && cfg.lastTest && !cfg.lastTest.ok && !(await confirmDialog('The last test failed', 'Users may not receive reset emails with these settings. Save and keep reset emails switched on anyway?', { confirmText: 'Save anyway' }))) return;
    const b = $('#e-save'); setBusy(b, true, 'Saving…');
    try {
      cfg = await api.put('/admin/email-config', { ...v, ...(pw ? { password: pw } : {}) });
      $('#e-pass').value = ''; drawState(); fillForm(); toast(cfg.enabled ? 'Saved — reset emails are on. Send a test email to confirm.' : 'Saved — reset emails are off', 'success');
    } catch (ex) { showErr(ex.message); }
    setBusy(b, false);
  });

  $('#e-remove').addEventListener('click', async () => {
    if (!(await confirmDialog('Remove the saved email settings?', 'The mail server and password saved here are deleted. Users will not receive reset emails unless the server has SMTP_* settings, which then take over.', { confirmText: 'Remove', danger: true }))) return;
    try { cfg = await api.del('/admin/email-config'); drawState(); fillForm(); drawTest(null); toast('Email settings removed', 'success'); } catch (ex) { toast(ex.message, 'error'); }
  });
}

export const PRIORITY = { info: ['Normal', ''], warning: ['High', 'warn'], critical: ['Urgent', 'neg'] };
export const initials = (name) => (String(name || '?').trim().split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() || '').join('') || '?');
const fmt = (iso, time = true) => (iso ? new Date(iso).toLocaleString(undefined, time ? { dateStyle: 'medium', timeStyle: 'short' } : { dateStyle: 'medium' }) : '—');
const statusBadge = (active) => html`<span class="badge ${active ? 'pos' : 'neg'}">${active ? 'Active' : 'Inactive'}</span>`;
const svg = (p) => raw(`<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`);
const ICON = { users: svg('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.6 3.2-5.5 6.5-5.5s5.9 1.9 6.5 5.5M16 4.5a3.5 3.5 0 010 7M18 14.8c1.9.7 3.2 2.4 3.5 5.2"/>'),
  logout: svg('<path d="M10 4H5v16h5M15 8l4 4-4 4M19 12H9"/>'),
  key: svg('<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3"/>'),
  mail: svg('<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>') };

const NAV = [['Overview', [['/admin/dashboard', 'Dashboard', raw(ICONS.dashboard)]]], ['User management', [['/admin/users', 'All Users', ICON.users]]],
  ['Communication', [['/admin/announcements', 'Announcements', raw(ICONS.megaphone)], ['/admin/notifications', 'Notifications', raw(ICONS.alerts)]]],
  ['System', [['/admin/ai', 'AI Settings', raw(ICONS.ai)], ['/admin/google', 'Google Login', ICON.key], ['/admin/email', 'Email & Reset', ICON.mail], ['/admin/logs', 'Activity Logs', raw(ICONS.history)]]], ['Account', [['/admin/settings', 'Admin Settings', raw(ICONS.settings)], ['#logout', 'Logout', ICON.logout]]]];

// ---------------------------------------------------------------- shell
function shell(el, path, title, subtitle, actions = '') {
  const collapsed = localStorage.getItem('tl-adm-collapsed') === '1', u = state.user;
  const crumbs = path === '/admin/dashboard' ? html`<b>Dashboard</b>` : html`<a href="#/admin/dashboard">Admin</a><span aria-hidden="true">/</span><b>${title}</b>`;
  render(el, html`<div class="adm ${collapsed ? 'collapsed' : ''}" id="adm"><div class="adm-backdrop" data-adm="close"></div>
    <aside class="adm-side" aria-label="Admin navigation"><div class="adm-brand"><svg viewBox="0 0 40 40" width="38" height="38" aria-hidden="true"><defs><linearGradient id="adm-g" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#6A2BFF"/><stop offset="1" stop-color="#B27BFF"/></linearGradient></defs><rect x="4" y="22" width="6" height="14" rx="1.6" fill="url(#adm-g)"/><rect x="13" y="16" width="6" height="20" rx="1.6" fill="url(#adm-g)"/><rect x="22" y="20" width="6" height="16" rx="1.6" fill="url(#adm-g)"/><path d="M4 17l9-7 7 5 14-11" fill="none" stroke="#C9A8FF" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/><path d="M27 4h8v8" fill="none" stroke="#C9A8FF" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg><span class="adm-label"><b>TradeLens</b><small>Admin Console</small></span></div>
      <nav>${NAV.map(([g, items]) => html`<div class="adm-group adm-label">${g}</div>${items.map(([href, label, icon]) => href === '#logout'
        ? html`<button type="button" class="adm-link" data-adm="logout" title="${label}"><span class="adm-ic">${icon}</span><span class="adm-label">${label}</span></button>`
        : html`<a class="adm-link" href="#${href}" ${path === href ? raw('aria-current="page"') : ''} title="${label}"><span class="adm-ic">${icon}</span><span class="adm-label">${label}</span></a>`)}`)}</nav>
      <a class="adm-back" href="#/dashboard" title="Open the trading app"><span class="adm-ic">${raw(ICONS.trade)}</span><span class="adm-label">Open trading app</span></a></aside>
    <div class="adm-main"><header class="adm-top"><button type="button" class="adm-iconbtn" data-adm="toggle" aria-label="Collapse or expand the menu" aria-expanded="${!collapsed}">${raw('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>')}</button>
      <nav class="adm-crumbs" aria-label="Breadcrumb">${crumbs}</nav><div class="adm-top-r"><button type="button" class="adm-iconbtn" data-adm="theme" aria-label="Switch light/dark theme"><span class="i-moon">${raw(ICONS.moon)}</span><span class="i-sun">${raw(ICONS.sun)}</span></button>
      <div class="adm-menu-wrap"><button type="button" class="adm-user" data-adm="menu" aria-haspopup="menu" aria-expanded="false"><span class="adm-avatar" aria-hidden="true">${initials(u?.fullName)}</span><span class="adm-who"><b>${u?.fullName}</b><small>Administrator</small></span></button>
        <div class="adm-menu" role="menu" hidden><a role="menuitem" href="#/admin/settings">Admin Settings</a><a role="menuitem" href="#/dashboard">Open trading app</a><button type="button" role="menuitem" data-adm="logout">Logout</button></div></div></div></header>
      <main class="adm-content" id="adm-content" tabindex="-1"><div class="adm-head"><div><h1>${title}</h1>${subtitle ? html`<p class="muted">${subtitle}</p>` : ''}</div><div class="adm-actions" id="adm-actions">${actions}</div></div><div id="adm-body"></div></main></div></div>`);
  wireShell(el);
  return qs('#adm-body', el);
}
function wireShell(el) {
  const adm = qs('#adm', el), isMobile = () => window.matchMedia('(max-width: 900px)').matches;
  const closeMenu = () => { qs('.adm-menu', el).hidden = true; qs('[data-adm="menu"]', el).setAttribute('aria-expanded', 'false'); };
  adm.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-adm]'); if (!b) { if (!e.target.closest('.adm-menu-wrap')) closeMenu(); return; }
    const k = b.dataset.adm;
    if (k === 'toggle') { if (isMobile()) adm.classList.toggle('open'); else { const c = adm.classList.toggle('collapsed'); localStorage.setItem('tl-adm-collapsed', c ? '1' : '0'); b.setAttribute('aria-expanded', String(!c)); } }
    else if (k === 'close') adm.classList.remove('open');
    else if (k === 'theme') { await toggleTheme(); }
    else if (k === 'menu') { const m = qs('.adm-menu', el); m.hidden = !m.hidden; b.setAttribute('aria-expanded', String(!m.hidden)); }
    else if (k === 'logout') { try { await logout(); } finally { go('/login'); } }
  });
  adm.addEventListener('keydown', (e) => { if (e.key === 'Escape') { closeMenu(); adm.classList.remove('open'); } });
  adm.addEventListener('click', (e) => { if (e.target.closest('.adm-link[href]')) adm.classList.remove('open'); });
}
const statCard = (label, value, sub, tone = '') => html`<div class="adm-stat ${tone}"><div class="adm-stat-l">${label}</div><div class="adm-stat-v">${value}</div><div class="adm-stat-s">${sub || ''}</div></div>`;

// ---------------------------------------------------------------- 1. Dashboard
function dashboardView({ el }) {
  const body = shell(el, '/admin/dashboard', 'Dashboard', 'A quick overview of your TradeLens community.');
  section(body, () => api.get('/admin/stats'), (s) => html`
    <div class="adm-stats">${statCard('Total registered users', s.users, 'Excludes administrators')}${statCard('Active users', s.activeUsers, 'Can log in', 'ok')}
      ${statCard('Inactive users', s.inactiveUsers, 'Deactivated accounts', s.inactiveUsers ? 'bad' : '')}${statCard('Announcements', s.announcements, `${s.publishedAnnouncements} published · ${s.draftAnnouncements} draft${s.draftAnnouncements === 1 ? '' : 's'}`)}</div>
    <section class="adm-card"><div class="adm-card-h"><h2>Recent administrative activity</h2><a href="#/admin/logs">View all →</a></div>
      ${s.recentActivity.length ? html`<ul class="adm-feed">${s.recentActivity.map((e) => html`<li><span class="adm-dot" aria-hidden="true"></span><div><b>${e.adminName || 'An administrator'}</b> ${actionLabel(e.action).toLowerCase()}${e.targetName ? html` — ${e.targetName}` : ''}${e.detail ? html`<div class="muted adm-detail">${e.detail}</div>` : ''}</div><time class="muted" datetime="${e.createdAt}">${fmt(e.createdAt)}</time></li>`)}</ul>` : empty('No activity yet', 'Administrative actions will appear here.')}</section>`);
}

// ---------------------------------------------------------------- 2. All Users
function usersView({ el }) {
  const body = shell(el, '/admin/users', 'All Users', 'Search accounts, see who is active, and activate or deactivate access.');
  let rows = [], page = 1, q = '', status = '';
  const PAGE = 20;
  render(body, html`<div class="adm-toolbar"><input id="u-q" type="search" placeholder="Search by name or email" aria-label="Search users" autocomplete="off"><select id="u-st" aria-label="Filter by status"><option value="">All statuses</option><option value="active">Active</option><option value="inactive">Inactive</option></select><span class="muted" id="u-count" aria-live="polite"></span></div><div id="u-table"></div>`);
  const draw = () => {
    qs('#u-count', el).textContent = `${rows.length} user${rows.length === 1 ? '' : 's'}`;
    const pages = Math.max(1, Math.ceil(rows.length / PAGE)); page = Math.min(page, pages); const view = rows.slice((page - 1) * PAGE, page * PAGE);
    render(qs('#u-table', el), rows.length ? html`<div class="table-wrap"><table class="adm-table"><thead><tr><th>User</th><th>Registered</th><th>Last login</th><th>Status</th><th class="num">Actions</th></tr></thead><tbody>${view.map((u) => html`<tr>
      <td><div class="adm-usercell"><span class="adm-avatar sm" aria-hidden="true">${initials(u.fullName)}</span><div><b>${u.fullName}</b>${u.role === 'admin' ? html` <span class="badge">Admin</span>` : ''}<div class="muted adm-detail">${u.email}</div></div></div></td>
      <td>${fmt(u.createdAt, false)}</td><td>${u.lastLoginAt ? fmt(u.lastLoginAt) : html`<span class="muted">Never</span>`}</td><td>${statusBadge(u.isActive)}</td>
      <td class="num nowrap"><button class="btn btn-ghost btn-sm" data-view="${u.id}">Details</button> <button class="btn btn-sm ${u.isActive ? 'btn-danger' : ''}" data-toggle="${u.id}">${u.isActive ? 'Deactivate' : 'Activate'}</button></td></tr>`)}</tbody></table></div>
      ${pages > 1 ? html`<div class="adm-pager"><button class="btn btn-ghost btn-sm" data-pg="-1" ${page === 1 ? raw('disabled') : ''}>← Previous</button><span class="muted">Page ${page} of ${pages}</span><button class="btn btn-ghost btn-sm" data-pg="1" ${page === pages ? raw('disabled') : ''}>Next →</button></div>` : ''}`
      : empty(q || status ? 'No users match your search' : 'No users yet', q || status ? 'Try a different name, email or status.' : ''));
  };
  const load = async () => { render(qs('#u-table', el), skeleton(5)); try { rows = (await api.get('/admin/users' + (q || status ? '?' + new URLSearchParams({ ...(q ? { q } : {}), ...(status ? { status } : {}) }) : ''))).items; page = 1; draw(); } catch (e) { render(qs('#u-table', el), errorBox(e.message)); qs('#u-table [data-retry]', el)?.addEventListener('click', load); } };
  qs('#u-q', el).addEventListener('input', debounce((e) => { q = e.target.value.trim(); load(); }, 300));
  qs('#u-st', el).addEventListener('change', (e) => { status = e.target.value; load(); });
  on(el, 'click', '[data-pg]', (_, b) => { page += Number(b.dataset.pg); draw(); });
  on(el, 'click', '[data-view]', async (_, b) => {
    try {
      const u = await api.get('/admin/users/' + b.dataset.view);
      modal(html`<h2>${u.fullName} ${statusBadge(u.isActive)}</h2><dl class="adm-dl"><dt>Email</dt><dd>${u.email}</dd><dt>Role</dt><dd>${u.role === 'admin' ? 'Administrator' : 'User'}</dd><dt>Registered</dt><dd>${fmt(u.createdAt)}</dd><dt>Last login</dt><dd>${u.lastLoginAt ? fmt(u.lastLoginAt) : 'Never'}</dd>
        <dt>Preferred market</dt><dd>${u.primaryMarket || '—'}</dd><dt>Experience</dt><dd>${u.experienceLevel ? u.experienceLevel[0] + u.experienceLevel.slice(1).toLowerCase() : '—'}</dd><dt>Default timeframe</dt><dd>${u.defaultTimeframe || '—'}</dd>
        <dt>Setup finished</dt><dd>${u.onboardingCompleted ? 'Yes' : 'No'}</dd><dt>Orders placed</dt><dd>${u.orders ?? 0}</dd><dt>Journal entries</dt><dd>${u.journalTrades ?? 0}</dd><dt>Signed-in devices</dt><dd>${u.activeSessions}</dd></dl>
        <div class="actions"><button class="btn btn-ghost" data-close>Close</button></div>`);
    } catch (e) { toast(e.message, 'error'); }
  });
  on(el, 'click', '[data-toggle]', async (_, b) => {
    const u = rows.find((x) => x.id === Number(b.dataset.toggle)); if (!u) return;
    const next = !u.isActive;
    const ok = await confirmDialog(next ? 'Activate this account?' : 'Deactivate this account?',
      html`<p><b>${u.fullName}</b> (${u.email})</p><p>${next ? 'They will be able to log in again.' : 'They will be signed out immediately and cannot log in until you activate the account again. Their data is kept.'}</p>`, { confirmText: next ? 'Activate' : 'Deactivate', danger: !next });
    if (!ok) return;
    try { await api.patch('/admin/users/' + u.id, { is_active: next }); toast(next ? 'Account activated' : 'Account deactivated', 'success'); load(); } catch (e) { toast(e.message, 'error', 7000); }
  });
  load();
}

// ---------------------------------------------------------------- 3. Announcements
function annForm(a) {
  const e = !!a;
  return html`<h2>${e ? 'Edit announcement' : 'New announcement'}</h2><form id="ann-form" novalidate>
    <div class="field"><label for="a-title">Title <span class="muted">(optional)</span></label><input id="a-title" name="title" maxlength="120" value="${a?.title ?? ''}" placeholder="e.g. Scheduled maintenance"></div>
    <div class="field"><label for="a-msg">Message</label><textarea id="a-msg" name="message" maxlength="500" rows="4" required>${a?.message ?? ''}</textarea><div class="hint" id="a-count" aria-live="polite"></div></div>
    <div class="field"><label for="a-lv">Priority</label><select id="a-lv" name="level">${Object.entries(PRIORITY).map(([k, [l]]) => html`<option value="${k}" ${(a?.level || 'info') === k ? 'selected' : ''}>${l}</option>`)}</select><div class="hint">Normal is a blue notice, High is amber, Urgent is red.</div></div>
    ${e ? '' : html`<label class="adm-check"><input type="checkbox" name="published" checked> Publish immediately (untick to save as a draft)</label>`}
    <div id="a-err" class="alert warn" role="alert" hidden></div><div class="actions"><button type="button" class="btn btn-ghost" data-close>Cancel</button><button class="btn" type="submit">${e ? 'Save changes' : 'Create announcement'}</button></div></form>`;
}
function announcementsView({ el }) {
  const body = shell(el, '/admin/announcements', 'Announcements', 'Published announcements appear on every user’s Announcements page and as a banner.', html`<button class="btn" id="ann-new">＋ New announcement</button>`);
  let rows = [], filter = 'all';
  render(body, html`<div class="adm-tabs" role="tablist" aria-label="Filter announcements">${[['all', 'All'], ['published', 'Published'], ['draft', 'Drafts']].map(([k, l]) => html`<button role="tab" data-f="${k}" aria-selected="${k === filter}">${l}</button>`)}</div><div id="ann-list"></div>`);
  const draw = () => {
    qsa('[data-f]', el).forEach((b) => b.setAttribute('aria-selected', String(b.dataset.f === filter)));
    const list = rows.filter((a) => filter === 'all' || (filter === 'published') === a.published);
    render(qs('#ann-list', el), list.length ? html`<div class="table-wrap"><table class="adm-table"><thead><tr><th>Announcement</th><th>Priority</th><th>Status</th><th>Created</th><th class="num">Actions</th></tr></thead><tbody>${list.map((a) => html`<tr>
      <td>${a.title ? html`<b>${a.title}</b><div class="adm-detail">${a.message}</div>` : html`${a.message}`}</td><td><span class="badge ${PRIORITY[a.level]?.[1] || ''}">${PRIORITY[a.level]?.[0] || a.level}</span></td>
      <td><span class="badge ${a.published ? 'pos' : ''}">${a.published ? 'Published' : 'Draft'}</span></td><td>${fmt(a.createdAt)}${a.updatedAt ? html`<div class="muted adm-detail">edited ${fmt(a.updatedAt)}</div>` : ''}</td>
      <td class="num nowrap"><button class="btn btn-ghost btn-sm" data-edit="${a.id}">Edit</button> <button class="btn btn-ghost btn-sm" data-pub="${a.id}">${a.published ? 'Unpublish' : 'Publish'}</button> <button class="btn btn-danger btn-sm" data-del="${a.id}">Delete</button></td></tr>`)}</tbody></table></div>`
      : empty(filter === 'draft' ? 'No drafts' : filter === 'published' ? 'Nothing is published' : 'No announcements yet', 'Create one with “New announcement”.'));
  };
  const load = async () => { render(qs('#ann-list', el), skeleton(4)); try { rows = (await api.get('/admin/announcements')).items; draw(); } catch (e) { render(qs('#ann-list', el), errorBox(e.message)); qs('#ann-list [data-retry]', el)?.addEventListener('click', load); } };
  const open = (a) => modal(annForm(a), { onMount: (d) => {
    const f = qs('#ann-form', d), msg = qs('#a-msg', d), cnt = qs('#a-count', d), upd = () => { cnt.textContent = `${msg.value.length} / 500`; }; msg.addEventListener('input', upd); upd();
    f.addEventListener('submit', async (ev) => {
      ev.preventDefault(); const dta = formData(f), err = qs('#a-err', d); err.hidden = true;
      if (!(dta.message || '').trim()) { err.textContent = 'Please write the announcement message.'; err.hidden = false; return; }
      const b = qs('button[type=submit]', f); setBusy(b, true, 'Saving…');
      try {
        if (a) await api.patch('/admin/announcements/' + a.id, { title: dta.title || null, message: dta.message, level: dta.level });
        else await api.post('/admin/announcements', { title: dta.title || null, message: dta.message, level: dta.level, published: dta.published === 'on' || dta.published === true });
        closeModal(); toast(a ? 'Announcement updated' : 'Announcement created', 'success'); load();
      } catch (ex) { err.textContent = ex.message; err.hidden = false; setBusy(b, false); }
    });
  } });
  qs('#ann-new', el).addEventListener('click', () => open(null));
  on(el, 'click', '[data-f]', (_, b) => { filter = b.dataset.f; draw(); });
  on(el, 'click', '[data-edit]', (_, b) => open(rows.find((x) => x.id === Number(b.dataset.edit))));
  on(el, 'click', '[data-pub]', async (_, b) => { const a = rows.find((x) => x.id === Number(b.dataset.pub)); try { await api.patch('/admin/announcements/' + a.id, { published: !a.published }); toast(a.published ? 'Announcement unpublished' : 'Announcement published', 'success'); load(); } catch (e) { toast(e.message, 'error'); } });
  on(el, 'click', '[data-del]', async (_, b) => {
    const a = rows.find((x) => x.id === Number(b.dataset.del));
    if (!(await confirmDialog('Delete this announcement?', html`<p>${a.title || a.message}</p><p>This permanently removes it. Use <b>Unpublish</b> instead if you may need it again.</p>`, { confirmText: 'Delete', danger: true }))) return;
    try { await api.del('/admin/announcements/' + a.id); toast('Announcement deleted', 'success'); load(); } catch (e) { toast(e.message, 'error'); }
  });
  load();
}

// ---------------------------------------------------------------- 4. Notifications
const CATEGORIES = [['general', 'General'], ['update', 'Product update'], ['maintenance', 'Maintenance'], ['security', 'Security'], ['trading', 'Trading']];
const catName = (k) => (CATEGORIES.find(([x]) => x === k) || [, k])[1];
function notificationsView({ el }) {
  const body = shell(el, '/admin/notifications', 'Notifications', 'Send a message to everyone or to chosen users. They see it on their Notifications page.');
  let users = [], picked = new Set();
  render(body, html`<div class="adm-two"><section class="adm-card"><div class="adm-card-h"><h2>Send a notification</h2></div>
    <form id="n-form" novalidate>
      <fieldset class="adm-radios"><legend>Send to</legend><label><input type="radio" name="audience" value="all" checked> All active users</label><label><input type="radio" name="audience" value="selected"> Selected users</label></fieldset>
      <div id="n-picker" hidden><input id="n-q" type="search" placeholder="Search users to add" aria-label="Search users" autocomplete="off"><div class="adm-pick" id="n-list" role="group" aria-label="Users"></div><div class="hint" id="n-sel" aria-live="polite">0 selected</div></div>
      <div class="field"><label for="n-cat">Category</label><select id="n-cat" name="category">${CATEGORIES.map(([k, l]) => html`<option value="${k}">${l}</option>`)}</select></div>
      <div class="field"><label for="n-title">Title</label><input id="n-title" name="title" maxlength="120" required></div>
      <div class="field"><label for="n-msg">Message</label><textarea id="n-msg" name="message" maxlength="1000" rows="5" required></textarea><div class="hint" id="n-count">0 / 1000</div></div>
      <div id="n-err" class="alert warn" role="alert" hidden></div><button class="btn" type="submit">Send notification</button></form></section>
    <section class="adm-card"><div class="adm-card-h"><h2>Sent notifications</h2></div><div id="n-hist"></div></section></div>`);
  const hist = () => section(qs('#n-hist', el), () => api.get('/admin/notifications'), (r) => (r.items.length ? html`<div class="table-wrap"><table class="adm-table"><thead><tr><th>Notification</th><th>Recipients</th><th>Read</th><th>Sent</th></tr></thead><tbody>${r.items.map((n) => html`<tr class="adm-click" data-batch="${n.batchId}" tabindex="0">
    <td><b>${n.title}</b> <span class="badge">${catName(n.category)}</span><div class="adm-detail muted">${n.message}</div></td><td>${n.recipients}</td><td>${n.read} of ${n.recipients}<div class="muted adm-detail">${n.unread} unread</div></td><td>${fmt(n.sentAt)}<div class="muted adm-detail">${n.sentBy || ''}</div></td></tr>`)}</tbody></table></div>` : empty('Nothing sent yet', 'Notifications you send will be listed here.')));
  const drawPick = () => {
    const t = qs('#n-q', el).value.trim().toLowerCase(), list = users.filter((u) => !t || u.fullName.toLowerCase().includes(t) || u.email.toLowerCase().includes(t)).slice(0, 60);
    render(qs('#n-list', el), list.length ? html`${list.map((u) => html`<label class="adm-pickrow"><input type="checkbox" data-u="${u.id}" ${picked.has(u.id) ? raw('checked') : ''}> <span><b>${u.fullName}</b> <span class="muted">${u.email}</span></span></label>`)}` : html`<div class="muted" style="padding:8px">No matching users.</div>`);
    qs('#n-sel', el).textContent = `${picked.size} selected`;
  };
  const f = qs('#n-form', el);
  on(el, 'change', 'input[name=audience]', async (_, r) => { const sel = r.value === 'selected'; qs('#n-picker', el).hidden = !sel; if (sel && !users.length) { try { users = (await api.get('/admin/users?status=active')).items; } catch (e) { toast(e.message, 'error'); } } if (sel) drawPick(); });
  qs('#n-q', el).addEventListener('input', debounce(drawPick, 150));
  on(el, 'change', '[data-u]', (_, c) => { const id = Number(c.dataset.u); c.checked ? picked.add(id) : picked.delete(id); qs('#n-sel', el).textContent = `${picked.size} selected`; });
  qs('#n-msg', el).addEventListener('input', (e) => { qs('#n-count', el).textContent = `${e.target.value.length} / 1000`; });
  f.addEventListener('submit', async (e) => {
    e.preventDefault(); const d = formData(f), err = qs('#n-err', el); err.hidden = true;
    const fail = (m) => { err.textContent = m; err.hidden = false; };
    if (!(d.title || '').trim()) return fail('Please enter a title.');
    if (!(d.message || '').trim()) return fail('Please write the message.');
    if (d.audience === 'selected' && !picked.size) return fail('Choose at least one user.');
    const who = d.audience === 'all' ? 'all active users' : `${picked.size} selected user${picked.size === 1 ? '' : 's'}`;
    if (!(await confirmDialog('Send this notification?', html`<p><b>${d.title}</b></p><p>It will be sent to <b>${who}</b> and cannot be recalled.</p>`, { confirmText: 'Send' }))) return;
    const b = qs('button[type=submit]', f); setBusy(b, true, 'Sending…');
    try { const r = await api.post('/admin/notifications', { title: d.title, message: d.message, category: d.category, audience: d.audience, user_ids: d.audience === 'selected' ? [...picked] : [] });
      toast(`Sent to ${r.recipients} user${r.recipients === 1 ? '' : 's'}`, 'success'); f.reset(); picked = new Set(); qs('#n-picker', el).hidden = true; qs('#n-count', el).textContent = '0 / 1000'; hist(); }
    catch (ex) { fail(ex.message); }
    setBusy(b, false);
  });
  const openBatch = async (id) => {
    try { const r = await api.get('/admin/notifications/' + id);
      modal(html`<h2>Recipients</h2><div class="table-wrap" style="max-height:50vh;overflow:auto"><table class="adm-table"><thead><tr><th>User</th><th>Status</th></tr></thead><tbody>${r.items.map((x) => html`<tr><td><b>${x.name}</b><div class="muted adm-detail">${x.email}</div></td><td><span class="badge ${x.read ? 'pos' : ''}">${x.read ? 'Read' : 'Unread'}</span>${x.readAt ? html`<div class="muted adm-detail">${fmt(x.readAt)}</div>` : ''}</td></tr>`)}</tbody></table></div><div class="actions"><button class="btn btn-ghost" data-close>Close</button></div>`);
    } catch (e) { toast(e.message, 'error'); }
  };
  on(el, 'click', '[data-batch]', (_, r) => openBatch(r.dataset.batch));
  on(el, 'keydown', '[data-batch]', (ev, r) => { if (ev.key === 'Enter') openBatch(r.dataset.batch); });
  hist();
}

// ---------------------------------------------------------------- 5b. AI Settings (Google Gemini only)
// The key is typed here, tested against Gemini, and saved encrypted by the server. The server never sends it back (only a masked hint).
// The model list only ever contains FREE Gemini models that answered a real test request with this key.
function aiSettingsView({ el }) {
  const body = shell(el, '/admin/ai', 'AI Settings', 'Connect Google Gemini for the AI assistant. Only free models that really work with your key are offered.');
  let cfg = null, tested = null;   // tested = { key: typed key ('' = the saved one), models, checked, failed, message }
  render(body, html`<div class="adm-two"><div class="adm-col">
    <section class="adm-card"><div class="adm-card-h"><h2>Gemini API key</h2></div><div id="ai-state">${skeleton(2)}</div>
      <form id="ai-form" novalidate autocomplete="off">
        <div class="field"><label for="ai-key">API key</label><input id="ai-key" name="key" type="password" autocomplete="off" spellcheck="false" placeholder="Paste a Gemini API key">
          <div class="hint">Get a free key at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer">aistudio.google.com/apikey</a>. It is stored encrypted and is never shown again. Leave the box empty to test the key that is already saved.</div></div>
        <div class="adm-formactions"><button class="btn" type="submit" id="ai-test">Test API key</button><button class="btn btn-danger" type="button" id="ai-remove" hidden>Remove saved key</button></div>
      </form></section></div>
    <div class="adm-col"><section class="adm-card"><div class="adm-card-h"><h2>Model</h2><span class="badge pos">Free models only</span></div><div id="ai-models">${skeleton(2)}</div></section></div></div>`);

  const drawState = () => {
    const k = cfg.key;
    render(qs('#ai-state', el), k.unreadable
      ? html`<div class="alert warn" role="alert">A saved key exists but can no longer be read, because the server’s <code>SECRET_KEY</code> changed. Enter the key again and save it.</div>`
      : k.configured
        ? html`<div class="alert info"><b>API key configured</b> · <code>${k.hint}</code> · ${k.source === 'database' ? 'saved here (encrypted)' : 'from the server’s GEMINI_API_KEY setting'}
            <div class="muted adm-detail">Active model: ${cfg.modelLabel} (<code>${cfg.model}</code>)${cfg.modelIsFree ? '' : ' — this is not a free-tier model, please choose one of the free models.'}</div></div>`
        : html`<div class="alert warn"><b>No API key yet.</b> AI features stay switched off until you add one. The rest of TradeLens works normally.</div>`);
    qs('#ai-remove', el).hidden = !(k.source === 'database' || k.unreadable);
  };
  const failedList = (t) => (t.failed?.length ? html`<details class="mt"><summary class="muted">${t.failed.length} free model${t.failed.length === 1 ? '' : 's'} did not work with this key</summary>
    <ul class="adm-models">${t.failed.map((f) => html`<li><code>${f.id}</code><span class="muted adm-detail">${f.reason}</span></li>`)}</ul></details>` : '');
  const drawModels = () => {
    const box = qs('#ai-models', el);
    if (!cfg) return;
    if (!tested) {
      render(box, html`<p class="muted">Press <b>Test API key</b> to load the free Gemini models that work with your key.${cfg.key.configured ? html` Currently using <b>${cfg.modelLabel}</b>.` : ''}</p>`);
      return;
    }
    if (!tested.models.length) {
      render(box, html`<div class="alert warn" role="alert">${tested.message || 'No working free model was found.'}</div>${failedList(tested)}`);
      return;
    }
    const sel = tested.models.some((m) => m.id === cfg.model) ? cfg.model : tested.models[0].id;
    render(box, html`<div class="alert info"><b>${tested.models.length} of ${tested.checked}</b> free models answered a test request.</div>
      <div class="field"><label for="ai-model">Model</label><select id="ai-model">${tested.models.map((m) => html`<option value="${m.id}" ${m.id === sel ? raw('selected') : ''}>${m.label} (${m.id})</option>`)}</select>
        <div class="hint">Only free models that worked with this key are listed. Models that need billing are never offered.</div></div>
      <button class="btn" type="button" id="ai-save">Save AI settings</button>${failedList(tested)}`);
  };

  api.get('/admin/ai-config').then((c) => { cfg = c; drawState(); drawModels(); })
    .catch((e) => { render(qs('#ai-state', el), errorBox(e.message)); render(qs('#ai-models', el), ''); });

  qs('#ai-key', el).addEventListener('input', () => { if (tested && qs('#ai-key', el).value.trim() !== tested.key) { tested = null; drawModels(); } });
  qs('#ai-form', el).addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!cfg) return;
    const typed = qs('#ai-key', el).value.trim(), b = qs('#ai-test', el);
    setBusy(b, true, 'Testing…');
    render(qs('#ai-models', el), html`<p class="muted" aria-busy="true">Checking which free models answer with this key — this can take a few seconds…</p>`);
    try { tested = { key: typed, ...(await api.post('/admin/ai-config/test', typed ? { api_key: typed } : {})) }; drawModels(); }
    catch (ex) { tested = null; drawModels(); toast(ex.message, 'error', 8000); }
    setBusy(b, false);
  });
  on(el, 'click', '#ai-save', async (_, b) => {
    if (!tested?.models.length) return;
    setBusy(b, true, 'Saving…');
    try {
      cfg = await api.put('/admin/ai-config', { ...(tested.key ? { api_key: tested.key } : {}), model: qs('#ai-model', el).value });
      qs('#ai-key', el).value = ''; tested = null; toast('AI settings saved', 'success'); drawState(); drawModels();
    } catch (ex) { toast(ex.message, 'error', 9000); setBusy(b, false); }
  });
  on(el, 'click', '#ai-remove', async () => {
    if (!(await confirmDialog('Remove the saved API key?', 'AI features stop working until a new key is added.', { confirmText: 'Remove key', danger: true }))) return;
    try { cfg = await api.del('/admin/ai-config/key'); tested = null; toast('API key removed', 'success'); drawState(); drawModels(); } catch (ex) { toast(ex.message, 'error'); }
  });
}

// ---------------------------------------------------------------- 5c. Google Login
// The admin pastes the credentials from Google Cloud Console, presses "Test connection" (the server asks Google whether it accepts them)
// and saves. The client secret is stored encrypted by the server and is never sent back (only a masked hint).
export const CHECK_MARK = { pass: '✓', fail: '✕', warn: '!', info: 'i', skip: '–' };
export const CHECK_WORD = { pass: 'Passed', fail: 'Failed', warn: 'Warning', info: 'Note', skip: 'Skipped' };
// Badge shown next to the title: is what is SAVED known to work?
export function googleBadge(cfg) {
  if (!cfg?.clientId) return ['Not set up', ''];
  const c = cfg.lastCheck;
  if (!c) return ['Not tested', 'warn'];
  if (!c.matchesSaved) return ['Changed since last test', 'warn'];
  return c.ok ? ['Working', 'pos'] : ['Check failed', 'neg'];
}
const checksList = (r) => html`<ul class="adm-checks">${r.checks.map((c) => html`<li class="${c.status}"><span class="adm-chk" role="img" aria-label="${CHECK_WORD[c.status]}">${CHECK_MARK[c.status]}</span><div><b>${c.label}</b><div class="muted adm-detail">${c.message}</div></div></li>`)}</ul>`;

function googleView({ el }) {
  const body = shell(el, '/admin/google', 'Google Login', 'Let people sign in with Google. Add the credentials from Google Cloud Console, then test that Google accepts them.');
  const origin = location.origin;
  let cfg = null, shown = null, shownKey = '';   // shown = the check result on screen; shownKey = the form values it was run on
  render(body, html`<div class="adm-two"><div class="adm-col">
    <section class="adm-card"><div class="adm-card-h"><h2>Google credentials</h2><span id="g-badge"></span></div><div id="g-state">${skeleton(2)}</div>
      <form id="g-form" novalidate autocomplete="off">
        <label class="adm-check"><input type="checkbox" id="g-enabled"> Show “Continue with Google” on the sign-in and sign-up pages</label>
        <div class="field"><label for="g-id">Client ID</label><input id="g-id" type="text" spellcheck="false" autocomplete="off" placeholder="1234567890-abcdef….apps.googleusercontent.com">
          <div class="hint">Public value — it ends in <code>.apps.googleusercontent.com</code>.</div></div>
        <div class="field"><label for="g-secret">Client secret</label><input id="g-secret" type="password" autocomplete="new-password" spellcheck="false" placeholder="GOCSPX-…">
          <div class="hint" id="g-secret-hint">Stored encrypted and never shown again.</div></div>
        <div class="field"><label for="g-redirect">Authorised redirect URI <span class="muted">(optional)</span></label><input id="g-redirect" type="text" spellcheck="false" autocomplete="off" placeholder="https://yourdomain.com/auth/google/callback">
          <div class="hint">Only needed for redirect-based sign-in. The popup button TradeLens uses today does not need one.</div></div>
        <div id="g-err" class="alert warn" role="alert" hidden></div>
        <div class="adm-formactions"><button class="btn btn-ghost" type="button" id="g-test">Test connection</button><button class="btn" type="submit" id="g-save">Save settings</button><button class="btn btn-danger" type="button" id="g-remove" hidden>Remove saved settings</button></div>
      </form></section></div>
    <div class="adm-col"><section class="adm-card"><div class="adm-card-h"><h2>Connection check</h2></div><div id="g-result"></div></section>
      <section class="adm-card"><div class="adm-card-h"><h2>Setup in Google Cloud</h2></div><ol class="adm-steps">
        <li>Open <a href="https://console.cloud.google.com/apis/credentials" target="_blank" rel="noopener noreferrer">Google Cloud Console → APIs &amp; Services → Credentials</a>.</li>
        <li>Choose <b>Create credentials → OAuth client ID</b> and the type <b>Web application</b>.</li>
        <li>Under <b>Authorised JavaScript origins</b> add this site’s address: <code id="g-origin">${origin}</code> <button type="button" class="btn btn-ghost btn-sm" id="g-copy">Copy</button></li>
        <li>Copy the <b>Client ID</b> and <b>Client secret</b> into the form, press <b>Test connection</b>, then <b>Save settings</b>.</li></ol></section></div></div>`);

  const $ = (id) => qs(id, el);
  const values = () => ({ client_id: $('#g-id').value.trim(), client_secret: $('#g-secret').value.trim(), redirect_uri: $('#g-redirect').value.trim() });
  const keyOf = (v) => JSON.stringify([v.client_id || cfg?.clientId, v.client_secret ? 'typed' : 'saved', v.redirect_uri]);
  const showErr = (m) => { const e = $('#g-err'); e.textContent = m || ''; e.hidden = !m; };

  const drawBadge = () => { const [t, tone] = googleBadge(cfg); render($('#g-badge'), html`<span class="badge ${tone}">${t}</span>`); };
  const drawState = () => {
    const s = cfg.secret;
    render($('#g-state'), !cfg.clientId
      ? html`<div class="alert warn"><b>Google login is not set up.</b> Visitors who press the Google button are told it is not available yet.</div>`
      : cfg.source === 'environment'
        ? html`<div class="alert info"><b>Using the server’s <code>GOOGLE_CLIENT_ID</code> setting.</b> Press Save to manage it here instead.</div>`
        : html`<div class="alert ${cfg.enabled ? 'info' : 'warn'}"><b>${cfg.enabled ? 'Google login is ON.' : 'Saved, but switched off.'}</b> Client secret: ${s.configured ? html`<code>${s.hint}</code> (encrypted)` : 'not set'}.</div>
          ${s.unreadable ? html`<div class="alert warn" role="alert">The saved client secret can no longer be read, because the server’s <code>SECRET_KEY</code> changed. Enter it again and save.</div>` : ''}`);
    $('#g-remove').hidden = cfg.source !== 'database';
    $('#g-secret-hint').textContent = s.configured ? `A secret is saved (${s.hint}). Leave this empty to keep it, or paste a new one to replace it.` : 'Stored encrypted and never shown again.';
    drawBadge();
  };
  const fillForm = () => { $('#g-id').value = cfg.clientId || ''; $('#g-redirect').value = cfg.redirectUri || ''; $('#g-secret').value = ''; $('#g-enabled').checked = !!cfg.enabled; };
  const drawResult = () => {
    const box = $('#g-result');
    if (!shown) { render(box, html`<p class="muted">Nothing tested yet. Press <b>Test connection</b> — TradeLens will ask Google whether it recognises the Client ID and Client secret. No one is signed in and nothing changes in your Google account.</p>`); return; }
    const stale = shown.fromSaved && !shown.matchesSaved;
    render(box, html`<div class="alert ${shown.ok ? 'info' : 'warn'}" role="status"><b>${shown.ok ? 'Working.' : 'Not working yet.'}</b>
        <div class="adm-detail">${shown.message}</div><div class="muted adm-detail">Checked ${fmt(shown.checkedAt)}${stale ? ' · on different credentials than the ones saved now' : ''}</div></div>${checksList(shown)}`);
  };
  const reload = async () => { cfg = await api.get('/admin/google-config'); drawState(); };
  const runTest = async (v) => {
    const r = await api.post('/admin/google-config/test', v);
    shown = { ...r, matchesSaved: true }; shownKey = keyOf(v); drawResult();
    try { await reload(); } catch { /* the check result is already on screen */ }
    return r;
  };

  api.get('/admin/google-config').then((c) => { cfg = c; shown = c.lastCheck ? { ...c.lastCheck, fromSaved: true } : null; drawState(); fillForm(); drawResult(); })
    .catch((e) => { render($('#g-state'), errorBox(e.message)); });

  $('#g-copy').addEventListener('click', async () => { try { await navigator.clipboard.writeText(origin); toast('Address copied', 'success'); } catch { toast('Copy failed — select the address and copy it by hand.', 'warn'); } });

  $('#g-test').addEventListener('click', async (e) => {
    if (!cfg) return;
    const v = values(); showErr('');
    if (!v.client_id && !cfg.clientId) return showErr('Enter the Client ID first.');
    const b = e.currentTarget; setBusy(b, true, 'Testing…');
    render($('#g-result'), html`<p class="muted" aria-busy="true">Asking Google — this can take a few seconds…</p>`);
    try { await runTest(v); } catch (ex) { shown = null; drawResult(); showErr(ex.message); }
    setBusy(b, false);
  });

  $('#g-form').addEventListener('submit', async (e) => {
    e.preventDefault(); if (!cfg) return; showErr('');
    const v = values(), enabled = $('#g-enabled').checked, id = v.client_id;
    if (!id) return showErr('Enter the Client ID.');
    if (enabled && shown && !shown.ok && shownKey === keyOf(v)
      && !(await confirmDialog('The last test failed', 'Google did not accept these credentials, so “Continue with Google” will not work for your users. Save and switch it on anyway?', { confirmText: 'Save anyway' }))) return;
    const b = $('#g-save'); setBusy(b, true, 'Saving…');
    try {
      cfg = await api.put('/admin/google-config', { client_id: id, ...(v.client_secret ? { client_secret: v.client_secret } : {}), redirect_uri: v.redirect_uri, enabled });
      $('#g-secret').value = ''; drawState(); toast(enabled ? 'Saved — Google login is on' : 'Saved — Google login is off', 'success');
      render($('#g-result'), html`<p class="muted" aria-busy="true">Saved. Checking the saved credentials with Google…</p>`);
      try { await runTest({ client_id: '', client_secret: '', redirect_uri: cfg.redirectUri }); } catch (ex) { shown = null; drawResult(); showErr(`Saved, but the test could not run: ${ex.message}`); }
    } catch (ex) { showErr(ex.message); }
    setBusy(b, false);
  });

  $('#g-remove').addEventListener('click', async () => {
    if (!(await confirmDialog('Remove the saved Google settings?', 'The Client ID and secret saved here are deleted and the Google button is switched off (unless the server has a GOOGLE_CLIENT_ID setting, which then takes over).', { confirmText: 'Remove', danger: true }))) return;
    try { cfg = await api.del('/admin/google-config'); shown = null; drawState(); fillForm(); drawResult(); toast('Google settings removed', 'success'); } catch (ex) { toast(ex.message, 'error'); }
  });
}

// ---------------------------------------------------------------- 5. Activity logs
function logsView({ el }) {
  const body = shell(el, '/admin/logs', 'Activity Logs', 'A chronological record of administrative actions. Entries cannot be edited.', html`<button class="btn btn-ghost" id="lg-refresh">↻ Refresh</button>`);
  let group = '';
  render(body, html`<div class="adm-toolbar"><select id="lg-g" aria-label="Filter by type"><option value="">All activity</option><option value="auth">Sign-ins & password</option><option value="users">User accounts</option><option value="announcements">Announcements</option><option value="notifications">Notifications</option><option value="ai">AI settings</option><option value="google">Google login</option></select></div><div id="lg-table"></div>`);
  const load = () => section(qs('#lg-table', el), () => api.get('/admin/audit?limit=200' + (group ? '&group=' + group : '')), (r) => (r.items.length
    ? html`<div class="table-wrap"><table class="adm-table"><thead><tr><th>Time</th><th>Administrator</th><th>Action</th><th>Account affected</th><th>Details</th></tr></thead><tbody>${r.items.map((e) => html`<tr><td class="nowrap">${fmt(e.createdAt)}</td><td>${e.adminName || '—'}<div class="muted adm-detail">${e.adminEmail || ''}</div></td><td>${actionLabel(e.action)}</td><td>${e.targetName ? html`${e.targetName}<div class="muted adm-detail">${e.targetEmail}</div>` : '—'}</td><td class="adm-detail">${e.detail || '—'}</td></tr>`)}</tbody></table></div>`
    : empty('No activity found', group ? 'Nothing in this category yet.' : 'Administrative actions will be recorded here.')));
  qs('#lg-g', el).addEventListener('change', (e) => { group = e.target.value; load(); });
  qs('#lg-refresh', el).addEventListener('click', load);
  load();
}

// ---------------------------------------------------------------- 6. Admin Settings
function settingsView({ el }) {
  const u = state.user, body = shell(el, '/admin/settings', 'Admin Settings', 'Your administrator profile, password and sessions.');
  render(body, html`<div class="adm-two"><div class="adm-col">
    <section class="adm-card"><div class="adm-card-h"><h2>Profile</h2></div><div class="adm-profile"><span class="adm-avatar lg" aria-hidden="true">${initials(u.fullName)}</span><div><b>${u.fullName}</b><div class="muted">${u.email}</div><span class="badge">Administrator</span></div></div><dl class="adm-dl" id="pf-dl"><dt>Member since</dt><dd>${fmt(u.createdAt, false)}</dd></dl></section>
    <section class="adm-card"><div class="adm-card-h"><h2>Change password</h2></div><form id="pw-form" novalidate>
      <div class="field"><label for="pw-c">Current password</label><input id="pw-c" name="current" type="password" autocomplete="current-password"></div>
      <div class="field"><label for="pw-n">New password</label><input id="pw-n" name="next" type="password" autocomplete="new-password"><ul class="adm-rules" id="pw-rules" aria-live="polite"></ul></div>
      <div class="field"><label for="pw-k">Confirm new password</label><input id="pw-k" name="confirm" type="password" autocomplete="new-password"></div>
      <div id="pw-err" class="alert warn" role="alert" hidden></div><button class="btn" type="submit">Update password</button></form></section></div>
    <div class="adm-col"><section class="adm-card"><div class="adm-card-h"><h2>Account security</h2></div><div id="sec"></div></section>
      <section class="adm-card"><div class="adm-card-h"><h2>Session</h2></div><p class="muted">Log out of this device now. Use “Sign out other devices” above to end every other session.</p><button class="btn btn-danger" data-adm="logout">Logout</button></section></div></div>`);
  api.get('/admin/users/' + u.id).then((d) => { qs('#pf-dl', el).insertAdjacentHTML('beforeend', `<dt>Last login</dt><dd>${d.lastLoginAt ? fmt(d.lastLoginAt) : '—'}</dd>`); }).catch(() => {});
  const sess = () => section(qs('#sec', el), () => api.get('/auth/sessions'), (all) => { const rows = all.filter((s) => new Date(s.expiresAt) > new Date()); return html`<p class="muted">${rows.length} signed-in device${rows.length === 1 ? '' : 's'}. Sessions end automatically after ${14} days, and when the password changes.</p>
    <ul class="adm-sessions">${rows.map((s) => html`<li><div><b>${deviceName(s.userAgent)}</b>${s.current ? html` <span class="badge pos">This device</span>` : ''}<div class="muted adm-detail">Signed in ${fmt(s.createdAt)} · expires ${fmt(s.expiresAt, false)}</div></div></li>`)}</ul>
    <button class="btn btn-ghost" id="rev" ${rows.length < 2 ? raw('disabled') : ''}>Sign out other devices</button>`; });
  on(el, 'click', '#rev', async () => { if (!(await confirmDialog('Sign out other devices?', 'Every session except this one will end.', { confirmText: 'Sign out others' }))) return; try { const r = await api.del('/auth/sessions'); toast(`Signed out ${r.revoked} other session${r.revoked === 1 ? '' : 's'}`, 'success'); sess(); } catch (e) { toast(e.message, 'error'); } });
  const f = qs('#pw-form', el);
  qs('#pw-n', el).addEventListener('input', () => { const p = passwordProblems(f.next.value, u.email), all = ['At least 8 characters', 'Mix letters with numbers or symbols', 'Not a common or repetitive password']; render(qs('#pw-rules', el), html`${f.next.value ? all.map((r) => html`<li class="${p.includes(r) ? '' : 'ok'}">${p.includes(r) ? '○' : '✓'} ${r}</li>`) : ''}`); });
  f.addEventListener('submit', async (e) => {
    e.preventDefault(); const err = qs('#pw-err', el); err.hidden = true; const fail = (m) => { err.textContent = m; err.hidden = false; };
    if (!f.current.value) return fail('Enter your current password.');
    const pr = passwordProblems(f.next.value, u.email); if (pr.length) return fail(pr[0]);
    if (f.next.value !== f.confirm.value) return fail('The two new passwords do not match.');
    const b = qs('button[type=submit]', f); setBusy(b, true, 'Updating…');
    try { await api.post('/auth/change-password', { current_password: f.current.value, new_password: f.next.value }); toast('Password updated', 'success'); f.reset(); render(qs('#pw-rules', el), ''); sess(); }
    catch (ex) { fail(ex.message); }
    setBusy(b, false);
  });
  sess();
}

export function registerAdminConsoleRoutes(route) {
  const a = (path, title, view) => route(path, { title: `${title} · Admin`, admin: true, view });
  route('/admin', { title: 'Admin', admin: true, redirect: () => '/admin/dashboard' });
  a('/admin/dashboard', 'Dashboard', dashboardView); a('/admin/users', 'All Users', usersView); a('/admin/announcements', 'Announcements', announcementsView);
  a('/admin/notifications', 'Notifications', notificationsView); a('/admin/ai', 'AI Settings', aiSettingsView); a('/admin/google', 'Google Login', googleView); a('/admin/email', 'Email & Reset', emailView); a('/admin/logs', 'Activity Logs', logsView); a('/admin/settings', 'Admin Settings', settingsView);
}
