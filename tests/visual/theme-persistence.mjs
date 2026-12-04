// Theme persistence check (demo fixtures, no backend):  node tests/visual/theme-persistence.mjs
import { createRequire } from 'node:module'; const { chromium } = createRequire(import.meta.url)('playwright');
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url'; import { respond } from './fixtures.mjs';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../static');
const MIME = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.woff2': 'font/woff2' };
let saved = 'dark';   // stands in for the server-side profile theme that PATCH /users/me stores
const browser = await chromium.launch(); const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 } }); const page = await ctx.newPage();
const route = (blockApp) => async (r) => {
  const u = new URL(r.request().url());
  if (blockApp && u.pathname === '/static/js/app.js') return r.abort();
  if (u.pathname === '/api/users/me' && r.request().method() === 'PATCH') { saved = JSON.parse(r.request().postData()).theme; return r.fulfill({ contentType: 'application/json', body: JSON.stringify({ ...respond('GET', '/auth/me', 'user').user, profile: { ...respond('GET', '/auth/me', 'user').user.profile, theme: saved } }) }); }
  if (u.pathname === '/api/auth/me') { const m = respond('GET', '/auth/me', 'user'); m.user.profile.theme = saved; return r.fulfill({ contentType: 'application/json', body: JSON.stringify(m) }); }
  if (u.pathname.startsWith('/api/')) return r.fulfill({ contentType: 'application/json', body: JSON.stringify(respond(r.request().method(), u.pathname.slice(4) + u.search, 'user')) });
  const f = u.pathname === '/' ? 'index.html' : u.pathname.replace(/^\/static\//, ''); const fp = path.join(root, f);
  return fs.existsSync(fp) ? r.fulfill({ contentType: MIME[path.extname(fp)] || 'application/octet-stream', body: fs.readFileSync(fp) }) : r.fulfill({ status: 404, body: '' });
};
await page.route('http://tl.test/**', route(false));
const theme = () => page.evaluate(() => document.documentElement.dataset.theme);
const results = [];
const check = (name, got, want) => { results.push([name, got === want, `${got} (want ${want})`]); };
await page.goto('http://tl.test/#/dashboard'); await page.waitForTimeout(1500); check('initial theme is dark', await theme(), 'dark');
await page.click('#theme-btn'); await page.waitForTimeout(500); check('toggle → light', await theme(), 'light');
for (const h of ['/india/portfolio', '/india/orders', '/admin/dashboard']) { await page.evaluate((x) => { location.hash = x; }, h); await page.waitForTimeout(900); check('stays light on ' + h, await theme(), 'light'); }
await page.goto('http://tl.test/#/india/history'); await page.reload(); await page.waitForTimeout(1500); check('light after reload', await theme(), 'light');
check('localStorage tl-theme', await page.evaluate(() => localStorage.getItem('tl-theme')), 'light');
check('profile theme saved via API', saved, 'light');
// pre-paint: block the app bundle entirely; the boot script alone must restore the saved theme
await page.unroute('http://tl.test/**'); await page.route('http://tl.test/**', route(true));
await page.goto('http://tl.test/#/dashboard'); await page.waitForTimeout(600); check('boot script restores light without app.js', await theme(), 'light');
await page.unroute('http://tl.test/**'); await page.route('http://tl.test/**', route(false));
await page.goto('http://tl.test/#/dashboard'); await page.waitForTimeout(1200); await page.click('#theme-btn'); await page.waitForTimeout(500); await page.reload(); await page.waitForTimeout(1200); check('toggle back → dark persists after reload', await theme(), 'dark');
for (const [n, ok, d] of results) console.log((ok ? 'PASS ' : 'FAIL ') + n + ' — ' + d);
await browser.close(); process.exit(results.every((r) => r[1]) ? 0 : 1);
