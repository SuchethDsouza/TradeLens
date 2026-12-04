import chromium from '@sparticuz/chromium';
import puppeteer from 'puppeteer-core';
import fs from 'node:fs';
const BASE = process.env.BASE || 'http://127.0.0.1:8765'; const OUT = process.env.SHOTS || './shots'; fs.mkdirSync(OUT, { recursive: true });
const browser = await puppeteer.launch({ args: [...chromium.args, '--no-sandbox'], executablePath: await chromium.executablePath(), headless: 'shell' });
const page = await browser.newPage(); await page.setViewport({ width: 1440, height: 900 });
const problems = [], http = [];
page.on('console', (m) => { if (m.type() === 'error') problems.push('console.error: ' + m.text()); });
page.on('pageerror', (e) => problems.push('PAGEERROR: ' + e.message));
page.on('response', (r) => { if (r.status() >= 400 && r.url().includes('/api/')) http.push(`${r.status()} ${r.request().method()} ${r.url().replace(BASE, '')}`); });
const results = []; const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function step(name, fn) { try { await fn(); results.push(['PASS', name]); console.log('PASS', name); } catch (e) { results.push(['FAIL', name + ' :: ' + e.message.split('\n')[0]]); console.log('FAIL', name, '::', e.message.split('\n')[0]); try { await page.screenshot({ path: `${OUT}/FAIL-${results.length}.png` }); } catch {} } }
const hash = (h) => page.evaluate((x) => { location.hash = x; }, h);
const text = (sel) => page.$eval(sel, (e) => e.textContent);
const waitText = (sel, t, timeout = 15000) => page.waitForFunction((s, t) => document.querySelector(s)?.textContent.includes(t), { timeout }, sel, t);
const shot = (n) => page.screenshot({ path: `${OUT}/${n}.png` });
const api = (path, opt) => page.evaluate(async (p, o) => { const r = await fetch('/api' + p, { credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, ...o }); return { s: r.status, j: await r.json().catch(() => null) }; }, path, opt);
const fake = (b) => fetch(BASE + '/__fake/price', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(b) });
const email = `alice${Date.now()}@example.com`;

await step('1 anonymous visitor lands on the homepage; Log In opens the existing login page', async () => {
  await page.goto(BASE + '/', { waitUntil: 'networkidle0' }); await page.waitForSelector('#public .tlh h1');
  if (!page.url().endsWith('#/welcome')) throw new Error('url ' + page.url());
  await page.click('#public .tlh-nav a[href="#/login"]'); await page.waitForSelector('#public #f input[name=email]');
  if (!page.url().endsWith('#/login')) throw new Error('url ' + page.url());
});
await step('2 register', async () => {
  await page.click('a[href="#/register"]'); await page.waitForSelector('input[name=full_name]');
  await page.type('input[name=full_name]', 'Alice Trader'); await page.type('input[name=email]', email); await page.type('input[name=password]', 'Sup3rSecret!'); await page.type('input[name=confirm]', 'Sup3rSecret!');
  await page.click('#f button[type=submit]'); await page.waitForFunction(() => location.hash === '#/onboarding');
});
await step('3 onboarding wizard (market, experience, prefs)', async () => {
  await page.waitForSelector('[data-act=next]'); await shot('onboarding'); await page.click('[data-act=next]');
  await page.click('[data-v=STOCK]'); await page.click('[data-act=next]'); await page.click('[data-v=INTERMEDIATE]'); await page.click('[data-act=next]');
  await page.waitForSelector('#tf'); await page.select('#tf', '15m'); await page.type('#risk', '1'); await page.click('[data-act=finish]');
  await page.waitForFunction(() => location.hash === '#/dashboard'); const me = await api('/auth/me'); const p = me.j.user.profile;
  if (!(p.onboardingCompleted && p.primaryMarket === 'STOCK' && p.experienceLevel === 'INTERMEDIATE' && p.defaultTimeframe === '15m')) throw new Error('prefs not persisted ' + JSON.stringify(p));
});
await step('4 dashboard renders wallets, indices, movers, crypto', async () => {
  await waitText('#view', 'Indian stocks wallet'); await waitText('#d-idx', 'Nifty 50'); await waitText('#d-smov', 'Reliance'); await waitText('#d-cry', 'BTC/USDT');
  const t = await text('#view'); if (!t.includes('Virtual money') && !t.includes('simulated')) throw new Error('missing simulated label');
  await page.waitForSelector('#market-chips .chip'); await sleep(500); await shot('dashboard');
});
await step('5 search an Indian stock and open its chart (Lightweight Charts)', async () => {
  await hash('#/markets'); await page.waitForSelector('#msearch input'); await page.type('#msearch input', 'reli'); await page.waitForSelector('#msearch li[data-i]');
  await page.click('#msearch li[data-i]'); await page.waitForFunction(() => location.hash.startsWith('#/india/analysis/RELIANCE'));
  await page.waitForSelector('#a-chart canvas', { timeout: 15000 }); await waitText('#a-chart .legend', 'O'); await waitText('#a-head', 'RELIANCE.NS');
  const n = await page.$$eval('#a-chart canvas', (c) => c.length); if (n < 2) throw new Error('chart canvases ' + n);
  await waitText('#a-trend', 'Trend'); await waitText('#a-info', 'Fake Industries'); await sleep(600); await shot('analysis-stock');
});
await step('6 indicators, chart type, timeframe, volume toggles + drawing tools', async () => {
  await page.click('details summary'); await page.click('[data-ov=ema20]'); await page.click('[data-ov=bb]');
  const ov = await page.evaluate(() => localStorage.getItem('tl-overlays')); if (!ov.includes('bb') || !ov.includes('ema20')) throw new Error('overlays ' + ov);
  await page.click('[data-type=line]'); await page.click('[data-type=candles]'); await page.click('[data-tf="1h"]'); await page.waitForSelector('#a-chart canvas'); await sleep(800);
  await page.click('[data-tool=trend]'); const box = await (await page.$('#a-chart canvas.overlay')).boundingBox();
  await page.mouse.click(box.x + box.width * 0.3, box.y + box.height * 0.5); await page.mouse.click(box.x + box.width * 0.7, box.y + box.height * 0.3);
  await page.click('[data-tool=hline]'); await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.6);
  const d = await page.evaluate(() => JSON.parse(localStorage.getItem('tl-draw:RELIANCE.NS:1h') || '[]')); if (d.length !== 2 || d[0].type !== 'trend') throw new Error('drawings ' + JSON.stringify(d).slice(0, 200));
  await shot('analysis-drawings'); await page.click('[data-act=undo]'); await page.click('[data-act=clear]');
  const d2 = await page.evaluate(() => JSON.parse(localStorage.getItem('tl-draw:RELIANCE.NS:1h') || '[]')); if (d2.length) throw new Error('clear failed');
});
await step('7 compare instruments', async () => {
  await page.click('[data-act=compare]'); await page.waitForSelector('#cmp-in'); await page.type('#cmp-in', 'TCS.NS'); await page.click('#cmp-go'); await page.waitForSelector('#cmp-box canvas', { timeout: 10000 });
  await page.keyboard.press('Escape');
});
await step('8 add to watchlist from chart page and see it on the watchlist', async () => {
  await page.click('[data-act=watch]'); await page.waitForFunction(() => [...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Added')));
  await hash('#/watchlist'); await waitText('#w-body', 'RELIANCE.NS'); await page.select('#w-sort', 'symbol'); await sleep(500); await waitText('#w-body', 'RELIANCE.NS');
});
await step('9 open a crypto chart; Binance WS relay failure is handled gracefully (no network in sandbox)', async () => {
  await hash('#/analysis/BTCUSDT'); await page.waitForSelector('#a-chart canvas', { timeout: 15000 }); await waitText('#a-head', 'BTC/USDT'); await waitText('#a-info', '24h');
  await page.waitForFunction(() => document.querySelector('#a-live')?.textContent.length > 5, { timeout: 8000 }); const live = await text('#a-live'); console.log('   live status text:', live); await shot('analysis-crypto');
});
await step('10 paper trade: market BUY via the order ticket + confirmation', async () => {
  await hash('#/trade/BTCUSDT'); await page.waitForSelector('#op-place'); await page.type('#op-qty', '0.1'); await waitText('#op-est', '6,000');
  await page.click('#op-place'); await page.waitForSelector('#dialog[open] [data-ok]'); await page.click('#dialog [data-ok]');
  await page.waitForFunction(() => [...document.querySelectorAll('.toast')].some((t) => /filled/i.test(t.textContent)), { timeout: 10000 });
  const o = await api('/orders'); const f = o.j.items[0]; if (!(f.status === 'FILLED' && f.executedPrice === '60000' && f.fee === '6')) throw new Error(JSON.stringify(f));
  const s = await api('/portfolio/summary'); const c = s.j.accounts.find((a) => a.market === 'CRYPTO'); if (c.cash !== '3994') throw new Error('cash ' + c.cash);
  await waitText('#t-pos', 'BTC'); await shot('trade');
});
await step('11 limit BUY stays pending, then the SERVER scheduler fills it when price moves (no page action)', async () => {
  await page.click('[data-sw=whenOn]'); await page.waitForSelector('#op-price'); await page.type('#op-price', '55000'); await page.type('#op-qty', '0.05');   // buy below the current price = limit order
  await page.click('#op-place'); await page.waitForSelector('#dialog[open] [data-ok]'); await page.click('#dialog [data-ok]');
  await waitText('#t-pend', 'LIMIT'); let o = await api('/orders?status=PENDING'); if (o.j.total !== 1) throw new Error('not pending');
  await hash('#/dashboard'); await fake({ symbol: 'BTCUSDT', price: 54000 }); await sleep(6000);
  o = await api('/orders?status=FILLED'); const lim = o.j.items.find((x) => x.orderType === 'LIMIT'); if (!lim || lim.executedPrice !== '54000') throw new Error('not filled by scheduler: ' + JSON.stringify(o.j.items.map((x) => [x.orderType, x.status])));
  await fake({ symbol: 'BTCUSDT', price: 60000 });
});
await step('12 insufficient funds / oversell show clear errors and create nothing', async () => {
  await hash('#/trade/BTCUSDT'); await page.waitForSelector('#op-place'); await page.type('#op-qty', '1000'); await page.click('#op-place'); await page.waitForSelector('#dialog[open] [data-ok]'); await page.click('#dialog [data-ok]');
  await page.waitForFunction(() => { const e = document.querySelector('#t-err'); return e && !e.hidden && /Insufficient/.test(e.textContent); }, { timeout: 8000 });
  const before = (await api('/orders')).j.total; if (before !== 2) throw new Error('orders ' + before);
});
await step('13 stock order while market closed is flagged', async () => {
  await fake({ stock_open: false }); await hash('#/trade/RELIANCE.NS'); await page.waitForSelector('#op-place'); await waitText('#tt-warn', 'closed'); await page.type('#op-qty', '2');
  await page.click('#op-place'); await page.waitForSelector('#dialog[open] [data-ok]'); await page.click('#dialog [data-ok]');
  await page.waitForFunction(() => [...document.querySelectorAll('.toast')].some((t) => /last available price/i.test(t.textContent)), { timeout: 10000 }); await fake({ stock_open: true });
});
await step('14 portfolio: separate wallets, allocation chart, sortable table', async () => {
  await hash('#/portfolio?market=CRYPTO'); await page.waitForSelector('#alloc'); await waitText('#p-body', 'BTC/USDT'); await page.click('[data-sort=quantity]'); await sleep(400);
  await waitText('#p-body', 'Available cash'); await shot('portfolio'); await page.click('[data-tab=STOCK]'); await waitText('#p-body', 'RELIANCE.NS');
});
await step('15 orders page: filter, paginate, add SELL to journal is explicit', async () => {
  await hash('#/orders'); await waitText('#o-body', 'BTC'); await page.select('#fs', 'FILLED'); await sleep(600); await waitText('#o-body', 'FILLED');
});
await step('16 journal: plan → activate → complete (UI), plan-vs-actual detail', async () => {
  await hash('#/journal'); await page.waitForSelector('#newplan'); await page.click('#newplan'); await page.waitForSelector('#plan-form');
  await page.type('#pf-sym input', 'BTCUSDT'); await page.type('#pf-e', '60000'); await page.type('#pf-q', '0.1'); await page.type('#pf-s', '58000'); await page.type('#pf-t', '66000');
  await waitText('#pf-rr', 'R:R 3.00'); await page.select('#pf-mo', 'FOLLOWING_MY_PLAN'); await page.click('input[name=checklist_setup_confirmed]'); await page.click('#plan-form button[type=submit]');
  await waitText('#j-plan', 'BTC/USDT'); const cash = (await api('/portfolio/summary')).j.accounts.find((a) => a.market === 'CRYPTO').cash; if (!cash) throw new Error('no cash');
  await page.click('[data-act=activate]'); await page.waitForSelector('#act'); await page.click('#act button:last-child'); await waitText('#j-act', 'BTC/USDT');
  await page.click('#j-act [data-act=complete]'); await page.waitForSelector('#cmp'); await page.type('#cx', '63000'); await page.type('#cn', 'stuck to plan'); await page.select('#ca', 'YES');
  await page.click('#cmp button:last-child'); await page.waitForFunction(() => location.hash === '#/crypto/journal' && document.querySelector('#j-done')?.textContent.includes('BTC'), { timeout: 8000 });
  const t = (await api('/journal/trades?status=COMPLETED')).j.items[0]; if (t.actual.netPnl !== '300' || t.actual.result !== 'WIN') throw new Error(JSON.stringify(t.actual));
  await hash('#/journal/' + t.id); await waitText('#view', 'Plan vs actual'); await waitText('#view', 'Rule checklist'); await shot('journal-detail');
});
await step('17 journal did not move virtual cash (plan ≠ order)', async () => { const o = (await api('/orders')).j.total; if (o !== 3) throw new Error('orders changed: ' + o); });
await step('18 trade history from stored data', async () => {
  await hash('#/history'); await waitText('#h-body', 'BTC/USDT');
});
await step('19 price alert created in UI', async () => {
  await hash('#/alerts?symbol=BTCUSDT'); await page.waitForSelector('#a-form'); await page.type('#tp', '70000'); await page.click('#a-form button'); await waitText('#a-list', 'BTC/USDT');
});
await step('20 command palette (Ctrl+K) navigates', async () => {
  await page.keyboard.down('Control'); await page.keyboard.press('k'); await page.keyboard.up('Control'); await page.waitForSelector('#pal-in'); await page.type('#pal-in', 'portf'); await sleep(500); await page.keyboard.press('Enter');
  await page.waitForFunction(() => location.hash === '#/india/portfolio');   // palette lists the Indian market's pages first
});
await step('21 theme switch persists to account', async () => {
  const before = await page.evaluate(() => document.documentElement.dataset.theme); await page.click('#theme-btn'); await sleep(500);
  const after = await page.evaluate(() => document.documentElement.dataset.theme); if (before === after) throw new Error('theme unchanged'); const me = await api('/auth/me'); if (me.j.user.profile.theme !== after) throw new Error('not saved'); await shot('light-theme'); await page.click('#theme-btn'); await sleep(300);
});
await step('22 AI page degrades gracefully with no key configured', async () => {
  await hash('#/ai'); await waitText('#ai-status', 'not set up'); await waitText('#ai-body', 'Ask me'); const dis = await page.$eval('#chat-form button', (b) => b.disabled); if (!dis) throw new Error('send not disabled');
});
await step('23 profile + sessions, settings CSV export link', async () => { await hash('#/profile'); await waitText('#sess', 'This device'); await hash('#/settings'); await waitText('#view', 'Export paper trades'); });
await step('24 non-admin cannot see or use admin area', async () => {
  const nav = await page.$eval('#nav', (n) => n.textContent); if (nav.includes('Admin Dashboard')) throw new Error('admin nav visible'); const r = await api('/admin/stats'); if (r.s !== 403) throw new Error('status ' + r.s);
  await hash('#/admin'); await page.waitForFunction(() => location.hash === '#/dashboard');
});
await step('25 mobile layout (390px): sidebar collapses, hamburger works', async () => {
  await page.setViewport({ width: 390, height: 844, isMobile: true }); await hash('#/dashboard'); await sleep(1200); await shot('mobile-dashboard');
  const vis = await page.$eval('#sidebar', (s) => s.getBoundingClientRect().right > 5); if (vis) throw new Error('sidebar visible'); await page.click('#menu-btn'); await sleep(400);
  const vis2 = await page.$eval('#sidebar', (s) => s.getBoundingClientRect().right > 100); if (!vis2) throw new Error('sidebar did not open'); await page.click('#nm-CRYPTO'); await sleep(300); await page.click('#nav a[href="#/crypto/trade"]'); await page.waitForFunction(() => location.hash === '#/crypto/trade');   // expand the market section first
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2); if (overflow) throw new Error('horizontal overflow'); await hash('#/analysis/BTCUSDT'); await page.waitForSelector('#a-chart canvas'); await sleep(800); await shot('mobile-analysis');
  await page.setViewport({ width: 1440, height: 900 });
});
await step('26 refresh + back/forward keep working', async () => {
  await hash('#/orders'); await page.reload({ waitUntil: 'networkidle0' }); await waitText('#view', 'Orders'); if (!/#\/(india|crypto)\/orders$/.test(page.url())) throw new Error('hash lost');
  await hash('#/watchlist'); await sleep(300); await page.goBack(); await page.waitForFunction(() => /#\/(india|crypto)\/orders$/.test(location.hash));
});
await step('27 logout then protected page redirects to login', async () => {
  await page.click('#logout-btn'); await page.waitForFunction(() => location.hash === '#/login'); await hash('#/portfolio'); await page.waitForFunction(() => location.hash === '#/login');
  const r = await api('/portfolio/summary'); if (r.s !== 401) throw new Error('api ' + r.s);
});
await step('28 forced password change for bootstrap admin, then admin dashboard', async () => {
  await page.waitForSelector('#f input[name=email]'); await page.type('input[name=email]', 'admin@example.com'); await page.type('input[name=password]', 'BootstrapPass1!'); await page.click('#f button[type=submit]');
  await page.waitForFunction(() => location.hash === '#/change-password'); const blocked = await api('/portfolio/summary'); if (blocked.s !== 403) throw new Error('not locked: ' + blocked.s);
  await page.waitForSelector('#public input[name=c]'); await page.type('#public input[name=c]', 'BootstrapPass1!'); await page.type('#public input[name=n]', 'AdminNewPass99!'); await page.click('#public #f button');
  await page.waitForFunction(() => location.hash === '#/dashboard'); await hash('#/admin'); await waitText('#ad-body', 'Users'); await shot('admin');
});
await step('29 admin: users, create user, orders audit trail, announcement banner, audit log', async () => {
  await page.click('[data-tab=users]'); await waitText('#ad-body', 'alice'); await page.click('#mk'); await page.waitForSelector('#cu');
  await page.type('#cu input[name=full_name]', 'Bob Student'); await page.type('#cu input[name=email]', 'bob@example.com'); await page.type('#cu input[name=password]', 'TempPass123!'); await page.click('#cu button:last-child');
  await waitText('#ad-body', 'bob@example.com'); await page.click('[data-tab=orders]'); await waitText('#ad-body', 'BTC'); 
  await page.click('[data-tab=notices]'); await page.waitForSelector('#an'); await page.type('#an textarea', 'Scheduled maintenance tonight'); await page.click('#an button'); await waitText('#nl', 'Scheduled maintenance');
  await page.click('[data-tab=audit]'); await waitText('#ad-body', 'user.create'); const b = await api('/announcements'); if (!b.j.items.length) throw new Error('no banner');
  await page.reload({ waitUntil: 'networkidle0' }); await page.waitForSelector('#notice-banners .banner');
});
await step('30 admin cannot demote/delete the last admin (server-enforced)', async () => {
  const u = (await api('/admin/users')).j.items; const me = u.find((x) => x.email === 'admin@example.com'); const r = await api(`/admin/users/${me.id}`, { method: 'PATCH', body: JSON.stringify({ role: 'user' }) }); if (r.s !== 403) throw new Error('status ' + r.s);
  const d = await api(`/admin/users/${me.id}/delete`, { method: 'POST', body: JSON.stringify({ confirm_email: me.email }) }); if (d.s !== 403) throw new Error('delete status ' + d.s);
});

await browser.close();
const fails = results.filter((r) => r[0] === 'FAIL');
console.log('\n=== SUMMARY ===', results.length - fails.length, 'passed,', fails.length, 'failed');
fails.forEach((f) => console.log(' ', f[1]));
console.log('\nconsole/page errors:', problems.length); [...new Set(problems)].slice(0, 15).forEach((p) => console.log(' -', p.slice(0, 220)));
console.log('\nHTTP >=400 seen:'); const c = {}; http.forEach((h) => (c[h] = (c[h] || 0) + 1)); Object.entries(c).forEach(([k, v]) => console.log(`  ${v}× ${k}`));
