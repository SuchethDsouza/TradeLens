// Login, sign-up, forgot / reset password — one split-card layout, with optional "Login with Google".
import { api } from './api.js';
import { state, login, register, loginWithGoogle, toggleTheme } from './auth.js';
import { go } from './router.js';
import { html, raw, render, qs, qsa, setBusy, toast, formData } from './ui.js';

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const COMMON = new Set(['password', 'password1', 'password123', 'passw0rd', 'qwerty123', 'qwertyuiop', 'letmein123', 'welcome123', 'admin123', 'abc12345', 'iloveyou1', '12345678a', 'tradelens1', 'tradelens123', 'changeme123', '123456789a', '1q2w3e4r', 'monkey123', 'dragon123']);

/** Same rules the server enforces (so the user sees problems before submitting). Returns a list of unmet rules. */
export function passwordProblems(pw, email = '') {
  const out = [];
  if (pw.length < 8) out.push('At least 8 characters');
  if (!/[A-Za-z]/.test(pw) || !/[^A-Za-z]/.test(pw)) out.push('Mix letters with numbers or symbols');
  if (COMMON.has(pw.toLowerCase()) || new Set(pw).size < 4) out.push('Not a common or repetitive password');
  const local = (email.split('@')[0] || '').toLowerCase();
  if (local.length >= 4 && pw.toLowerCase().includes(local)) out.push('Does not contain your email name');
  return out;
}

const LOGO = html`<svg viewBox="0 0 32 32" width="30" height="30" aria-hidden="true"><rect width="32" height="32" rx="8" fill="var(--accent)"/><path d="M6 21l6-6 5 4 9-10" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const EYE = html`<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>`;
const GOOGLE_G = html`<svg viewBox="0 0 48 48" width="20" height="20" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.6 5.9c4.4-4.1 7-10.1 7-17.6z"/><path fill="#FBBC05" d="M10.5 28.7a14.5 14.5 0 010-9.4l-7.9-6.1a24 24 0 000 21.6l7.9-6.1z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.6-5.9c-2.1 1.4-4.9 2.3-8.3 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z"/></svg>`;

export const xmShell = (title, subtitle, body) => html`<div class="xm-wrap"><div class="xm-card">
  <div class="xm-top"><span class="xm-brand">${LOGO}<b>TradeLens</b></span><button type="button" class="xm-icon" id="xm-theme" aria-label="Switch light/dark theme" title="Switch theme">◐</button></div>
  <h1>${title}</h1>${subtitle ? html`<p class="xm-sub">${subtitle}</p>` : ''}${body}
  <p class="xm-foot">TradeLens is an educational paper-trading simulator — virtual money only, no real orders. Market data may be delayed. Not financial advice.</p></div></div>`;

const fieldErr = (input, msg) => {
  const box = input.closest('.xm-field'); let e = qs('.xm-err', box);
  if (!msg) { e?.remove(); input.removeAttribute('aria-invalid'); return; }
  if (!e) { e = document.createElement('div'); e.className = 'xm-err'; e.id = input.name + '-err'; box.append(e); }
  e.textContent = msg; input.setAttribute('aria-invalid', 'true'); input.setAttribute('aria-describedby', e.id);
};
const formErr = (form, msg) => { let e = qs('.xm-alert', form); if (!msg) { e?.remove(); return; } if (!e) { e = document.createElement('div'); e.className = 'xm-alert'; e.setAttribute('role', 'alert'); form.prepend(e); } e.textContent = msg; };
const input = (name, ph, type = 'text', extra = '') => html`<div class="xm-field"><input name="${name}" type="${type}" placeholder="${ph}" aria-label="${ph}" ${extra ? html`${extra}` : ''}></div>`;
const pwInput = (name, ph, auto) => html`<div class="xm-field xm-pw"><input name="${name}" type="password" placeholder="${ph}" aria-label="${ph}" autocomplete="${auto}"><button type="button" class="xm-eye" aria-label="Show password" aria-pressed="false">${EYE}</button></div>`;

function wireCommon(el) {
  qs('#xm-theme', el)?.addEventListener('click', toggleTheme);
  el.addEventListener('click', (e) => {
    const b = e.target.closest('.xm-eye'); if (!b) return;
    const i = qs('input', b.parentElement), show = i.type === 'password'; i.type = show ? 'text' : 'password';
    b.setAttribute('aria-pressed', String(show)); b.setAttribute('aria-label', show ? 'Hide password' : 'Show password'); b.classList.toggle('on', show);
  });
}

// ---- Google sign-in: official Google button when GOOGLE_CLIENT_ID is configured; otherwise a button that explains how to enable it
let gsiLoading = null;
const loadGsi = () => (gsiLoading ||= new Promise((ok, bad) => { const s = document.createElement('script'); s.src = 'https://accounts.google.com/gsi/client'; s.async = true; s.onload = ok; s.onerror = () => bad(new Error('Google script blocked or offline')); document.head.append(s); }));

async function mountGoogle(host, afterLogin) {
  let clientId = null;
  try { clientId = (await api.get('/auth/providers', { silent: true })).google; } catch { /* treated as not configured */ }
  if (!clientId) {
    render(host, html`<button type="button" class="xm-google" id="g-off">${GOOGLE_G}<span>Google</span></button>`);
    qs('#g-off', host).addEventListener('click', () => toast('Google login is not set up yet. An administrator can enable it under Admin → Google Login.', 'info', 9000));
    return;
  }
  try {
    await loadGsi();
    window.google.accounts.id.initialize({ client_id: clientId, ux_mode: 'popup', callback: async (resp) => {
      try { const u = await loginWithGoogle(resp.credential); window.dispatchEvent(new Event('tl:login')); afterLogin(u); } catch (err) { toast(err.message, 'error', 8000); }
    } });
    render(host, html`<div id="g-btn" class="xm-gbtn"></div>`);
    window.google.accounts.id.renderButton(qs('#g-btn', host), { type: 'standard', theme: 'filled_black', size: 'large', text: 'continue_with', shape: 'rectangular', logo_alignment: 'center', width: Math.min(400, Math.max(240, host.clientWidth || 340)) });
  } catch {
    render(host, html`<button type="button" class="xm-google" id="g-err">${GOOGLE_G}<span>Google</span></button>`);
    qs('#g-err', host).addEventListener('click', () => toast('Could not load Google sign-in (blocked or offline). Use email and password instead.', 'warn', 8000));
  }
}
const divider = html`<div class="xm-or"><span>or login with</span></div><div id="g-host" class="xm-ghost"></div>`;
const afterAuth = (u) => go(u.mustChangePassword ? '/change-password' : u.role === 'admin' ? '/admin/dashboard' : '/dashboard');

export function registerAuthRoutes(route) {
  route('/login', { title: 'Log in', public: true, view: ({ el }) => {
    render(el, xmShell('Login', html`New to TradeLens? <a href="#/register">Open an account</a>`, html`<form id="f" novalidate>
      ${input('email', 'Email', 'email', raw('autocomplete="username" autofocus'))}${pwInput('password', 'Password', 'current-password')}
      <a class="xm-link" href="#/forgot-password">Forgot your password?</a><button class="xm-btn" type="submit">Login</button></form>${divider}`));
    wireCommon(el); mountGoogle(qs('#g-host', el), afterAuth);
    const f = qs('#f', el);
    f.email.addEventListener('blur', () => fieldErr(f.email, f.email.value && !EMAIL_RE.test(f.email.value.trim()) ? 'Enter a valid email address.' : ''));
    f.addEventListener('submit', async (e) => {
      e.preventDefault(); formErr(f, ''); const d = formData(f), b = qs('.xm-btn', f); let bad = false;
      if (!EMAIL_RE.test((d.email || '').trim())) { fieldErr(f.email, 'Enter a valid email address.'); bad = true; } else fieldErr(f.email, '');
      if (!d.password) { fieldErr(f.password, 'Enter your password.'); bad = true; } else fieldErr(f.password, '');
      if (bad) return;
      setBusy(b, true, 'Logging in…');
      try { const u = await login(d.email.trim(), d.password); window.dispatchEvent(new Event('tl:login')); afterAuth(u); }
      catch (err) { formErr(f, err.message); setBusy(b, false); }
    });
  } });

  route('/register', { title: 'Create account', public: true, view: ({ el }) => {
    render(el, xmShell('Open an account', html`Already registered? <a href="#/login">Log in</a>`, html`<form id="f" novalidate>
      ${input('full_name', 'Full name', 'text', raw('autocomplete="name" maxlength="120" autofocus'))}${input('email', 'Email', 'email', raw('autocomplete="username"'))}
      ${pwInput('password', 'Password', 'new-password')}${pwInput('confirm', 'Confirm password', 'new-password')}
      <ul class="xm-rules" id="rules" aria-live="polite"></ul><button class="xm-btn" type="submit">Create account</button></form>${divider}`));
    wireCommon(el); mountGoogle(qs('#g-host', el), (u) => go('/dashboard'));
    const f = qs('#f', el);
    const rules = () => { const p = passwordProblems(f.password.value, f.email.value.trim()); const all = ['At least 8 characters', 'Mix letters with numbers or symbols', 'Not a common or repetitive password'];
      render(qs('#rules', el), html`${f.password.value ? all.map((r) => html`<li class="${p.includes(r) ? '' : 'ok'}">${p.includes(r) ? '○' : '✓'} ${r}</li>`) : ''}`); };
    f.password.addEventListener('input', rules); f.email.addEventListener('input', rules);
    f.addEventListener('submit', async (e) => {
      e.preventDefault(); formErr(f, ''); const d = formData(f), b = qs('.xm-btn', f); let bad = false;
      const name = (d.full_name || '').trim().replace(/\s+/g, ' ');
      if (!name) { fieldErr(f.full_name, 'Please enter your name.'); bad = true; } else if (/[<>]/.test(name)) { fieldErr(f.full_name, 'Name contains characters that are not allowed.'); bad = true; } else fieldErr(f.full_name, '');
      if (!EMAIL_RE.test((d.email || '').trim())) { fieldErr(f.email, 'Enter a valid email address.'); bad = true; } else fieldErr(f.email, '');
      const pr = passwordProblems(d.password || '', (d.email || '').trim());
      if (pr.length) { fieldErr(f.password, pr[0]); bad = true; } else fieldErr(f.password, '');
      if ((d.password || '') !== (d.confirm || '')) { fieldErr(f.confirm, 'The two passwords do not match.'); bad = true; } else fieldErr(f.confirm, '');
      if (bad) return;
      setBusy(b, true, 'Creating account…');
      try { await register(d.email.trim(), name, d.password); window.dispatchEvent(new Event('tl:login')); go('/onboarding'); }
      catch (err) { formErr(f, err.message); setBusy(b, false); }
    });
  } });

  route('/forgot-password', { title: 'Forgot password', public: true, view: ({ el }) => {
    const ask = () => {
      render(el, xmShell('Reset your password', html`Remembered it? <a href="#/login">Back to login</a>`, html`<form id="f" novalidate><p class="xm-note">Enter the email you registered with. If an account exists we’ll email you what you need to choose a new password.</p>
        ${input('email', 'Email', 'email', raw('autocomplete="username" autofocus'))}<button class="xm-btn" type="submit">Send reset email</button></form>`));
      wireCommon(el); const f = qs('#f', el);
      f.addEventListener('submit', async (e) => {
        e.preventDefault(); formErr(f, ''); const b = qs('.xm-btn', f), email = (f.email.value || '').trim();
        if (!EMAIL_RE.test(email)) return fieldErr(f.email, 'Enter a valid email address.'); fieldErr(f.email, '');
        setBusy(b, true, 'Sending…');
        try { const r = await api.post('/auth/forgot-password', { email }); if (r.method === 'link') sentLink(r); else enterCode(email, r); }
        catch (err) { formErr(f, err.message); setBusy(b, false); }
      });
    };
    const sentLink = (r) => {
      render(el, xmShell('Check your inbox', html`Wrong address? <a href="#/forgot-password">Try again</a>`, html`<div class="xm-ok" role="status"><b>Email on its way</b><p>${r.message}</p><p>Open the link in the email to choose a new password, then log in with it.</p>
        <p class="xm-note">Nothing after a few minutes? Check the spam folder and make sure the address is the one you registered with. If it still does not arrive, ask the administrator to check the email settings.</p></div><p><a class="xm-link" href="#/login">Back to login</a></p>`));
      wireCommon(el);
    };
    const enterCode = (email, r) => {
      render(el, xmShell('Enter your code', html`Wrong address? <a href="#/forgot-password">Try again</a>`, html`<form id="f" novalidate><div class="xm-ok" role="status"><b>Check your inbox</b><p>${r.message}</p></div>
        <div class="xm-field"><input name="code" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="6" placeholder="6-digit code" aria-label="6-digit code" autocomplete="one-time-code" autofocus></div>
        ${pwInput('p', 'New password', 'new-password')}${pwInput('c', 'Confirm new password', 'new-password')}<ul class="xm-rules" id="rules"></ul>
        <button class="xm-btn" type="submit">Reset password</button>
        <p class="xm-note">${r.method === 'both' ? 'You can also just open the link in the email instead. ' : ''}No email? Check the spam folder, or <a href="#/forgot-password" id="again">send a new code</a>. Codes stop working after 5 wrong tries.</p></form>`));
      wireCommon(el); const f = qs('#f', el);
      f.p.addEventListener('input', () => { const pr = passwordProblems(f.p.value, email); render(qs('#rules', el), html`${f.p.value ? ['At least 8 characters', 'Mix letters with numbers or symbols', 'Not a common or repetitive password'].map((x) => html`<li class="${pr.includes(x) ? '' : 'ok'}">${pr.includes(x) ? '○' : '✓'} ${x}</li>`) : ''}`); });
      f.addEventListener('submit', async (e) => {
        e.preventDefault(); formErr(f, ''); const b = qs('.xm-btn', f), code = (f.code.value || '').replace(/\D/g, ''), pr = passwordProblems(f.p.value, email);
        if (code.length !== 6) return fieldErr(f.code, 'Enter the 6-digit code from the email.'); fieldErr(f.code, '');
        if (pr.length) return fieldErr(f.p, pr[0]); fieldErr(f.p, '');
        if (f.p.value !== f.c.value) return fieldErr(f.c, 'The two passwords do not match.'); fieldErr(f.c, '');
        setBusy(b, true, 'Saving…');
        try { await api.post('/auth/reset-password-code', { email, code, new_password: f.p.value }); toast('Password updated. Log in with your new password.', 'success'); go('/login'); }
        catch (err) { formErr(f, err.message); setBusy(b, false); }
      });
    };
    ask();
  } });

  route('/reset-password', { title: 'Choose new password', public: true, view: ({ el, query }) => {
    if (!query.token) return render(el, xmShell('Reset link missing', '', html`<p class="xm-note">Open the link from your email, or <a href="#/forgot-password">request a new one</a>.</p>`));
    render(el, xmShell('Choose a new password', '', html`<form id="f" novalidate>${pwInput('p', 'New password', 'new-password')}${pwInput('c', 'Confirm new password', 'new-password')}<ul class="xm-rules" id="rules"></ul><button class="xm-btn" type="submit">Set password</button></form>`));
    wireCommon(el); const f = qs('#f', el);
    f.p.addEventListener('input', () => { const pr = passwordProblems(f.p.value); render(qs('#rules', el), html`${f.p.value ? ['At least 8 characters', 'Mix letters with numbers or symbols', 'Not a common or repetitive password'].map((r) => html`<li class="${pr.includes(r) ? '' : 'ok'}">${pr.includes(r) ? '○' : '✓'} ${r}</li>`) : ''}`); });
    f.addEventListener('submit', async (e) => {
      e.preventDefault(); formErr(f, ''); const b = qs('.xm-btn', f), pr = passwordProblems(f.p.value);
      if (pr.length) return fieldErr(f.p, pr[0]); fieldErr(f.p, '');
      if (f.p.value !== f.c.value) return fieldErr(f.c, 'The two passwords do not match.'); fieldErr(f.c, '');
      setBusy(b, true, 'Saving…');
      try { await api.post('/auth/reset-password', { token: query.token, new_password: f.p.value }); toast('Password updated. Please log in.', 'success'); go('/login'); }
      catch (err) { formErr(f, err.message); setBusy(b, false); }
    });
  } });
}
