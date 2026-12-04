// Visual validation harness: serves the REAL static files and answers /api/* with DEMO fixtures (see fixtures.mjs).
//   node tests/visual/shoot.mjs [outDir] [width] [height]
// Needs Playwright (+ Chromium). It does not start the FastAPI backend and says nothing about live data or server logic.
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)('playwright');   // resolves via NODE_PATH / local node_modules
import fs from 'node:fs'; import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { respond } from './fixtures.mjs';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../static');
const out = process.argv[2] || 'shots', W = +process.argv[3] || 1440, H = +process.argv[4] || 900;
const only = (process.argv[5] || '').split(',').filter(Boolean);
fs.mkdirSync(out, { recursive: true });
const MIME = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.webp': 'image/webp', '.jpg': 'image/jpeg' };
const PAGES = [
  ['dashboard', '/dashboard', 'user'], ['india-overview', '/india/overview', 'user'], ['india-analysis', '/india/analysis/INFY.NS', 'user'], ['india-trade', '/india/trade/RELIANCE.NS', 'user'],
  ['india-portfolio', '/india/portfolio', 'user'], ['india-orders', '/india/orders', 'user'], ['india-watchlist', '/india/watchlist', 'user'], ['india-alerts', '/india/alerts', 'user'],
  ['india-journal', '/india/journal', 'user'], ['india-history', '/india/history', 'user'], ['india-research', '/india/research', 'user'], ['india-ai', '/india/ai', 'user'],
  ['india-ai-chat', '/india/ai', 'user', async (pg) => { await pg.click('.cb-open'); await pg.waitForTimeout(900); }],
  ['settings', '/settings', 'user'], ['notifications', '/notifications', 'user'], ['login', '/login', 'anon'], ['welcome', '/welcome', 'anon'],
  ['palette-modal', '/dashboard', 'user', async (pg) => { await pg.keyboard.press('Control+k'); await pg.waitForTimeout(500); await pg.keyboard.type('inf'); await pg.waitForTimeout(700); }],
  ['indicators-menu', '/india/trade/RELIANCE.NS', 'user', async (pg) => { await pg.getByText('Indicators').first().click(); await pg.waitForTimeout(500); }],
  ['chart-tooltip', '/india/analysis/INFY.NS', 'user', async (pg) => { const b = await pg.locator('.chart-box, .tt-chart canvas').first().boundingBox(); if (b) { await pg.mouse.move(b.x + b.width * 0.5, b.y + b.height * 0.4); await pg.mouse.move(b.x + b.width * 0.52, b.y + b.height * 0.42); } await pg.waitForTimeout(500); }],
  ['us-overview', '/us/overview', 'user'], ['crypto-overview', '/crypto/overview', 'user'],
  ['admin-dashboard', '/admin/dashboard', 'admin'], ['admin-users', '/admin/users', 'admin'], ['admin-announcements', '/admin/announcements', 'admin'], ['admin-ai', '/admin/ai', 'admin'],
];
const browser = await chromium.launch();
for (const [name, hash, role, action] of PAGES) {
  if (only.length && !only.includes(name)) continue;
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 }); const page = await ctx.newPage();
  const errs = [];
  page.on('pageerror', (e) => errs.push('pageerror: ' + e.message + (process.env.STACK ? ' @ ' + (e.stack || '').split('\n').slice(1, 3).join(' ') : ''))); page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errs.push('console: ' + m.text()); });
  await page.route('https://t2.gstatic.com/**', (route) => (/url=https:\/\/(tcs|infosys|apple)\./.test(route.request().url()) ? route.fulfill({ status: 200, contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAABVElEQVR4Xu2agQ3DIAwESdWNOlRn6lCdiaqiitKqwNuY2Ea+Ad7/PBAlypZzTp65eDb/JgJoEw1oEw1oc51hYLs/a7L5cZOduEk9yBqmp4YRCMCwfmSwk6EAg9ZFYvBvIUH3KfHVOA3IWv+BuqPIDUx1z6iCFmC2+wJpCiEASXcQfBYaAFeUApyIBjALFABcDHGQuf1rFFHZAS9BQU2oAct0ApCWahJtD0s3YGH5u4+2pRtwwboN2DkA7WOwbgNeiAa0iQa0iQa0qTYAvpqcRs1PbCFtlm7AzjFoOFm6gZRMlNDeCO4b6H/Yon4ulqV7DqEGuiqTQOZCASyDBkAWQxZwIhrg5BsJdE/+XwjXHYE0hdBAgaTOgKoPXaN/Ef9wRLVeIDeww5tXg63Gb2BnsAq29YJAgI9Q/Rcb8VU/IhbgS9Tj/0Ja8A+xESKANtGANu4beAFB2n5TEERfLgAAAABJRU5ErkJggg==', 'base64') }) : route.fulfill({ status: 404, body: '' })));   // logo service stand-in: three known domains load, the rest fail → lettered tile
  await page.route('http://tl.test/**', async (route) => {
    const u = new URL(route.request().url());
    if (role === 'anon' && u.pathname === '/api/auth/me') return route.fulfill({ status: 401, contentType: 'application/json', body: JSON.stringify({ detail: 'Not signed in' }) });
    if (u.pathname.startsWith('/api/')) return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(respond(route.request().method(), u.pathname.slice(4) + u.search, role)) });
    let f = u.pathname === '/' || u.pathname === '/favicon.svg' ? (u.pathname === '/' ? 'index.html' : 'assets/favicon.svg') : u.pathname.replace(/^\/static\//, '');
    const fp = path.join(root, f); if (!fs.existsSync(fp)) return route.fulfill({ status: 404, body: '' });
    return route.fulfill({ status: 200, contentType: MIME[path.extname(fp)] || 'application/octet-stream', body: fs.readFileSync(fp) });
  });
  if (process.env.THEME === 'light') await page.addInitScript(() => { try { localStorage.setItem('tl-theme', 'light'); } catch {} });   // same key the app persists
    await page.goto('http://tl.test/#' + hash); await page.waitForTimeout(2200);
  if (action) { try { await action(page); } catch (e) { errs.push('action: ' + e.message.split('\n')[0]); } }
  await page.screenshot({ path: path.join(out, `${name}.png`) });
  if (process.env.SCAN) {
    const found = await page.evaluate(() => {
      const lum = (c) => { const m = c.match(/[\d.]+/g).map(Number); const [r, g, b] = m.slice(0, 3).map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return { l: .2126 * r + .7152 * g + .0722 * b, a: m[3] ?? 1 }; };
      const allowed = '.sidebar,.adm-side,.tlh,.btn:not(.btn-ghost),.op-place,.op-sides,.seg button[aria-pressed="true"],.badge,.tab,.nav-badge,.bell-badge,.side-avatar,.adm-avatar,.ph-icon,.stat-ic,.adm-stat,canvas,svg,.sw,.toast,.xm-btn,.cb-user,.cb-bubble,.msg.user,.palette li[aria-selected="true"],.cb-pill,.cb-ib,.search li,.legend,.chart-tip,kbd,.tl-plus,.tl-chip,.banner,.cb-send,.cb-av,.cb-badge,.cb-ph';
      const bg = (el) => { for (let e = el; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor; const v = lum(c); if (v.a > .6) return v.l; } return 1; };
      const out = { darkSurface: [], lowContrast: [] };
      document.querySelectorAll('body *').forEach((el) => {
        const r = el.getBoundingClientRect(); if (r.width < 24 || r.height < 14) return; const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none') return;
        const tag = (el.tagName + '.' + String(el.className?.baseVal ?? el.className).split(' ')[0]).slice(0, 48);
        const b = lum(cs.backgroundColor);
        if (b.a > .6 && b.l < .12 && !el.closest(allowed) && !el.matches(allowed)) out.darkSurface.push(tag);
        const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
        if (own && !el.closest('.sidebar,.adm-side,.tlh,.btn:not(.btn-ghost),.op-place,.op-sides,.nav-badge,.bell-badge,.badge,.seg button[aria-pressed="true"],.tab[aria-selected="true"],.side-avatar,.adm-avatar,.cb-user,.msg.user,.palette li[aria-selected="true"],.banner,.xm-btn,.toast,.legend')) {
          const f = lum(cs.color).l, k = bg(el), ratio = (Math.max(f, k) + .05) / (Math.min(f, k) + .05);
          if (ratio < 3) out.lowContrast.push(tag + ' ' + ratio.toFixed(1) + ' "' + el.textContent.trim().slice(0, 24) + '"');
        }
      });
      const u = (a) => [...new Set(a)].slice(0, 8);
      return { darkSurface: u(out.darkSurface), lowContrast: u(out.lowContrast) };
    });
    if (found.darkSurface.length || found.lowContrast.length) console.log('   SCAN', JSON.stringify(found));
  }
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  if (overflow > 1 && process.env.DEBUG_OVERFLOW) {
    const bad = await page.evaluate(() => { const W = document.documentElement.clientWidth, out = []; document.querySelectorAll('body *').forEach((e) => { const r = e.getBoundingClientRect(); if (r.width && r.right > W + 1 && !e.closest('.table-wrap,.tabs,.chart-box,.toolbar')) out.push((e.tagName + '.' + (e.className?.baseVal ?? e.className)).slice(0, 70) + ' right=' + Math.round(r.right)); }); return out.slice(0, 8); });
    console.log('   ↳', bad.join('\n     '));
  }
  console.log(name.padEnd(20), overflow > 1 ? `H-OVERFLOW ${overflow}px` : 'ok', errs.length ? errs.slice(0, 3).join(' | ') : '');
  await ctx.close();
}
await browser.close();
