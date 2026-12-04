import { chromium } from 'playwright';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { makeApi } from './fake-api.mjs';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';

// Browser test of the AI chat UI against an in-memory fake of the AI endpoints (fake-api.mjs): no Python, no internet. Screenshots go to ./shots.
const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), 'shots');
import fs from 'node:fs'; fs.mkdirSync(OUT, { recursive: true });
const srv = spawn('python3', ['-m', 'http.server', '8765', '--bind', '127.0.0.1'], { cwd: path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..'), stdio: 'ignore' });
await new Promise((r) => setTimeout(r, 800));
const APP = 'http://127.0.0.1:8765/static/index.html';
const browser = await chromium.launch();
const errors = [];
const fails = [];
const ok = (name) => console.log('ok -', name);

async function session({ w, h, theme = 'dark', mobile = false, api = {} }) {
  const fake = makeApi(api);
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1, permissions: ['clipboard-read', 'clipboard-write'] });
  await ctx.addInitScript((t) => { localStorage.setItem('tl-theme', t); }, theme);
  const page = await ctx.newPage();
  page.on('pageerror', (e) => errors.push('pageerror: ' + e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push('console: ' + m.text()); });
  await page.route('**/api/**', async (route) => {
    const u = new URL(route.request().url()); const path = u.pathname.replace(/^\/api/, '');
    let body; try { body = route.request().postDataJSON(); } catch { body = undefined; }
    const r = await fake.handle(route.request().method(), path, body, u.searchParams);
    await route.fulfill(r);
  });
  await page.goto(APP + '#/crypto/ai');
  await page.waitForSelector('.cb-hero');
  return { page, fake, ctx };
}
const shot = (page, name) => page.screenshot({ path: path.join(OUT, name + '.png') });
const txt = (page, sel) => page.locator(sel).first().innerText();

// ======================================================================= phone, dark
{
  const { page, fake, ctx } = await session({ w: 390, h: 844, mobile: true });
  assert.match(await txt(page, '.cb-hero h2'), /Riya/); ok('greeting names the user');
  assert.equal(await page.locator('.cb-chip').count(), 4); ok('4 suggestions');
  assert.equal(await page.locator('#cb-panel').evaluate((n) => n.inert), true); ok('drawer is inert while closed');
  await page.waitForTimeout(1500); await shot(page, '01-phone-hero-dark');

  // send via the button
  await page.fill('#cb-ta', 'Explain RSI divergence in simple words, please and thank you very much');
  assert.equal(await page.locator('#cb-send').isDisabled(), false); ok('send enables with text');
  await page.click('#cb-send');
  await page.waitForSelector('.cb-typing'); ok('typing indicator shows');
  await shot(page, '02-phone-typing');
  await page.waitForSelector('.cb-answer.md');
  assert.equal(await page.locator('.cb-bubble').count(), 1);
  assert.match(await txt(page, '.cb-title'), /Explain RSI divergence in simple words, please…/); ok('title from first message');
  assert.equal(await page.locator('.md-code').count(), 1); assert.equal(await page.locator('.md-table table').count(), 1); ok('markdown: code block + table');
  assert.equal(await page.locator('.cb-composer').evaluate((n) => n.getBoundingClientRect().bottom <= innerHeight + 1), true); ok('composer stays on screen');
  const sw = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth); assert.ok(sw, 'no horizontal page overflow'); ok('no horizontal overflow');
  await shot(page, '03-phone-chat-dark');

  // copy code
  await page.click('.md-copy'); await page.waitForFunction(() => document.querySelector('.md-copy').textContent === 'Copied'); ok('code copy button');
  assert.match(await page.evaluate(() => navigator.clipboard.readText()), /def rsi/);

  // second message then edit the FIRST one
  await page.fill('#cb-ta', 'and MACD?'); await page.click('#cb-send'); await page.waitForFunction(() => document.querySelectorAll('.cb-answer.md').length === 2);
  await page.locator('.cb-msg.user').first().locator('[data-act=edit]').click();
  await page.waitForSelector('#cb-edit-ta'); await shot(page, '04-phone-edit');
  await page.fill('#cb-edit-ta', 'Explain RSI, briefly'); await page.click('[data-act=edit-save]');
  await page.waitForSelector('.cb-typing');
  assert.equal(await page.locator('.cb-msg.user').count(), 1); ok('edit: later messages drop while regenerating');
  await page.waitForSelector('.cb-answer.md');
  assert.equal(await page.locator('.cb-msg.user').count(), 1); assert.equal(await page.locator('.cb-answer.md').count(), 1);
  assert.match(await txt(page, '.cb-bubble'), /Explain RSI, briefly/); ok('edit: question replaced and answered again');

  // regenerate
  await page.click('[data-act=regen]'); await page.waitForSelector('.cb-typing'); await page.waitForSelector('.cb-answer.md');
  assert.match(await txt(page, '.cb-answer.md'), /Here is answer 4 /); assert.equal(await page.locator('.cb-answer.md').count(), 1); ok('regenerate replaces the answer');

  // drawer
  await page.click('.cb-head [data-act=panel]'); await page.waitForTimeout(400);
  assert.equal(await page.locator('.cb').evaluate((n) => n.classList.contains('panel-open')), true);
  assert.equal(await page.locator('.cb-item').count(), 1); await shot(page, '05-phone-drawer');
  // Android Back closes the drawer
  await page.goBack(); await page.waitForTimeout(400);
  assert.equal(await page.locator('.cb').evaluate((n) => n.classList.contains('panel-open')), false); ok('Back button closes the drawer');
  assert.ok((await page.url()).includes('#/crypto/ai?c=1'), page.url()); ok('chat id kept in the URL');

  // new chat (header icon) then search for the old chat from the drawer
  await page.click('.cb-head [data-act=new]'); await page.waitForSelector('.cb-hero'); assert.equal(await txt(page, '.cb-title'), 'New chat');
  await page.click('.cb-head [data-act=panel]'); await page.waitForTimeout(350);
  await page.fill('#cb-q', 'zzz'); await page.waitForSelector('.cb-none'); await page.fill('#cb-q', 'rsi'); await page.waitForSelector('.cb-item'); ok('search chats');
  await page.click('.cb-open'); await page.waitForSelector('.cb-bubble'); await page.waitForTimeout(400);
  assert.equal(await page.locator('.cb').evaluate((n) => n.classList.contains('panel-open')), false); ok('opening a chat closes the drawer and loads it');

  // rename + delete
  await page.click('.cb-head [data-act=panel]'); await page.waitForTimeout(350);
  await page.click('.cb-more'); await page.click('.cb-menu button:has-text("Rename")');
  await page.waitForSelector('#cb-rn'); await page.fill('#cb-rn input', 'RSI notes'); await page.click('#cb-rn .btn:not(.btn-ghost)');
  await page.waitForFunction(() => document.querySelector('.cb-open')?.textContent === 'RSI notes'); ok('rename chat');
  await shot(page, '06-phone-rename-done');
  await page.click('.cb-more'); await page.click('.cb-menu button:has-text("Delete")'); await page.click('#dialog [data-ok]');
  await page.waitForSelector('.cb-none'); assert.equal(fake.db.convs.length, 0); ok('delete chat');
  await ctx.close();
}

// ======================================================================= phone: pages, sheet, settings
{
  const { page, fake, ctx } = await session({ w: 390, h: 844, mobile: true, api: { admin: true } });
  await page.click('.cb-head [data-act=panel]'); await page.waitForTimeout(350);
  await page.click('#cb-panel [data-s=models]'); await page.waitForSelector('.cb-model'); await page.waitForTimeout(400);
  assert.equal(await page.locator('.cb-model').count(), 2); assert.equal(await page.locator('.cb-model[aria-checked=true]').count(), 1); ok('model cards with one selected');
  await shot(page, '07-phone-models');
  await page.click('.cb-model:has-text("3.8 Flash")'); await page.waitForTimeout(300);
  assert.equal(fake.db.prefs.model, 'gemini-3.8-flash'); assert.match(await txt(page, '.cb-model[aria-checked=true]'), /3\.8 Flash/); ok('pick model saves preference');
  await page.goBack(); await page.waitForTimeout(450);
  assert.match(await txt(page, '#cb-pill'), /3\.8 Flash/); ok('header pill follows the model');
  // settings
  await page.click('#cb-panel [data-s=settings]'); await page.waitForSelector('.cb-group'); await page.waitForTimeout(400);
  await shot(page, '08-phone-settings');
  await page.click('[data-act=length][data-v=concise]'); await page.waitForTimeout(200); assert.equal(fake.db.prefs.replyLength, 'concise'); ok('reply length setting');
  await page.click('[data-k=use_context]'); await page.waitForTimeout(200); assert.equal(fake.db.prefs.useContext, false); ok('data sharing switch');
  assert.equal(await page.locator('.cb-screen a[href="#/admin/ai"]').count(), 1); ok('admin sees the API key manage link');
  await page.click('[data-act=theme][data-v=light]'); await page.waitForTimeout(200);
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), 'light'); assert.equal(fake.user.profile.theme, 'light'); ok('theme switch persists');
  await shot(page, '09-phone-settings-light');
  await page.goBack(); await page.waitForTimeout(450); await page.goBack(); await page.waitForTimeout(450);   // settings, then the drawer under it
  // chart analysis via the + menu
  await page.click('#cb-plus'); await page.click('.cb-menu button:has-text("Analyse a chart")'); await page.waitForTimeout(450);
  await shot(page, '10-phone-sheet-light');
  await page.fill('#cb-sym input', 'btc'); await page.waitForSelector('#cb-sym li[data-i]'); await page.click('#cb-sym li[data-i]');
  await page.click('[data-tf="4h"]'); await page.click('#cb-go'); await page.waitForSelector('.cb-typing'); await page.waitForSelector('.cb-answer.md');
  assert.match(await txt(page, '.cb-bubble'), /Analyse BTCUSDT on the 4h chart/); assert.equal(await page.locator('.cb-msg.user [data-act=edit]').count(), 0); ok('chart analysis lands in the chat and cannot be edited');
  assert.equal(await page.locator('[data-act=regen]').count(), 0); ok('no regenerate on a chart analysis');
  await shot(page, '11-phone-chart-light');
  // insights
  await page.click('.cb-head [data-act=panel]'); await page.waitForTimeout(350); await page.click('#cb-panel [data-s=insights]'); await page.waitForSelector('.cb-ins'); ok('saved insights page');
  await ctx.close();
}

// ======================================================================= error + retry
{
  const { page, fake, ctx } = await session({ w: 390, h: 844, mobile: true });
  fake.db.fail = true; await page.fill('#cb-ta', 'hello there'); await page.click('#cb-send');
  await page.waitForSelector('.cb-answer.err'); assert.match(await txt(page, '.cb-answer.err'), /overloaded/); ok('error shown inline');
  assert.equal(await page.locator('#cb-send').isDisabled(), true);
  fake.db.fail = false; await page.click('[data-act=retry]'); await page.waitForSelector('.cb-answer.md'); assert.equal(await page.locator('.cb-bubble').count(), 1); ok('retry works without duplicating the question');
  // failed edit restores everything
  await page.locator('[data-act=edit]').first().click(); await page.fill('#cb-edit-ta', 'changed'); fake.db.fail = true; await page.click('[data-act=edit-save]');
  await page.waitForSelector('.toast.error'); assert.match(await txt(page, '.cb-bubble'), /hello there/); assert.equal(await page.locator('.cb-answer.md').count(), 1); ok('failed edit leaves the chat untouched');
  await ctx.close();
}

// ======================================================================= not set up
{
  const { page, ctx } = await session({ w: 390, h: 844, mobile: true, api: { available: false, admin: false } });
  await page.waitForSelector('.cb-notice'); assert.equal(await page.locator('#cb-ta').isDisabled(), true); assert.equal(await page.locator('.cb-chip').count(), 0);
  assert.match(await txt(page, '#cb-pill'), /Not set up/); ok('graceful when AI is not configured');
  await shot(page, '12-phone-unavailable'); await ctx.close();
}

// ======================================================================= desktop
for (const theme of ['dark', 'light']) {
  const { page, ctx } = await session({ w: 1280, h: 800, theme });
  assert.equal(await page.locator('#cb-panel').evaluate((n) => n.getBoundingClientRect().width > 250 && !n.inert), true); ok(`desktop (${theme}): panel is persistent`);
  assert.equal(await page.locator('.cb-head [data-act=panel]').isVisible(), false);
  await page.waitForTimeout(1400); await shot(page, `13-desktop-hero-${theme}`);
  await page.fill('#cb-ta', 'first line'); await page.press('#cb-ta', 'Shift+Enter'); await page.type('#cb-ta', 'second line');
  assert.equal(await page.inputValue('#cb-ta'), 'first line\nsecond line'); ok('shift+enter adds a line');
  await page.press('#cb-ta', 'Enter'); await page.waitForSelector('.cb-answer.md');
  assert.equal(await page.locator('.cb-bubble').innerText(), 'first line\nsecond line'); ok('enter sends on desktop');
  await shot(page, `14-desktop-chat-${theme}`);
  await ctx.close();
}

await browser.close(); srv.kill();
const real = errors.filter((e) => !/favicon|ERR_FAILED|Failed to load resource/.test(e));
console.log(real.length ? 'BROWSER ERRORS:\n' + real.join('\n') : 'no browser errors');
process.exit(real.length ? 1 : 0);
