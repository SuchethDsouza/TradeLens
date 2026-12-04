// Session state + theme. The server is the source of truth; the UI only mirrors it.
import { api } from './api.js';

export const state = { user: null };
export const isAdmin = () => state.user?.role === 'admin';

// The public homepage is its own dark design and never follows the in-app theme; the saved choice is untouched and returns inside the app.
const onHome = () => /^#\/welcome/.test(location.hash);
const saved = () => (localStorage.getItem('tl-theme') === 'light' ? 'light' : 'dark');
export function paintTheme() { document.documentElement.dataset.theme = onHome() ? 'dark' : saved(); }
export function applyTheme(theme) {
  const t = theme === 'light' ? 'light' : 'dark';
  localStorage.setItem('tl-theme', t); paintTheme();
}
window.addEventListener('hashchange', paintTheme);
applyTheme(localStorage.getItem('tl-theme') || 'dark');

export async function loadMe() {
  const r = await api.get('/auth/me', { silent: true });
  state.user = r.authenticated ? r.user : null;
  if (state.user?.profile?.theme) applyTheme(state.user.profile.theme);
  return state.user;
}
export async function login(email, password) { const r = await api.post('/auth/login', { email, password }); state.user = r.user; applyTheme(r.user.profile.theme); return r.user; }
export async function register(email, full_name, password) { const r = await api.post('/auth/register', { email, full_name, password }); state.user = r.user; return r.user; }
export async function logout() { try { await api.post('/auth/logout'); } finally { state.user = null; } }
export async function toggleTheme() {
  const next = saved() === 'dark' ? 'light' : 'dark';
  applyTheme(next);
  if (state.user) { try { const u = await api.patch('/users/me', { theme: next }); state.user = u; } catch { /* theme still applied locally */ } }
}
export async function loginWithGoogle(credential) { const r = await api.post('/auth/google', { credential }); state.user = r.user; applyTheme(r.user.profile.theme); return r.user; }
