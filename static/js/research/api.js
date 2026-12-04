// Adapter: the research pages keep the module's API surface, but talk to TradeLens' authenticated client.
// The browser only ever calls this app's own backend (never Yahoo Finance directly).
import { api as core, qstr } from '../api.js';

const enc = encodeURIComponent;
const c = (sym) => `/research/${enc(sym)}`;

export const api = {
  search: (q, signal) => core.get(`/research/search${qstr({ q })}`, { signal }),
  overview: (sym) => core.get(`${c(sym)}/overview`),
  background: (sym) => core.get(`${c(sym)}/background`),
  financials: (sym, period) => core.get(`${c(sym)}/financials?period=${period}`),
  ratios: (sym, period) => core.get(`${c(sym)}/ratios?period=${period}`),
  history: (sym, range) => core.get(`${c(sym)}/history?range=${range}`),
  peers: (sym, peers) => core.get(`${c(sym)}/peers${qstr({ peers: peers.join(',') })}`),
  filings: (sym) => core.get(`${c(sym)}/filings`),
  risks: (sym) => core.get(`${c(sym)}/risks`),
  generateReport: (sym, body) => core.post(`${c(sym)}/report`, body),
  // Shared with the rest of TradeLens: ONE watchlist and ONE recently-viewed list for the whole app.
  addWatchlist: (item) => core.post('/watchlist', { symbol: item.symbol, market: 'STOCK', name: item.name }),
  recent: async () => (await core.get('/market/recent', { silent: true })).filter((r) => r.market === 'STOCK' && !r.symbol.startsWith('^')),
  reports: () => core.get('/research/reports'),
  report: (id) => core.get(`/research/reports/${id}`),
  deleteReport: (id) => core.del(`/research/reports/${id}`),
};
