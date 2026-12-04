// Small shared state + request-token helper (protects against stale API responses).
export const state = { company: null, tokens: {} };
const listeners = new Set();

export function onCompanyChange(fn) { listeners.add(fn); }

export function setCompany(company) {
  state.company = company; // {symbol, name, exchange, currency, isFinancial}
  listeners.forEach((fn) => fn(company));
}

export function nextToken(key) {
  state.tokens[key] = (state.tokens[key] || 0) + 1;
  return state.tokens[key];
}

export function isCurrent(key, token, symbol) {
  if (state.tokens[key] !== token) return false;
  return symbol === undefined || (state.company && state.company.symbol === symbol);
}

/** The workspace is rebuilt on every visit: drop listeners and the selected company so nothing leaks between visits. */
export function resetResearchState() { listeners.clear(); state.company = null; state.tokens = {}; }
