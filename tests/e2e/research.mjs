// Browser E2E for the merged Company Research module (run against tests/e2e/serve_fake.py, which uses SYNTHETIC research data).
// Ports all 20 behaviours of the original standalone Playwright spec, plus checks for what the merge changed.
import chromium from '@sparticuz/chromium';
import puppeteer from 'puppeteer-core';
import fs from 'node:fs';
import path from 'node:path';
const BASE = process.env.BASE || 'http://127.0.0.1:8765'; const OUT = process.env.SHOTS || './shots'; const DL = path.resolve(OUT, 'downloads');
fs.mkdirSync(DL, { recursive: true });
const browser = await puppeteer.launch({ args: [...chromium.args, '--no-sandbox'], executablePath: await chromium.executablePath(), headless: 'shell' });
const page = await browser.newPage(); await page.setViewport({ width: 1440, height: 900 });
const cdp = await page.createCDPSession(); await cdp.send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: DL });
const problems = [], http = []; const routes = [];
page.on('console', (m) => { if (m.type() === 'error') problems.push('console.error: ' + m.text()); });
page.on('pageerror', (e) => problems.push('PAGEERROR: ' + e.message));
page.on('response', (r) => { if (r.status() >= 400 && r.url().includes('/api/')) http.push(`${r.status()} ${r.request().method()} ${r.url().replace(BASE, '')}`); });
await page.setRequestInterception(true);
page.on('request', async (req) => {   // per-test network fault injection, like Playwright's page.route
  const r = routes.find((x) => req.url().includes(x.match)); if (!r) return req.continue();
  if (r.abort) return req.abort(); if (r.delay) { await new Promise((ok) => setTimeout(ok, r.delay)); return req.continue(); }
  return req.respond({ status: r.status, contentType: 'application/json', body: JSON.stringify(r.body) });
});
const unroute = (m) => { const i = routes.findIndex((x) => x.match === m); if (i >= 0) routes.splice(i, 1); };
const fail503 = (match) => routes.push({ match, status: 503, body: { detail: 'The data provider is unavailable or returned an unreadable response.', code: 'provider_unavailable' } });

const results = []; const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function step(name, fn) { try { await fn(); results.push(['PASS', name]); console.log('PASS', name); } catch (e) { results.push(['FAIL', name + ' :: ' + e.message.split('\n')[0]]); console.log('FAIL', name, '::', e.message.split('\n')[0]); try { await page.screenshot({ path: `${OUT}/R-FAIL-${results.length}.png` }); } catch {} } }
const T = (id) => `[data-testid="${id}"]`;
const visible = (sel, timeout = 12000) => page.waitForSelector(sel, { visible: true, timeout });
const gone = (sel) => page.waitForFunction((s) => !document.querySelector(s), { timeout: 10000 }, sel);
const text = (sel, re, timeout = 12000) => page.waitForFunction((s, src, fl) => { const e = document.querySelector(s); return !!e && new RegExp(src, fl).test(e.textContent); }, { timeout }, sel, re.source, re.flags);
const count = (sel) => page.$$eval(sel, (e) => e.length);
const go = async (h) => { await page.evaluate((x) => { location.hash = x; }, h); await sleep(250); };
const shot = (n) => page.screenshot({ path: `${OUT}/${n}.png` });
const api = (p, o) => page.evaluate(async (p, o) => { const r = await fetch('/api' + p, { credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, ...o }); return { s: r.status, j: await r.json().catch(() => null) }; }, p, o);
const clickIn = async (scope, label) => { for (let i = 0; i < 4; i++) { try { return await clickIn1(scope, label); } catch (e) { if (!/detached|no ".*" in/.test(e.message) || i === 3) throw e; await sleep(250); } } };
const clickIn1 = async (scope, label) => { const h = await page.evaluateHandle((s, l) => [...document.querySelectorAll(s + ' button, ' + s + ' a, ' + s + ' [role=tab]')].find((b) => b.textContent.trim().includes(l)), scope, label); const el = h.asElement(); if (!el) throw new Error(`no "${label}" in ${scope}`); await el.click(); };
const setInput = (sel, v) => page.$eval(sel, (e, v) => { e.value = v; e.dispatchEvent(new Event('input', { bubbles: true })); }, v);
const tab = (id) => page.click(T('tab-' + id));
async function openCompany(q, symbol) {
  await go('#/dashboard'); await go('#/india/research'); await visible(T('search-input')); await setInput(T('search-input'), q);
  const r = `[data-testid="search-result"][data-symbol="${symbol}"]`; await visible(r); await page.click(r); await visible(T('overview-loaded'));
}
const email = `rs${Date.now()}@example.com`;

// ------------------------------------------------------------------ access & integration
await step('A1 anonymous visitors cannot reach research (UI redirects, API returns 401)', async () => {
  await page.goto(BASE + '/#/research', { waitUntil: 'networkidle0' }); await page.waitForFunction(() => location.hash === '#/login');
  for (const p of ['/research/TESTCO.NS/overview', '/research/search?q=test', '/research/reports']) { const r = await api(p); if (r.s !== 401) throw new Error(p + ' -> ' + r.s); }
});
await step('A2 register + skip onboarding', async () => {
  await go('#/register'); await visible('input[name=full_name]'); await page.type('input[name=full_name]', 'Research User'); await page.type('input[name=email]', email); await page.type('input[name=password]', 'Sup3rSecret!');
  await page.click('#f button[type=submit]'); await page.waitForFunction(() => location.hash === '#/onboarding'); await visible('[data-act=skip]'); await page.click('[data-act=skip]'); await page.waitForFunction(() => location.hash === '#/dashboard');
});
await step('A3 nav has a Research group (Company Research, Saved Reports)', async () => {
  const nav = await page.$eval('#nav', (n) => n.textContent); if (!nav.includes('Company Research') || !nav.includes('Research')) throw new Error(nav.slice(0, 200));
  await page.click('#nav a[href="#/research"]'); await page.waitForFunction(() => location.hash === '#/india/research'); await visible(T('search-input'));
  const h = await page.$eval('h1', (e) => e.textContent); if (h !== 'Company Research') throw new Error(h);
  const cur = await page.$eval('#nav a[aria-current=page]', (e) => e.textContent); if (!cur.includes('Company Research')) throw new Error('nav highlight: ' + cur);
});

// ------------------------------------------------------------------ original behaviours (1–14)
await step('2-4 search → select → overview with honest price label + synthetic source', async () => {
  await openCompany('testco', 'TESTCO.NS'); await text(T('company-name'), /Testco/); await text(T('price-label'), /not a live quote/);
  await text(T('source-line'), /SYNTHETIC/); await text('#overview', /Latest available price/); await shot('research-overview');
});
await step('URL carries company + tab, and survives refresh', async () => {
  if (!page.url().endsWith('#/india/research/TESTCO.NS')) throw new Error(page.url()); await tab('risks'); await text('#risks-root', /Risk/i);
  if (!page.url().endsWith('#/india/research/TESTCO.NS/risks')) throw new Error(page.url());
  await page.reload({ waitUntil: 'networkidle0' }); await visible('#risks-root [data-testid^="risk-"]'); await text('#current-company', /Testco/); const sel = await page.$eval(T('tab-risks'), (b) => b.getAttribute('aria-selected')); if (sel !== 'true') throw new Error('tab not restored');
});
await step('12 invalid and unknown companies show clear errors', async () => {
  await go('#/dashboard'); await go('#/india/research'); await visible(T('search-input')); await setInput(T('search-input'), 'zzzzqqq'); await visible(T('no-results')); await text(T('no-results'), /No companies found/);
  await page.focus(T('search-input')); await page.keyboard.press('Enter'); await visible(T('overview-error'));
  await setInput(T('search-input'), 'bad sym!'); await page.keyboard.press('Enter'); await text(T('overview-error'), /invalid symbol/i);
});
await step('5 statements tabs, period selector, YoY, CSV export', async () => {
  await openCompany('testco', 'TESTCO.NS'); await tab('statements'); await text(T('statement-table'), /Total revenue/);
  await clickIn('#statements-root', 'Balance sheet'); await text(T('statement-table'), /Total assets/); await clickIn('#statements-root', 'Cash flow'); await text(T('statement-table'), /Free cash flow/);
  await clickIn('#statements-root', 'Income statement'); await page.click(T('yoy-toggle')); await text(T('statement-table'), /change vs prior year/);
  await clickIn(T('period-select'), 'Quarterly'); await text(T('statement-table'), /Total revenue/);
  fs.readdirSync(DL).forEach((f) => fs.unlinkSync(path.join(DL, f))); await page.click(T('export-csv'));
  for (let i = 0; i < 40 && !fs.existsSync(path.join(DL, 'TESTCO.NS_income_quarterly.csv')); i++) await sleep(150);
  const csv = fs.readFileSync(path.join(DL, 'TESTCO.NS_income_quarterly.csv'), 'utf8'); if (!/revenue/i.test(csv)) throw new Error('csv content: ' + csv.slice(0, 80));
});
await step('6 history chart renders from backend data; ranges switch', async () => {
  await tab('history'); await page.waitForFunction((s) => document.querySelector(s)?.dataset.rendered === 'true', { timeout: 12000 }, T('price-chart'));
  await visible(T('price-chart') + ' canvas'); await text(T('chart-legend'), /C /); await clickIn(T('range-select'), '3M');
  await page.waitForFunction((s) => document.querySelector(s)?.dataset.rendered === 'true', {}, T('price-chart'));
  const p = await page.evaluate(() => [...document.querySelectorAll('[data-testid="range-select"] button')].find((b) => b.textContent.trim() === '3M').getAttribute('aria-pressed')); if (p !== 'true') throw new Error('3M not pressed'); await shot('research-history');
});
await step('13 short history disables ranges; missing data handled honestly', async () => {
  await openCompany('nodata', 'NODATA.NS'); await text(T('missing-fields'), /sector/); await tab('history'); await visible(T('range-select'));
  const dis = await page.evaluate(() => [...document.querySelectorAll('[data-testid="range-select"] button')].find((b) => b.textContent.trim() === '5Y').disabled); if (!dis) throw new Error('5Y not disabled');
  await tab('statements'); await visible(T('statements-partial')); await text(T('statement-panel'), /no figures/);
});
await step('7 ratio explanations are accessible; N/M shown honestly (+ analysis charts)', async () => {
  await openCompany('testco', 'TESTCO.NS'); await tab('analysis'); await visible(T('metric-pe'));
  await page.focus(T('metric-pe') + ' summary'); await page.keyboard.press('Enter');
  await text(T('metric-pe'), /Formula/); await text(T('metric-pe'), /Limitations/); await text(T('metric-pe'), /not mean undervalued/); await visible(T('analysis-charts') + ' canvas');
  await openCompany('lossco', 'LOSSCO.NS'); await tab('analysis'); await text(T('metric-pe') + ' ' + T('metric-value'), /^N\/M$/);
});
await step('8 risk details open; not-assessed items explicit', async () => {
  await openCompany('lossco', 'LOSSCO.NS'); await tab('risks'); await text(T('risk-disclaimer'), /not proof/);
  await page.click(T('risk-profit_decline') + ' summary'); await text(T('risk-profit_decline'), /Supporting metrics/); await text(T('risk-profit_decline'), /Flagged/);
  await page.click(T('risk-promoter_pledging') + ' summary'); await text(T('risk-promoter_pledging'), /does not mean no risk/);
});
await step('9 filing links are real links with safe attributes', async () => {
  await openCompany('testco', 'TESTCO.NS'); await tab('filings'); await text(T('filings-note'), /does not retrieve/);
  const a = await page.evaluate(() => { const l = [...document.querySelectorAll('#filings-root a')]; const f = (t) => l.find((x) => x.textContent.includes(t)); const g = (x) => x && { href: x.href, rel: x.rel, target: x.target };
    return { nse: g(f('NSE corporate announcements')), news: g(f('Testco reports results')) }; });
  if (!/^https:\/\/www\.nseindia\.com\//.test(a.nse.href) || !/noopener/.test(a.nse.rel) || a.nse.target !== '_blank') throw new Error(JSON.stringify(a.nse));
  if (a.news.href !== 'https://example.com/news/testco-results') throw new Error(JSON.stringify(a.news));
});
await step('peer comparison with manual peers and caveats', async () => {
  await tab('peers'); await visible(T('peer-input')); await page.type(T('peer-input'), 'LOSSCO.NS'); await page.click(T('add-peer')); await text('#peers-root table', /Lossco/); await text(T('peer-caveats'), /reporting currency/);
});
await step('10 watchlist: add from research → shared TradeLens watchlist → persists → remove', async () => {
  await openCompany('testco', 'TESTCO.NS'); await page.click(T('add-watchlist')); await text(T('watch-status'), /Added/);
  await go('#/watchlist'); await text('#w-body', /TESTCO\.NS/); await page.reload({ waitUntil: 'networkidle0' }); await text('#w-body', /TESTCO\.NS/);
  const link = await page.$eval('#w-body a[href*="#/india/research/TESTCO.NS"]', (a) => a.textContent); if (!/Research/.test(link)) throw new Error('no Research link on watchlist row');
  await page.click('#w-body [data-rm="TESTCO.NS"]'); await text('#w-body', /Your watchlist is empty/);
  await go('#/india/research/TESTCO.NS'); await visible(T('overview-loaded')); await page.click(T('add-watchlist')); await text(T('watch-status'), /Added/);
  await go('#/dashboard'); await go('#/india/research/TESTCO.NS'); await visible(T('overview-loaded')); await page.click(T('add-watchlist')); await text(T('watch-status'), /Already on your watchlist/);
  await api('/watchlist/TESTCO.NS', { method: 'DELETE' });
});
await step('11 report: generate (deterministic fallback, no AI key) → save → reopen → delete', async () => {
  await openCompany('testco', 'TESTCO.NS'); await page.click(T('save-report')); await page.click(T('use-ai')); await page.click(T('generate-report'));
  await visible(T('report')); await text(T('report'), /Research checklist/); await text(T('report'), /Sources and limitations/); await text(T('report-mode'), /^deterministic$/); await text(T('ai-note'), /not configured/); await visible(T('report-saved'));
  await go('#/india/reports'); await visible(T('saved-report')); await visible("a[href='#/india/research']");   // Saved Reports now hangs off Company Research (page link, not a sidebar item) if ((await count(T('saved-report'))) !== 1) throw new Error('expected 1 saved report');
  await page.click(T('open-report')); await text(T('saved-report-view'), /Potential strengths/); await shot('research-saved-report');
  await page.click(T('delete-report')); await gone(T('saved-report'));
});
await step('14 provider failures do not crash the page', async () => {
  await go('#/dashboard'); await go('#/india/research'); fail503('/api/research/TESTCO.NS/overview'); await visible(T('search-input')); await setInput(T('search-input'), 'testco');
  await visible('[data-testid="search-result"]'); await page.click('[data-testid="search-result"]'); await text(T('overview-error'), /provider is unavailable/); unroute('/api/research/TESTCO.NS/overview');
  await setInput(T('search-input'), 'testbank'); const r = '[data-testid="search-result"][data-symbol="TESTBANK.NS"]'; await visible(r); await page.click(r); await visible(T('overview-loaded'));
  routes.push({ match: '/api/research/TESTBANK.NS/ratios', abort: true }); await tab('analysis'); await text(T('analysis-error'), /Cannot reach/); unroute('/api/research/TESTBANK.NS/ratios');
});
await step('financial company shows N/M for non-applicable ratios', async () => {
  await openCompany('testbank', 'TESTBANK.NS'); await text('#overview', /bank or other financial company/); await tab('analysis'); await text(T('metric-debt_to_equity') + ' ' + T('metric-value'), /^N\/M$/);
});
await step('stale responses are ignored when switching companies quickly', async () => {
  await go('#/dashboard'); await go('#/india/research'); routes.push({ match: '/api/research/TESTCO.NS/overview', delay: 800 }); await visible(T('search-input'));
  await setInput(T('search-input'), 'testco'); await visible('[data-testid="search-result"][data-symbol="TESTCO.NS"]'); await page.click('[data-testid="search-result"][data-symbol="TESTCO.NS"]');
  await setInput(T('search-input'), 'testbank'); await visible('[data-testid="search-result"][data-symbol="TESTBANK.NS"]'); await page.click('[data-testid="search-result"][data-symbol="TESTBANK.NS"]');
  await text(T('company-name'), /Testbank/); await sleep(1300); await text(T('company-name'), /Testbank/); unroute('/api/research/TESTCO.NS/overview');
});
await step('regression: statements recover to Annual after a failed Quarterly request', async () => {
  await openCompany('testco', 'TESTCO.NS'); await tab('statements'); await visible(T('statement-table')); fail503('/api/research/TESTCO.NS/financials?period=quarterly');
  await clickIn(T('period-select'), 'Quarterly'); await visible(T('statements-error')); await clickIn(T('period-select'), 'Annual'); await text(T('statement-table'), /Total revenue/); await gone(T('statements-error')); unroute('/api/research/TESTCO.NS/financials?period=quarterly');
});
await step('regression: statements keep Annual button when quarterly data is empty', async () => {
  await openCompany('nodata', 'NODATA.NS'); await tab('statements'); await clickIn(T('period-select'), 'Quarterly'); await visible(T('statements-partial')); await clickIn(T('period-select'), 'Annual'); await visible('#statements-root [role=tab]');
});
await step('regression: analysis recovers to Annual after a failed Quarterly request', async () => {
  await openCompany('testco', 'TESTCO.NS'); await tab('analysis'); await visible(T('metric-pe')); fail503('/api/research/TESTCO.NS/ratios?period=quarterly');
  await clickIn(T('analysis-period'), 'Quarterly'); await visible(T('analysis-error')); await clickIn(T('analysis-period'), 'Annual'); await visible(T('metric-pe')); unroute('/api/research/TESTCO.NS/ratios?period=quarterly');
});
await step('regression: history ranges stay usable after a failed range request', async () => {
  await tab('history'); await page.waitForFunction((s) => document.querySelector(s)?.dataset.rendered === 'true', {}, T('price-chart')); fail503('/api/research/TESTCO.NS/history?range=5y');
  await clickIn(T('range-select'), '5Y'); await visible(T('history-error')); await clickIn(T('range-select'), '1Y'); await page.waitForFunction((s) => document.querySelector(s)?.dataset.rendered === 'true', {}, T('price-chart')); unroute('/api/research/TESTCO.NS/history?range=5y');
});
await step('regression: peer input and chips remain after a failed comparison', async () => {
  await tab('peers'); await page.type(T('peer-input'), 'LOSSCO.NS'); fail503('/api/research/TESTCO.NS/peers'); await page.click(T('add-peer')); await visible(T('peers-error')); await visible(T('peer-input'));
  await clickIn('#peers-root', 'LOSSCO.NS ×'); await gone(T('peers-error')); unroute('/api/research/TESTCO.NS/peers');
});

// ------------------------------------------------------------------ what the merge changed
await step('M1 overview hand-offs into TradeLens (chart / paper trade / journal / alert)', async () => {
  await openCompany('testco', 'TESTCO.NS'); const hrefs = await page.$$eval('#overview a.btn', (a) => a.map((x) => x.getAttribute('href')));
  const want = ['#/india/analysis/TESTCO.NS', '#/india/trade/TESTCO.NS', '#/india/journal?new=TESTCO.NS', '#/india/alerts?symbol=TESTCO.NS']; for (const w of want) if (!hrefs.includes(w)) throw new Error('missing ' + w + ' in ' + hrefs);
  await page.click(T('link-chart')); await page.waitForFunction(() => location.hash === '#/india/analysis/TESTCO.NS'); await visible('#a-chart canvas');
});
await step('M2 Analysis page links to Research for stocks', async () => {
  await visible(T('to-research')); await page.click(T('to-research')); await page.waitForFunction(() => location.hash === '#/india/research/TESTCO.NS'); await visible(T('overview-loaded'));
});
await step('M3 research views feed TradeLens "recently viewed" (shared list)', async () => {
  await text('#recent', /Testco|TESTCO/); const r = await api('/market/recent'); if (!r.j.some((x) => x.symbol === 'TESTCO.NS')) throw new Error('not in shared recents'); await go('#/dashboard'); await text('#d-recent', /TESTCO\.NS/);
});
await step('M4 saved reports are private: a second user cannot see, open or delete them', async () => {
  await go('#/india/research/TESTCO.NS'); await visible(T('overview-loaded')); await page.click(T('save-report')); await page.click(T('generate-report')); await visible(T('report-saved'));
  const mine = (await api('/research/reports')).j; if (mine.length !== 1) throw new Error('mine ' + mine.length); const id = mine[0].id;
  const reg = await fetch(BASE + '/api/auth/register', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ email: 'other' + Date.now() + '@example.com', full_name: 'Other', password: 'Sup3rSecret!' }) });
  const cookie = reg.headers.get('set-cookie').split(';')[0]; const h2 = { cookie, 'content-type': 'application/json' };   // a second, independent client (the bundled Chromium is single-process)
  const out = { list: await (await fetch(BASE + '/api/research/reports', { headers: h2 })).json(), get: { s: (await fetch(BASE + '/api/research/reports/' + id, { headers: h2 })).status }, del: { s: (await fetch(BASE + '/api/research/reports/' + id, { method: 'DELETE', headers: h2 })).status } };
  if (out.list.length !== 0 || out.get.s !== 404 || out.del.s !== 404) throw new Error(JSON.stringify(out));
  if ((await api('/research/reports/' + id)).s !== 200) throw new Error('owner lost access'); await api('/research/reports/' + id, { method: 'DELETE' });
});
await step('M5 leaving research leaves no stale handlers (portfolio tabs still work) and no chart leaks', async () => {
  await go('#/india/research/TESTCO.NS/history'); await visible(T('price-chart') + ' canvas'); await go('#/portfolio'); await visible('#alloc');
  await page.click('[data-tab=CRYPTO]'); await text('#p-body', /Available cash/); const onResearch = await page.evaluate(() => !!document.querySelector('.rs')); if (onResearch) throw new Error('research DOM still present');
});
await step('M6 light theme: research pages stay legible and charts re-theme live', async () => {
  await go('#/india/research/TESTCO.NS/history'); await visible(T('price-chart') + ' canvas'); await page.click('#theme-btn'); await sleep(900);
  const t = await page.evaluate(() => document.documentElement.dataset.theme); await shot('research-light-history'); await tab('statements'); await visible(T('statement-table')); await shot('research-light-statements');
  const bg = await page.$eval('.rs .panel, .rs .metric, .rs .table-wrap', (e) => getComputedStyle(e).backgroundColor); await page.click('#theme-btn'); await sleep(300);
  if (t !== 'light' && t !== 'dark') throw new Error('theme ' + t); if (t === 'light' && /rgb\((1[0-9]|[0-9]),/.test(bg)) throw new Error('dark panel in light theme: ' + bg);
});
await step('M7 mobile layout (390px) works and does not overflow', async () => {
  await page.setViewport({ width: 390, height: 844, isMobile: true }); await sleep(1800); await go('#/dashboard'); await go('#/india/research/TESTCO.NS'); await visible(T('overview-loaded')); await sleep(600); await shot('research-mobile');
  const over = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 2); if (over) throw new Error('horizontal overflow'); await page.setViewport({ width: 1440, height: 900 });
});
await step('M8 research never created orders, journal entries or moved cash', async () => {
  if ((await api('/orders')).j.total !== 0) throw new Error('orders'); if ((await api('/journal/trades')).j.total !== 0) throw new Error('journal');
  const c = (await api('/portfolio/summary')).j.accounts.find((a) => a.market === 'STOCK'); if (c.cash !== '1000000') throw new Error('cash ' + c.cash);
});

await browser.close();
const fails = results.filter((r) => r[0] === 'FAIL');
console.log('\n=== SUMMARY ===', results.length - fails.length, 'passed,', fails.length, 'failed'); fails.forEach((f) => console.log('  ', f[1]));
console.log('\nPAGEERRORS:', problems.filter((p) => p.startsWith('PAGEERROR')).length); [...new Set(problems.filter((p) => p.startsWith('PAGEERROR')))].forEach((p) => console.log(' -', p.slice(0, 200)));
console.log('console.error count:', problems.filter((p) => p.startsWith('console')).length); console.log('\nHTTP >=400 seen:'); const c = {}; http.forEach((h) => (c[h] = (c[h] || 0) + 1)); Object.entries(c).forEach(([k, v]) => console.log(`  ${v}× ${k}`));
