// Company Research workspace for TradeLens: routes, company search, tab switching.
//   #/research                       search + recently viewed
//   #/research/RELIANCE.NS           overview + report
//   #/research/RELIANCE.NS/risks     a specific tab (refresh/bookmark safe)
//   #/reports                        saved reports (private to the user)
import { api } from './api.js';
import { state, onCompanyChange, setCompany, resetResearchState } from './state.js';
import { loadCompany, refreshRecent } from './company.js';
import { renderStatements, renderAnalysis } from './financials.js';
import { renderHistory, destroyHistory } from './history.js';
import { renderPeers, renderBackground, renderFilings, renderRisks } from './panels.js';
import { renderSavedReports } from './saved.js';
import { disposeCharts } from './charts.js';
import { el, clear, debounce } from './util.js';
import { go } from '../router.js';
import { marketRoutes } from '../market-context.js';

const TABS = [
  ['research', 'Overview & report'], ['statements', 'Statements'], ['analysis', 'Analysis'], ['history', 'Price history'],
  ['peers', 'Peers'], ['background', 'Background'], ['filings', 'Filings & news'], ['risks', 'Risks'],
];
const ROOT = { statements: 'statements-root', analysis: 'analysis-root', history: 'history-root', peers: 'peers-root', background: 'background-root', filings: 'filings-root', risks: 'risks-root' };
const RENDER = { research: () => {}, statements: renderStatements, analysis: renderAnalysis, history: renderHistory, peers: renderPeers, background: renderBackground, filings: renderFilings, risks: renderRisks };

const hashFor = (symbol, tab) => `#/india/research${symbol ? '/' + encodeURIComponent(symbol) : ''}${symbol && tab && tab !== 'research' ? '/' + tab : ''}`;

export function researchView({ el: host, params }) {
  resetResearchState();
  let current = TABS.some(([id]) => id === params.tab) ? params.tab : 'research';
  host.innerHTML = '';
  const root = el('div', { class: 'rs' });
  host.append(root);

  root.append(el('div', { class: 'page-head' }, [el('div', {}, [
    el('h1', { text: 'Company Research' }),
    el('p', { class: 'muted', id: 'coverage-note', text: 'Search by company name or ticker (NSE/BSE). Press Enter to open the typed symbol directly. Research and education only — not advice, and no orders are placed here.' }),
  ]), el('a', { class: 'btn btn-ghost btn-sm', href: '#/india/reports', text: 'Saved Reports', 'data-testid': 'to-reports' })]));
  root.append(el('div', { class: 'rs-search' }, [
    el('div', { class: 'search-box' }, [
      el('input', { id: 'search-input', type: 'search', role: 'combobox', 'aria-expanded': 'false', 'aria-controls': 'search-results', 'aria-autocomplete': 'list', placeholder: 'Search a company, e.g. Reliance, TCS, HDFC Bank…', autocomplete: 'off', 'aria-label': 'Search companies', 'data-testid': 'search-input' }),
      el('span', { id: 'search-spinner', class: 'spinner', hidden: true, role: 'status', 'aria-label': 'Searching' }),
      el('ul', { id: 'search-results', role: 'listbox', hidden: true, 'data-testid': 'search-results' }),
    ]),
    el('div', { id: 'current-company', class: 'muted', 'data-testid': 'current-company' }),
  ]));
  root.append(el('div', { id: 'recent', class: 'chips', 'aria-label': 'Recently viewed companies' }));

  const tabBar = el('div', { class: 'rs-tabs', role: 'tablist', 'aria-label': 'Research sections', hidden: true });
  TABS.forEach(([id, label]) => tabBar.append(el('button', { class: 'rs-tab', type: 'button', role: 'tab', 'data-tab-id': id, 'data-testid': `tab-${id}`, text: label, onclick: () => showTab(id) })));
  root.append(tabBar);

  const panes = {};
  TABS.forEach(([id]) => {
    const pane = el('section', { class: 'rs-pane', 'data-page': id, hidden: id !== current }, id === 'research'
      ? [el('div', { id: 'overview', 'data-testid': 'overview' }), el('div', { id: 'report-panel' })]
      : [el('div', { id: ROOT[id] })]);
    panes[id] = pane; root.append(pane);
  });

  function showTab(id) {
    current = id;
    TABS.forEach(([t]) => { panes[t].hidden = t !== id; });
    tabBar.querySelectorAll('.rs-tab').forEach((b) => { const on = b.dataset.tabId === id; b.setAttribute('aria-selected', String(on)); b.classList.toggle('active', on); });
    if (id !== 'history') destroyHistory();
    if (id !== 'analysis') disposeCharts(document.getElementById('analysis-root'));
    if (state.company) history.replaceState(null, '', hashFor(state.company.symbol, id)); // refresh-safe, no re-render
    RENDER[id]();
  }

  // ------------------------------------------------------------------ search
  const input = root.querySelector('#search-input'); const list = root.querySelector('#search-results'); const spinner = root.querySelector('#search-spinner');
  let results = []; let active = -1; let seq = 0; let controller = null;
  const closeList = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; input.removeAttribute('aria-activedescendant'); };
  const openList = () => { list.hidden = false; input.setAttribute('aria-expanded', 'true'); };
  const setActive = (i) => { active = i; [...list.children].forEach((li, idx) => li.setAttribute('aria-selected', String(idx === i))); const li = list.children[i]; if (li) { input.setAttribute('aria-activedescendant', li.id); li.scrollIntoView({ block: 'nearest' }); } else input.removeAttribute('aria-activedescendant'); };
  const openCompany = (symbol) => { loadCompany(symbol); };
  const choose = (r) => { closeList(); input.value = ''; openCompany(r.symbol); };
  const message = (text, testid) => { clear(list).append(el('li', { class: 'message', role: 'option', 'aria-disabled': 'true', text, 'data-testid': testid })); openList(); };

  async function runSearch(q) {
    const mine = ++seq;
    if (controller) controller.abort();
    controller = new AbortController();
    spinner.hidden = false;
    try {
      const data = await api.search(q, controller.signal);
      if (mine !== seq) return;
      results = data.results;
      root.querySelector('#coverage-note').textContent = data.coverage;
      if (!results.length) message(`No companies found for "${q}". Try the ticker (e.g. TCS) or the full symbol (e.g. TCS.NS). Coverage is limited.`, 'no-results');
      else {
        clear(list);
        results.forEach((r, i) => list.append(el('li', { id: `sr-${i}`, role: 'option', 'aria-selected': 'false', 'data-testid': 'search-result', 'data-symbol': r.symbol,
          onmousedown: (e) => { e.preventDefault(); choose(r); } }, [
          el('span', {}, [el('span', { text: r.name }), ' ', el('span', { class: 'sym', text: r.symbol })]),
          el('span', { class: 'meta', text: [r.exchange, r.sector].filter(Boolean).join(' · ') }),
        ])));
        if (data.provider_notice) list.append(el('li', { class: 'message', text: data.provider_notice }));
        openList(); setActive(-1);
      }
    } catch (err) {
      if (err.name === 'AbortError' || mine !== seq) return;
      results = []; message(err.message);
    } finally { if (mine === seq) spinner.hidden = true; }
  }
  const debounced = debounce((q) => runSearch(q), 300);
  input.addEventListener('input', () => {
    const q = input.value.trim();
    if (q.length < 1) { seq++; if (controller) controller.abort(); spinner.hidden = true; closeList(); return; }
    debounced(q);
  });
  input.addEventListener('keydown', (e) => {
    const count = list.hidden ? 0 : results.length;
    if (e.key === 'ArrowDown' && count) { e.preventDefault(); setActive((active + 1) % count); }
    else if (e.key === 'ArrowUp' && count) { e.preventDefault(); setActive((active - 1 + count) % count); }
    else if (e.key === 'Escape') closeList();
    else if (e.key === 'Enter') {
      e.preventDefault();
      if (active >= 0 && results[active]) choose(results[active]);
      else if (input.value.trim()) { const sym = input.value.trim(); closeList(); input.value = ''; seq++; openCompany(sym); }
    }
  });
  input.addEventListener('blur', () => setTimeout(closeList, 120));
  input.addEventListener('focus', () => { if (results.length && input.value.trim()) openList(); });

  // ------------------------------------------------------------------ wiring
  const label = root.querySelector('#current-company');
  onCompanyChange((c) => {
    clear(label);
    tabBar.hidden = !c;
    if (c) {
      label.append('Selected: ', el('strong', { text: c.name }), ` (${c.symbol})`);
      history.replaceState(null, '', hashFor(c.symbol, current));  // canonical symbol in the URL
      if (current !== 'research') RENDER[current]();
    }
  });
  showTab(current);
  refreshRecent();
  if (params.symbol) loadCompany(params.symbol);
  else if (current !== 'research') showTab('research');

  return () => { resetResearchState(); destroyHistory(); disposeCharts(); };
}

export function reportsView({ el: host }) {
  host.innerHTML = '';
  const root = el('div', { class: 'rs' }, [
    el('div', { class: 'page-head' }, [el('div', {}, [el('h1', { text: 'Saved Reports' }), el('p', { class: 'muted', text: 'Research reports you saved. They are private to your account.' })]), el('a', { class: 'btn btn-ghost btn-sm', href: '#/india/research', text: '← Company Research' })]),
    el('div', { id: 'reports-root' }),
  ]);
  host.append(root);
  renderSavedReports(root.querySelector('#reports-root'), (sym) => go('/india/research/' + encodeURIComponent(sym)));
}

export function registerResearchRoutes(route) {
  // Company research covers Indian listed companies only, so it lives in the Indian Market section.
  marketRoutes(route, '/research/:symbol?/:tab?', { title: 'Company Research', view: researchView }, { markets: ['STOCK'] });
  marketRoutes(route, '/reports', { title: 'Saved Reports', view: reportsView }, { markets: ['STOCK'] });
}
