// Auth screens, onboarding, profile and settings.
import { api } from './api.js';
import { state, login, register, logout, applyTheme } from './auth.js';
import { go } from './router.js';
import { html, render, qs, qsa, on, formData, setBusy, toast, confirmDialog, when, section, errorBox, download } from './ui.js';
import { pageHead } from './components.js';
import { xmShell } from './auth-pages.js';
import { queueTour, startTour } from './tour.js';

const field = (label, input, hint = '') => html`<div class="field"><label>${label}</label>${input}${hint ? html`<div class="hint">${hint}</div>` : ''}</div>`;
const authShell = (title, body) => xmShell(title, '', body);
// Turns a raw User-Agent string into a readable device name, e.g. "Chrome on Windows" or "Chrome on Pixel 8 (Android 15)".
const deviceName = (ua) => {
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
};
const showErr = (form, msg) => { let e = qs('.form-error', form); if (!e) { e = document.createElement('div'); e.className = 'alert warn form-error'; e.setAttribute('role', 'alert'); form.prepend(e); } e.textContent = msg; };

export function registerAccountRoutes(route) {
  route('/change-password', { title: 'Change password', bare: true, view: ({ el }) => {
    const forced = state.user?.mustChangePassword;
    render(qs('#public'), authShell('Change password', html`${forced ? html`<div class="alert warn">You must choose a new password before using TradeLens.</div>` : ''}<form id="f">
      ${field('Current password', html`<input name="c" type="password" autocomplete="current-password" required>`)}
      ${field('New password', html`<input name="n" type="password" autocomplete="new-password" required minlength="8">`)}<button class="btn btn-block">Update password</button>${forced ? html`<button type="button" id="pw-logout" class="btn btn-ghost btn-block" style="margin-top:8px">Log out</button>` : ''}</form>`));
    qs('#public #pw-logout')?.addEventListener('click', async () => { await logout(); go('/login'); });
    qs('#shell').hidden = true; qs('#public').hidden = false;
    qs('#public #f').addEventListener('submit', async (e) => {
      e.preventDefault(); const f = e.target, d = formData(f);
      try { await api.post('/auth/change-password', { current_password: d.c || '', new_password: d.n || '' }); state.user.mustChangePassword = false; toast('Password changed.', 'success'); window.dispatchEvent(new Event('tl:login')); go('/dashboard'); }
      catch (err) { showErr(f, err.message); }
    });
  } });

  // ---------------------------------------------------------------- onboarding
  route('/onboarding', { title: 'Welcome', bare: true, view: () => {
    const host = qs('#public'); const data = { primary_market: null, experience_level: null, default_timeframe: '1D' }; let step = 0;
    const steps = ['welcome', 'market', 'experience'];   // 3 steps: the chart timeframe is asked together with the experience level
    const draw = () => {
      const dots = html`<div class="steps">${steps.map((_, i) => html`<span class="${i <= step ? 'on' : ''}"></span>`)}</div>`;
      const nav = (last) => html`<div class="row spread mt"><button class="btn btn-ghost" data-act="skip">Skip setup</button><div class="row">${step > 0 ? html`<button class="btn btn-ghost" data-act="back">Back</button>` : ''}<button class="btn" data-act="${last ? 'finish' : 'next'}">${last ? 'Finish' : 'Continue'}</button></div></div>`;
      let body;
      if (step === 0) body = html`<h1>Welcome to TradeLens, ${state.user.fullName.split(' ')[0]} 👋</h1><p class="muted">Practice trading with <strong>virtual money</strong>, keep a disciplined trading journal and review your performance. You start with ₹10,00,000 (Indian stocks), $10,000 (US stocks) and 10,000 USDT (crypto) in separate simulated wallets. Nothing here places real orders.</p>${nav(false)}`;
      else if (step === 1) body = html`<h2>Which market will you focus on?</h2><p class="muted">This only sets your default view — you can trade both.</p><div class="choice mt">
        <button data-pick="primary_market" data-v="STOCK" aria-pressed="${data.primary_market === 'STOCK'}"><b>Indian stocks</b><br><span class="muted">NSE / BSE · ₹ · data via Yahoo Finance</span></button>
        <button data-pick="primary_market" data-v="US" aria-pressed="${data.primary_market === 'US'}"><b>US stocks</b><br><span class="muted">NYSE / Nasdaq · $ · data via Yahoo Finance</span></button>
        <button data-pick="primary_market" data-v="CRYPTO" aria-pressed="${data.primary_market === 'CRYPTO'}"><b>Cryptocurrency</b><br><span class="muted">Binance spot · USDT · 24/7</span></button></div>${nav(false)}`;
      else body = html`<h2>Your trading experience</h2><div class="choice mt">${['BEGINNER', 'INTERMEDIATE', 'ADVANCED'].map((l) => html`<button data-pick="experience_level" data-v="${l}" aria-pressed="${data.experience_level === l}"><b>${l[0] + l.slice(1).toLowerCase()}</b></button>`)}</div>
        <div class="form-grid mt">${field('Default chart timeframe', html`<select id="tf">${['1m', '5m', '15m', '1h', '4h', '1D', '1W'].map((t) => html`<option ${t === data.default_timeframe ? 'selected' : ''}>${t}</option>`)}</select>`, 'The chart opens on this timeframe. You can change it any time.')}</div>${nav(true)}`;
      render(host, html`<div class="card auth-card" style="width:min(560px,100%)">${dots}${body}</div>`);
    };
    const save = async (skip) => {
      try {
        const u = skip ? await api.post('/users/me/onboarding/skip') : await api.post('/users/me/onboarding', Object.fromEntries(Object.entries(data).filter(([, v]) => v !== null && v !== '')));
        state.user = u; if (!skip && data.experience_level === 'BEGINNER') queueTour();   // beginners get a guided walkthrough before they start
        window.dispatchEvent(new Event('tl:login')); go('/dashboard');
      } catch (err) { toast(err.message, 'error'); }
    };
    host.onclick = (e) => {
      const pick = e.target.closest('[data-pick]'); if (pick) { data[pick.dataset.pick] = pick.dataset.v; draw(); return; }
      const act = e.target.closest('[data-act]')?.dataset.act; if (!act) return;
      if (step === 2) data.default_timeframe = qs('#tf')?.value || '1D';
      if (act === 'next') { step++; draw(); } else if (act === 'back') { step--; draw(); } else if (act === 'skip') save(true); else if (act === 'finish') save(false);
    };
    draw(); return () => { host.onclick = null; };
  } });

  // ---------------------------------------------------------------- profile
  route('/profile', { title: 'Profile', view: ({ el }) => {
    const u = state.user;
    const initials = (n) => String(n || '?').trim().split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() || '').join('') || '?';
    const roleLabel = u.role === 'admin' ? 'Administrator' : 'Paper trader';
    render(el, html`${pageHead('Profile', 'Your account, password and signed-in devices.')}
      <div class="grid g2"><div>
        <div class="card"><div class="card-head"><h2>Profile</h2></div>
          <div class="adm-profile"><span class="adm-avatar lg" id="pf-avatar" aria-hidden="true">${initials(u.fullName)}</span><div><b id="pf-name">${u.fullName}</b><div class="muted">${u.email}</div><span class="badge">${roleLabel}</span></div></div>
          <dl class="adm-dl"><dt>Member since</dt><dd>${when(u.createdAt)}</dd><dt>Last login</dt><dd>${when(u.lastLoginAt)}</dd></dl>
          <form id="pf">${field('Full name', html`<input name="full_name" value="${u.fullName}" required maxlength="120" autocomplete="name">`)}
            <button class="btn">Save profile</button></form></div>
        <div class="card mt"><div class="card-head"><h2>Change password</h2></div><form id="pw">
          ${field('Current password', html`<input name="c" type="password" autocomplete="current-password" required>`)}
          ${field('New password', html`<input name="n" type="password" autocomplete="new-password" required minlength="8">`)}
          ${field('Confirm new password', html`<input name="k" type="password" autocomplete="new-password" required minlength="8">`)}
          <button class="btn">Update password</button><p class="hint">Changing your password signs out your other devices.</p></form></div></div>
      <div class="card"><div class="card-head"><h2>Account security</h2></div><div id="sess"></div></div></div>`);
    qs('#pf', el).addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        state.user = await api.patch('/users/me', { full_name: formData(e.target).full_name });
        qs('#user-name').textContent = state.user.fullName; qs('#user-avatar').textContent = initials(state.user.fullName);
        qs('#pf-name', el).textContent = state.user.fullName; qs('#pf-avatar', el).textContent = initials(state.user.fullName);
        toast('Profile saved', 'success');
      } catch (err) { toast(err.message, 'error'); }
    });
    qs('#pw', el).addEventListener('submit', async (e) => {
      e.preventDefault(); const d = formData(e.target);
      if ((d.n || '') !== (d.k || '')) { toast('The two new passwords do not match.', 'error'); return; }
      try { await api.post('/auth/change-password', { current_password: d.c || '', new_password: d.n || '' }); e.target.reset(); toast('Password changed', 'success'); loadSessions(); } catch (err) { toast(err.message, 'error'); }
    });
    const loadSessions = () => section(qs('#sess', el), () => api.get('/auth/sessions'), (all) => {
      const rows = all.filter((s) => new Date(s.expiresAt) > new Date());
      return html`<p class="muted">${rows.length} signed-in device${rows.length === 1 ? '' : 's'}. Sessions end automatically after 14 days, and when the password changes.</p>
        <div class="table-wrap"><table><thead><tr><th>Device</th><th>Signed in</th><th>Expires</th></tr></thead><tbody>${rows.map((s) => html`<tr><td>${deviceName(s.userAgent)} ${s.current ? html`<span class="badge pos">This device</span>` : ''}</td><td>${when(s.createdAt)}</td><td>${when(s.expiresAt)}</td></tr>`)}</tbody></table></div>
        <button class="btn btn-ghost mt" id="revoke" ${rows.length < 2 ? 'disabled' : ''}>Sign out other devices</button>`;
    });
    on(el, 'click', '#revoke', async () => { if (await confirmDialog('Sign out other devices?', 'Every other browser or device will be signed out.')) { try { const r = await api.del('/auth/sessions'); toast(`${r.revoked} session(s) revoked`, 'success'); loadSessions(); } catch (err) { toast(err.message, 'error'); } } });
    loadSessions();
  } });

  // ---------------------------------------------------------------- settings
  route('/settings', { title: 'Settings', view: ({ el }) => {
    const p = state.user.profile;
    render(el, html`${pageHead('Settings', 'Preferences are saved to your account.')}
      <div class="grid g2"><div class="card"><div class="card-head"><h2>Appearance & defaults</h2></div><form id="sf">
        ${field('Theme', html`<select name="theme"><option value="dark" ${p.theme === 'dark' ? 'selected' : ''}>Dark</option><option value="light" ${p.theme === 'light' ? 'selected' : ''}>Light</option></select>`)}
        ${field('Default chart timeframe', html`<select name="default_timeframe">${['1m', '5m', '15m', '1h', '4h', '1D', '1W', '1M'].map((t) => html`<option ${t === p.defaultTimeframe ? 'selected' : ''}>${t}</option>`)}</select>`)}
        <button class="btn">Save settings</button></form>
        <p class="muted mt">Primary market: <b>${p.primaryMarket || 'not set'}</b> · Experience: <b>${p.experienceLevel || 'not set'}</b> · <a href="#/onboarding" id="redo">Re-run setup</a></p></div>
      <div class="card"><div class="card-head"><h2>Your data</h2></div><p class="muted">Download every simulated fill as CSV.</p>
        <button class="btn btn-ghost" id="csv">Export paper trades (CSV)</button>
        <hr style="border-color:var(--border);margin:16px 0"><h3>Reset a virtual wallet</h3><p class="muted">Deletes that wallet's orders, positions and history and restores the starting balance. Your journal is not affected.</p>
        <div class="row"><button class="btn btn-danger btn-sm" data-reset="STOCK">Reset INR (Indian stocks) wallet</button><button class="btn btn-danger btn-sm" data-reset="US">Reset USD (US stocks) wallet</button><button class="btn btn-danger btn-sm" data-reset="CRYPTO">Reset USDT (crypto) wallet</button></div></div></div>
      <div class="card mt"><h3>Guided tour</h3><p class="muted">A one-minute walkthrough of the main features.</p><button class="btn btn-ghost" id="tour-btn">Take the guided tour</button></div>
      <div class="card mt"><h3>Keyboard shortcuts</h3><p class="muted"><kbd>Ctrl</kbd>+<kbd>K</kbd> command palette · <kbd>Esc</kbd> close dialogs</p></div>`);
    qs('#sf', el).addEventListener('submit', async (e) => { e.preventDefault(); try { state.user = await api.patch('/users/me', formData(e.target)); applyTheme(state.user.profile.theme); window.dispatchEvent(new Event('tl:theme')); toast('Settings saved', 'success'); } catch (err) { toast(err.message, 'error'); } });
    qs('#csv', el).addEventListener('click', () => download('/api/orders/export.csv'));
    qs('#tour-btn', el).addEventListener('click', () => { go('/dashboard'); setTimeout(startTour, 300); });
    on(el, 'click', '[data-reset]', async (_, b) => {
      const m = b.dataset.reset;
      if (await confirmDialog(`Reset the ${m === 'STOCK' ? 'INR Indian stocks' : m === 'US' ? 'USD US stocks' : 'USDT crypto'} wallet?`, 'All orders, positions and fills in this wallet will be permanently deleted.', { confirmText: 'Reset wallet', danger: true })) {
        try { await api.post(`/trading/accounts/${m}/reset`, { confirm: true }); toast('Wallet reset', 'success'); } catch (err) { toast(err.message, 'error'); }
      }
    });
  } });
}
