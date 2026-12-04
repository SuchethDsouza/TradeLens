// In-memory stand-in for the AI endpoints (and just enough of the rest of the app) so the real frontend can be exercised in a browser.
export function makeApi({ delay = 250, available = true, admin = false } = {}) {
  const db = { convs: [], msgs: [], seq: 1, mid: 1, prefs: { model: null, replyLength: 'balanced', useContext: true }, fail: false, calls: [] };
  const now = () => new Date().toISOString();
  const cd = (c) => ({ id: c.id, title: c.title, market: c.market, createdAt: c.createdAt, updatedAt: c.updatedAt });
  const md = (m) => ({ id: m.id, role: m.role, content: m.content, images: m.images || [], kind: m.kind || null, createdAt: m.createdAt });
  const title = (t) => { t = t.replace(/\s+/g, ' ').trim(); return t.length <= 48 ? t : t.slice(0, 48).replace(/\s\S*$/, '') + '…'; };
  const REPLY = (n, q) => `Here is answer **${n}** to “${q}”.\n\n### Key points\n- RSI above 70 is *overbought*\n- RSI below 30 is *oversold*\n\n| Level | Meaning |\n|:--|--:|\n| 30 | Oversold |\n| 70 | Overbought |\n\n\`\`\`python\ndef rsi(prices, n=14):\n    return 100 - 100 / (1 + rs)\n\`\`\`\n\nSee [docs](https://example.com).`;
  const user = { id: 7, email: 'riya@example.com', fullName: 'Riya Sharma', role: admin ? 'admin' : 'user', mustChangePassword: false, profile: { onboardingCompleted: true, theme: 'dark', primaryMarket: 'CRYPTO', defaultTimeframe: '1h' } };
  const models = [{ id: 'gemini-3.8-flash', label: 'Gemini 3.8 Flash', tier: 'flash', description: 'Balanced quality and speed. A good default for explanations and analysis.', isDefault: false },
    { id: 'gemini-3.5-flash-lite', label: 'Gemini 3.5 Flash-Lite', tier: 'lite', description: 'Lightest and quickest. Best for short questions and quick checks.', isDefault: true }];
  const json = (body, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
  const wait = () => new Promise((r) => setTimeout(r, delay));
  async function handle(method, path, body, search) {
    db.calls.push(method + ' ' + path);
    if (path === '/auth/me') return json({ authenticated: true, user });
    if (path === '/users/me' && method === 'PATCH') { user.profile.theme = body.theme; return json(user); }
    if (path === '/ai/status') return json(available ? { available: true, provider: 'gemini', model: db.prefs.model || 'gemini-3.5-flash-lite', supportsImages: true, message: null } : { available: false, provider: null, model: null, supportsImages: false, message: 'AI features are not configured.' });
    if (path === '/ai/preferences') { if (method === 'PUT') { if (body.model !== undefined) db.prefs.model = body.model || null; if (body.reply_length) db.prefs.replyLength = body.reply_length; if (body.use_context !== undefined) db.prefs.useContext = body.use_context; } return json(db.prefs); }
    if (path === '/ai/models') { await wait(); return json(available ? { available: true, models, selected: db.prefs.model || 'gemini-3.5-flash-lite', default: 'gemini-3.5-flash-lite', provider: 'gemini', message: null } : { available: false, models: [], message: 'AI features are not configured.' }); }
    if (path === '/ai/conversations' && method === 'GET') {
      const q = (search.get('q') || '').toLowerCase();
      const items = db.convs.filter((c) => !q || c.title.toLowerCase().includes(q) || db.msgs.some((m) => m.cid === c.id && m.content.toLowerCase().includes(q))).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)).map(cd);
      return json({ items });
    }
    if (path === '/ai/conversations' && method === 'DELETE') { db.convs = []; db.msgs = []; return { status: 204, body: '' }; }
    let m;
    if ((m = path.match(/^\/ai\/conversations\/(\d+)$/))) {
      const c = db.convs.find((x) => x.id === +m[1]); if (!c) return json({ detail: 'Conversation not found.' }, 404);
      if (method === 'GET') return json({ ...cd(c), messages: db.msgs.filter((x) => x.cid === c.id).map(md) });
      if (method === 'PATCH') { c.title = body.title; return json(cd(c)); }
      if (method === 'DELETE') { db.convs = db.convs.filter((x) => x !== c); db.msgs = db.msgs.filter((x) => x.cid !== c.id); return { status: 204, body: '' }; }
    }
    const exchange = (c, userMsg, q, kind) => { const a = { id: db.mid++, cid: c.id, role: 'assistant', content: kind ? `Chart summary for ${q}\n\n### Risks and uncertainties\n- Low volume` : REPLY((db.n = (db.n || 0) + 1), q), kind, createdAt: now() }; db.msgs.push(a); c.updatedAt = now(); return { conversation: cd(c), userMessage: userMsg ? md(userMsg) : null, assistantMessage: md(a), reply: a.content }; };
    if (path === '/ai/chat' && method === 'POST') {
      await wait(); if (db.fail) return json({ detail: 'Gemini returned an error (HTTP 503): overloaded' }, 503);
      let c = body.conversation_id ? db.convs.find((x) => x.id === body.conversation_id) : null;
      if (!c) { c = { id: db.seq++, title: title(body.message), market: body.market, createdAt: now(), updatedAt: now() }; db.convs.push(c); }
      const u = { id: db.mid++, cid: c.id, role: 'user', content: body.message, images: body.images, createdAt: now() }; db.msgs.push(u);
      return json(exchange(c, u, body.message));
    }
    if ((m = path.match(/^\/ai\/chat\/messages\/(\d+)\/edit$/))) {
      await wait(); const u = db.msgs.find((x) => x.id === +m[1]); if (!u) return json({ detail: 'Message not found.' }, 404);
      if (db.fail) return json({ detail: 'Gemini returned an error (HTTP 503): overloaded' }, 503);
      db.msgs = db.msgs.filter((x) => x.cid !== u.cid || x.id <= u.id); u.content = body.message; const c = db.convs.find((x) => x.id === u.cid);
      return json(exchange(c, u, body.message));
    }
    if ((m = path.match(/^\/ai\/conversations\/(\d+)\/regenerate$/))) {
      await wait(); const c = db.convs.find((x) => x.id === +m[1]); const cm = db.msgs.filter((x) => x.cid === c.id); const last = cm[cm.length - 1]; db.msgs = db.msgs.filter((x) => x !== last);
      return json(exchange(c, null, cm[cm.length - 2].content));
    }
    if (path === '/ai/chart-analysis') {
      await wait(); let c = body.conversation_id ? db.convs.find((x) => x.id === body.conversation_id) : null;
      const text = `Analyse ${body.symbol} on the ${body.timeframe} chart`;
      if (!c) { c = { id: db.seq++, title: title(text), market: body.market, createdAt: now(), updatedAt: now() }; db.convs.push(c); }
      const u = { id: db.mid++, cid: c.id, role: 'user', content: text, kind: 'chart', createdAt: now() }; db.msgs.push(u);
      return json({ id: 1, kind: 'CHART', content: {}, chat: exchange(c, u, body.symbol, 'chart') });
    }
    if (path === '/ai/insights') return json({ items: [{ id: 1, kind: 'TRADE', tradeId: 5, content: { summary: 'Disciplined entry.', whatWentWell: ['Followed plan'], whatToImprove: ['Exit earlier'], lesson: 'Stay patient.' }, createdAt: now() }] });
    if (path.startsWith('/market/search')) return json({ results: [{ symbol: 'BTCUSDT', display: 'BTC/USDT', name: 'Bitcoin', market: 'CRYPTO' }] });
    if (path === '/announcements') return json({ items: [] });
    if (path === '/notifications/unread-count') return json({ unread: 0 });
    if (path === '/alerts/unseen') return json({ items: [] });
    if (path.startsWith('/orders')) return json({ items: [] });
    if (path === '/market/status') return json({ stock: { open: false, hours: '' }, us: { open: false, hours: '' } });
    return json({});
  }
  return { db, user, handle };
}
