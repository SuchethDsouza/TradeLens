// DEMO / ILLUSTRATIVE FIXTURES — used ONLY by tests/visual/shoot.mjs to render the UI without a backend or internet.
// None of these numbers are real market data and none are shipped to users.
const now = new Date().toISOString();
const rnd = (seed) => { let s = seed; return () => (s = (s * 1664525 + 1013904223) % 4294967296) / 4294967296; };
const candles = (seed, base, n = 220, step = 86400) => {
  const r = rnd(seed); let p = base * 0.85; const end = Math.floor(Date.now() / 1000 / step) * step - step; const out = [];
  for (let i = 0; i < n; i++) { const o = p; p = Math.max(1, p * (1 + (r() - 0.47) * 0.022 + 0.0015 * Math.sin(i / 12))); out.push({ time: end - step * (n - 1 - i), open: o, high: Math.max(o, p) * (1 + r() * 0.006), low: Math.min(o, p) * (1 - r() * 0.006), close: p, volume: 1e5 + r() * 9e5 }); }
  return out;
};
const spark = (seed, up) => { const r = rnd(seed); let v = 100; return Array.from({ length: 30 }, (_, i) => (v += (r() - (up ? 0.38 : 0.62)) * 3 + 0.2)); };
export const user = (role = 'user') => ({ id: role === 'admin' ? 1 : 2, email: role === 'admin' ? 'admin@example.com' : 'alice@example.com', fullName: role === 'admin' ? 'Admin Root' : 'Alice Monthero', role, mustChangePassword: false, createdAt: now,
  profile: { onboardingCompleted: true, primaryMarket: 'STOCK', experienceLevel: 'INTERMEDIATE', defaultTimeframe: '1D', theme: (globalThis.process?.env?.THEME === 'light' ? 'light' : 'dark'), riskPerTradePct: '1' } });
const idx = [
  { symbol: '^NSEI', name: 'NIFTY 50', region: 'IN', price: '24783.45', change: '142.65', changePercent: '0.58', spark: spark(1, true) },
  { symbol: '^BSESN', name: 'SENSEX', region: 'IN', price: '81319.92', change: '487.24', changePercent: '0.6', spark: spark(2, true) },
  { symbol: '^NSEBANK', name: 'NIFTY BANK', region: 'IN', price: '55728.70', change: '320.40', changePercent: '0.58', spark: spark(3, true) },
].map((i) => ({ ...i, asOf: now, isDelayed: false, error: null }));
const mv = (rows) => rows.map(([symbol, name, price, cp]) => ({ symbol, name, price, change: (price * cp / 100).toFixed(2), changePercent: cp, asOf: now }));
const gainers = mv([['INDHOTEL.NS', 'The Indian Hotels', 820.5, 6.78], ['TATACOMM.NS', 'Tata Communications', 1892.3, 5.94], ['JSWSTEEL.NS', 'JSW Steel', 1122.75, 5.21], ['HINDALCO.NS', 'Hindalco Industries', 781.2, 4.87], ['BAJFINANCE.NS', 'Bajaj Finance', 9284.6, 4.32]]);
const losers = mv([['BHARTIARTL.NS', 'Bharti Airtel', 1639.4, -3.24], ['TATASTEEL.NS', 'Tata Steel', 144.8, -2.97], ['SUNPHARMA.NS', 'Sun Pharmaceutical', 1742.5, -2.71], ['DRREDDY.NS', "Dr. Reddy's Laboratories", 1243.2, -2.45], ['ICICIBANK.NS', 'ICICI Bank', 1420.7, -2.31]]);
const acct = { market: 'STOCK', currency: 'INR', initialBalance: '1000000', cash: '988458', investedValue: '11542', marketValue: '11670', equity: '1000128', unrealizedPnl: '128', realizedPnl: '0', totalFees: '5.77', totalReturnPct: '0.0128', pricesComplete: true, positionCount: 1, allocation: [{ symbol: 'RELIANCE.NS', value: '11670' }, { symbol: 'CASH', value: '988458' }] };
const crypto = { ...acct, market: 'CRYPTO', currency: 'USDT', initialBalance: '10000', cash: '10000', investedValue: '0', marketValue: '0', equity: '10000', unrealizedPnl: '0', realizedPnl: '0', totalReturnPct: '0', positionCount: 0, allocation: [{ symbol: 'CASH', value: '10000' }] };
const orders = [
  { id: 2, market: 'STOCK', symbol: 'TCS.NS', side: 'SELL', orderType: 'MARKET', quantity: '5', limitPrice: null, status: 'FILLED', executedPrice: '3420', value: '17100', fee: '8.55', realizedPnl: '120', createdAt: now, executedAt: now },
  { id: 1, market: 'STOCK', symbol: 'RELIANCE.NS', side: 'BUY', orderType: 'MARKET', quantity: '10', limitPrice: null, status: 'FILLED', executedPrice: '1150', value: '11500', fee: '5.75', realizedPnl: null, createdAt: now, executedAt: now },
  { id: 3, market: 'STOCK', symbol: 'INFY.NS', side: 'BUY', orderType: 'LIMIT', quantity: '10', limitPrice: '1140', status: 'PENDING', executedPrice: null, value: null, fee: null, realizedPnl: null, createdAt: now, executedAt: null },
];
const position = { market: 'STOCK', symbol: 'RELIANCE.NS', side: 'LONG', quantity: '10', avgEntryPrice: '1154.2', currentPrice: '1167', invested: '11542', marketValue: '11670', unrealizedPnl: '128', unrealizedPnlPct: '1.12', realizedPnl: '0', currency: 'INR', priceAvailable: true, priceIsDelayed: false, priceAsOf: now, stopLoss: null, takeProfit: null, openedAt: now };
const stats = { totalTrades: 42, tradeCount: 42, winRate: '59.52', netPnl: '23357.28', profitFactor: '1.84', maxDrawdown: '4210.5', averageWin: '1450', averageLoss: '-820', largestWin: '6200', largestLoss: '-2100', averageRiskReward: '1.9', winningTrades: 25, losingTrades: 17, breakevenTrades: 0, lossRate: '40.48', label: 'Journal', sampleWarning: null, profitFactorNote: null };
const curve = Array.from({ length: 30 }, (_, i) => ({ date: new Date(Date.now() - (30 - i) * 864e5).toISOString().slice(0, 10), cumulativePnl: String(Math.round(i * 780 + Math.sin(i / 3) * 2500)), realizedPnl: String(Math.round(i * 780 + Math.sin(i / 3) * 2500)) }));
const cal = curve.map((c, i) => ({ date: c.date, netPnl: String(Math.round(Math.sin(i * 1.7) * 3000)), tradeCount: 1 + (i % 3) }));
const analytics = { market: 'STOCK', overview: stats, equityCurve: curve, calendar: cal, byStrategy: [{ key: 1, label: 'Breakout', ...stats }], byMarketCondition: [{ key: 'TRENDING', label: 'Trending', ...stats }], behavioral: { hasSufficientData: true, minTradesRequired: 10, totalCompletedTrades: 42, byMotivation: [], byPlanAdherence: [], planAdherenceRate: '71', fullChecklistShare: '64' }, recent: [] };
const users = Array.from({ length: 7 }, (_, i) => ({ id: i + 2, fullName: ['Alice Monthero', 'Rahul Verma', 'Priya Nair', 'Sam Lee', 'Ana Silva', 'Omar Khan', 'Lena Park'][i], email: `user${i + 1}@example.com`, role: 'user', isActive: i !== 3, createdAt: now, lastLoginAt: i % 2 ? now : null }));
export function respond(method, path, role) {
  const p = path.split('?')[0], q = new URLSearchParams(path.split('?')[1] || '');
  const M = {
    '/auth/me': { authenticated: true, user: user(role) }, '/auth/providers': { google: null },
    '/market/status': { stock: { open: false, hours: 'Mon–Fri 09:15–15:30 IST' }, us: { open: true, hours: '' }, crypto: { open: true } },
    '/notifications/unread-count': { unread: 3 }, '/announcements': { items: [] }, '/alerts/unseen': { items: [] }, '/orders': { items: orders, total: 3, page: 1, pageSize: 15 },
    '/dashboard': { accounts: [acct, crypto], recentOrders: orders, recentJournal: [], journalOverview: stats, watchlistCount: 3, recentInstruments: [{ symbol: 'INFY.NS' }] },
    '/portfolio/summary': { accounts: [acct, crypto] }, '/trading/accounts': [{ id: 1, market: 'STOCK', currency: 'INR', initialBalance: '1000000', cash: '988458', realizedPnl: '0', totalFees: '5.77', resetCount: 0, feeRate: '0.0005' }, { id: 2, market: 'CRYPTO', currency: 'USDT', initialBalance: '10000', cash: '10000', realizedPnl: '0', totalFees: '0', resetCount: 0, feeRate: '0.001' }],
    '/portfolio/positions': { items: [position] }, '/market/indices': { items: idx, source: 'yfinance' }, '/market/stocks/movers': { gainers, losers, universe: '30 NSE large-caps', count: 30, source: 'yfinance' },
    '/market/us/movers': { gainers, losers, universe: 'US large-caps', count: 30, source: 'yfinance' }, '/market/crypto/overview': { majors: [], gainers: [], losers: [], criteria: '' },
    '/watchlist': { items: [['RELIANCE.NS', 1154.2, 1.12], ['INFY.NS', 1450.3, 0.89], ['TCS.NS', 3428.6, 0.75]].map(([symbol, price, changePercent]) => ({ symbol, market: 'STOCK', price: String(price), currency: 'INR', changePercent: String(changePercent), change: '1', asOf: now, error: null })) },
    '/market/recent': [], '/alerts': { items: [] }, '/notifications': { items: [], unread: 3 }, '/analytics/journal': analytics, '/journal/trades': { items: [], total: 0, page: 1, pageSize: 50 }, '/journal/strategies': { items: [] },
    '/admin/stats': { users: 128, admins: 2, activeUsers: 121, inactiveUsers: 7, announcements: 5, publishedAnnouncements: 3, draftAnnouncements: 2, recentActivity: [{ id: 1, adminName: 'Admin Root', action: 'user.disable', targetName: 'Sam Lee', detail: 'Demo entry', createdAt: now }, { id: 2, adminName: 'Admin Root', action: 'announcement.publish', targetName: 'Maintenance', detail: '', createdAt: now }] },
    '/admin/users': { items: users }, '/admin/announcements': { items: [{ id: 1, title: 'Scheduled maintenance', message: 'Sunday 02:00 IST', level: 'warning', published: true, createdAt: now, updatedAt: null }] }, '/admin/audit': { items: [] },
  };
  if (p === '/ai/status') return { available: true, model: 'demo-model', provider: 'demo' };
  if (p === '/ai/models') return { available: true, selected: 'demo-model', models: [{ id: 'demo-model', label: 'Demo model', name: 'Demo model' }] };
  if (p === '/ai/preferences') return { model: null, replyLength: 'balanced', useContext: true };
  if (p === '/ai/insights') return { items: [] };
  if (p === '/ai/conversations') return { items: [{ id: 1, title: 'Is INFY trending up?', market: 'STOCK', updatedAt: now }, { id: 2, title: 'Review my risk per trade', market: 'STOCK', updatedAt: now }] };
  if (p.startsWith('/ai/conversations/')) return { id: 1, title: 'Is INFY trending up?', market: 'STOCK', updatedAt: now, messages: [{ id: 1, role: 'user', content: 'Is INFY trending up on the daily chart?', createdAt: now }, { id: 2, role: 'assistant', content: '**Demo reply (fixture text).** The daily structure is sideways: price is oscillating between two levels.\n\n- Support near 1,140\n- Resistance near 1,190\n\nThis is an educational explanation, not advice.', createdAt: now }] };
  if (p.startsWith('/analytics/account')) return analytics;
  if (p.startsWith('/market/quote/')) { const s = decodeURIComponent(p.split('/').pop()); return { symbol: s, market: 'STOCK', price: '1154.2', previousClose: '1183', change: '-28.8', changePercent: '-2.43', high: '1162.5', low: '1138.3', volume: '12400000', currency: 'INR', asOf: now, source: 'yfinance', marketOpen: false, isDelayed: false, note: null }; }
  if (p.startsWith('/market/history/')) return { symbol: decodeURIComponent(p.split('/').pop()), market: 'STOCK', timeframe: q.get('timeframe') || '1D', source: 'demo', note: null, currency: 'INR', candles: candles(7, 1154) };
  if (p.startsWith('/market/analysis/')) return { symbol: 'INFY.NS', trend: { direction: 'SIDEWAYS', description: 'No consistent directional structure over the last 96 candles.' }, pattern: null, patterns: [], candlesUsed: 96, timeframe: '15m' };
  if (p.startsWith('/market/stocks/overview/')) return { symbol: 'INFY.NS', name: 'Infosys Limited', sector: 'IT Services', marketCap: 6.21e12, pe: 32.14 };
  if (p === '/market/search') return { results: [{ symbol: 'INFY.NS', display: 'INFY.NS', name: 'Infosys Limited', market: 'STOCK' }] };
  return M[p] ?? (method === 'GET' ? {} : {});
}
