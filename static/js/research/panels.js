// Research pages: AI-assisted/deterministic report, peers, background, filings & news, risk assessment.
import { api } from './api.js';
import { state, nextToken, isCurrent } from './state.js';
import {
  el, clear, alertBox, loading, metaLine, emptyState, externalLink, table, fmtValue, fmtMoney, fmtPercent, fmtNumber, NA, NM,
} from './util.js';

function needCompany(root) {
  if (state.company) return false;
  clear(root).append(emptyState('Search for a company above to see this page.'));
  return true;
}

// ------------------------------------------------------------------- report
export function renderReport(report) {
  const root = el('article', { class: 'panel', 'data-testid': 'report', 'aria-label': report.title });
  root.append(el('h2', { text: report.title }));
  root.append(el('p', { class: 'source-line' }, [
    `Generated ${new Date(report.generated_at).toLocaleString('en-IN')} · mode: `,
    el('span', { class: 'badge', text: report.mode === 'ai' ? 'AI-narrated' : 'deterministic', 'data-testid': 'report-mode' }),
    report.data_retrieved_at ? ` · data retrieved ${new Date(report.data_retrieved_at).toLocaleString('en-IN')}` : '',
  ]));
  if (report.ai_note) root.append(alertBox('info', report.ai_note, { 'data-testid': 'ai-note' }));
  report.sections.forEach((s) => {
    const sec = el('section', { class: 'report-section' }, [el('h3', { text: s.title })]);
    s.paragraphs.forEach((p) => sec.append(el('p', { text: p })));
    if (s.bullets.length) sec.append(el('ul', {}, s.bullets.map((b) => el('li', { text: b }))));
    root.append(sec);
  });
  return root;
}

export function renderReportPanel(root) {
  clear(root);
  if (!state.company) return;
  const { symbol } = state.company;
  const out = el('div', { 'aria-live': 'polite' });
  const aiBox = el('input', { type: 'checkbox', id: 'use-ai', 'data-testid': 'use-ai' });
  const saveBox = el('input', { type: 'checkbox', id: 'save-report', 'data-testid': 'save-report' });
  const peersInput = el('input', { type: 'text', id: 'report-peers', placeholder: 'Optional peers, e.g. TCS.NS, WIPRO.NS', maxlength: '120', 'aria-label': 'Optional peer symbols' });
  const btn = el('button', { class: 'btn primary', type: 'button', 'data-testid': 'generate-report', text: 'Generate research report' });
  btn.addEventListener('click', async () => {
    const peers = peersInput.value.split(',').map((s) => s.trim()).filter(Boolean).slice(0, 5);
    const token = nextToken('report');
    btn.disabled = true;
    clear(out).append(loading('Building report...'));
    try {
      const report = await api.generateReport(symbol, { use_ai: aiBox.checked, save: saveBox.checked, peers });
      if (!isCurrent('report', token, symbol)) return;
      clear(out);
      if (report.saved_report_id) out.append(alertBox('info', 'Report saved. Find it under Saved Reports.', { 'data-testid': 'report-saved' }));
      out.append(renderReport(report));
    } catch (err) {
      if (isCurrent('report', token, symbol)) clear(out).append(alertBox('error', err.message, { 'data-testid': 'report-error' }));
    } finally { btn.disabled = false; }
  });
  root.append(
    el('h2', { text: 'Research report' }),
    el('p', { class: 'muted', text: 'A structured summary built from calculated figures. It works without any AI key; AI narration is optional and checked against the calculated numbers.' }),
    el('div', { class: 'toolbar' }, [
      btn,
      el('label', {}, [aiBox, ' Use AI narration (if configured)']),
      el('label', {}, [saveBox, ' Save this report']),
      peersInput,
    ]),
    out,
  );
}

// -------------------------------------------------------------------- peers
const peerState = { list: [] };

export async function renderPeers() {
  const root = document.getElementById('peers-root');
  if (needCompany(root)) return;
  const { symbol } = state.company;
  const token = nextToken('peers');
  peerState.list = peerState.symbol === symbol ? peerState.list : [];
  peerState.symbol = symbol;
  clear(root);

  // Peer input and chips are built first so a failed comparison never removes them.
  const input = el('input', { type: 'text', id: 'peer-input', placeholder: 'Add peer ticker, e.g. TCS.NS', maxlength: '24', 'aria-label': 'Peer ticker', 'data-testid': 'peer-input' });
  const add = (sym) => {
    const s = (sym || input.value).trim().toUpperCase();
    if (!s || peerState.list.includes(s) || peerState.list.length >= 5) return;
    peerState.list.push(s);
    renderPeers();
  };
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } });
  root.append(el('div', { class: 'toolbar' }, [
    el('div', { class: 'inline-form' }, [input, el('button', { class: 'btn', type: 'button', text: 'Add peer', 'data-testid': 'add-peer', onclick: () => add() })]),
    ...peerState.list.map((p) => el('button', { class: 'chip', type: 'button', title: 'Remove this peer', text: `${p} ×`, onclick: () => { peerState.list = peerState.list.filter((x) => x !== p); renderPeers(); } })),
  ]));
  const body = el('div');
  root.append(body);
  body.append(loading('Loading comparison...'));
  let data;
  try { data = await api.peers(symbol, peerState.list); }
  catch (err) {
    if (!isCurrent('peers', token, symbol)) return;
    clear(body).append(alertBox('error', `${err.message} Remove a peer above or try again.`, { 'data-testid': 'peers-error' }));
    return;
  }
  if (!isCurrent('peers', token, symbol)) return;
  clear(body);

  if (data.suggestions.length) {
    body.append(el('p', { class: 'muted' }, ['Same-sector companies from the built-in list (not an automatic competitor analysis): ']));
    body.append(el('div', { class: 'chips' }, data.suggestions.slice(0, 6).map((s) => el('button', { class: 'chip', type: 'button', text: s.name || s.symbol, title: s.symbol, onclick: () => add(s.symbol) }))));
  }
  const cols = data.columns;
  const rows = data.companies.map((c) => {
    if (c.error) return [el('td', { text: c.symbol }), el('td', { colspan: String(cols.length + 1), class: 'na', text: c.error })];
    return [
      el('td', { text: `${c.name || c.symbol}${c.is_target ? ' (selected)' : ''}` }),
      el('td', { text: c.fiscal_period || NA }),
      ...cols.map((col) => {
        const v = c[col.key];
        const st = c.statuses && c.statuses[col.key];
        const text = v === null || v === undefined ? (st === 'not_meaningful' || (c.is_financial && ['roce', 'debt_to_equity'].includes(col.key)) ? NM : NA) : fmtValue(v, col.unit, c.currency);
        return el('td', { text, class: text === NA ? 'na' : '' });
      }),
    ];
  });
  body.append(table(['Company', 'Fiscal period', ...cols.map((c) => c.label)], rows));
  body.append(el('h2', { text: 'Why comparisons can mislead' }));
  body.append(el('ul', { 'data-testid': 'peer-caveats' }, data.caveats.map((c) => el('li', { text: c }))));
}

// --------------------------------------------------------------- background
export async function renderBackground() {
  const root = document.getElementById('background-root');
  if (needCompany(root)) return;
  const { symbol } = state.company;
  const token = nextToken('background');
  clear(root).append(loading('Loading background...'));
  let d;
  try { d = await api.background(symbol); }
  catch (err) { if (isCurrent('background', token, symbol)) clear(root).append(alertBox('error', err.message)); return; }
  if (!isCurrent('background', token, symbol)) return;
  clear(root);
  const b = d.business;
  root.append(el('div', { class: 'panel' }, [
    el('h2', { text: b.name || symbol }),
    el('p', { text: b.summary || 'No business description was provided by the data provider.' }),
    el('p', { class: 'muted' }, [`Sector: ${b.sector || NA} · Industry: ${b.industry || NA} · Country: ${b.country || NA} · Employees: ${b.employees ? fmtNumber(b.employees, 0) : NA} · Website: `,
      b.website ? externalLink(b.website, b.website) : NA]),
  ]));
  root.append(el('h2', { text: 'Management (as listed by the provider)' }));
  root.append(d.management.length ? table(['Name', 'Title'], d.management.map((m) => [m.name, m.title || NA])) : emptyState('No management details were provided by the data provider.'));
  root.append(el('h2', { text: 'Ownership (provider aggregates)' }));
  const o = d.ownership;
  root.append(el('div', { class: 'panel' }, [
    el('p', { text: `Insiders: ${o.insiders_percent === null ? NA : fmtPercent(o.insiders_percent)} · Institutions: ${o.institutions_percent === null ? NA : fmtPercent(o.institutions_percent)}` }),
    el('p', { class: 'muted', text: o.note }),
  ]));
  root.append(el('h2', { text: 'Not retrieved by this module' }));
  root.append(alertBox('warn', 'The items below could not be retrieved. Nothing has been estimated; use the listed official source.'));
  root.append(table(['Item', 'Where to look'], d.not_retrieved.map((n) => [n.item, n.where_to_look])));
  root.append(metaLine(d.meta));
}

// ------------------------------------------------------------------ filings
function linkCard(item) {
  return el('div', { class: 'link-card', 'data-testid': 'filing-item' }, [
    el('div', { class: 't' }, [item.url ? externalLink(item.url, item.title) : item.title]),
    el('div', { class: 'm', text: [item.doc_type, item.publisher, item.date].filter(Boolean).join(' · ') }),
    item.description ? el('div', { text: item.description }) : null,
  ]);
}

export async function renderFilings() {
  const root = document.getElementById('filings-root');
  if (needCompany(root)) return;
  const { symbol } = state.company;
  const token = nextToken('filings');
  clear(root).append(loading('Loading sources...'));
  let d;
  try { d = await api.filings(symbol); }
  catch (err) { if (isCurrent('filings', token, symbol)) clear(root).append(alertBox('error', err.message)); return; }
  if (!isCurrent('filings', token, symbol)) return;
  clear(root);
  root.append(alertBox('info', 'This module does not retrieve annual reports or exchange filings automatically. The official source links below are starting points; search for the company on each site.', { 'data-testid': 'filings-note' }));
  root.append(el('h2', { text: 'Official sources' }));
  d.official_sources.forEach((s) => root.append(linkCard(s)));
  root.append(el('h2', { text: 'Corporate actions recorded by the provider' }));
  if (d.corporate_actions.length) d.corporate_actions.forEach((a) => root.append(linkCard(a)));
  else root.append(emptyState('No dividends or splits were recorded by the provider.'));
  root.append(el('h2', { text: 'News headlines' }));
  if (d.news.length) d.news.forEach((n) => root.append(linkCard(n)));
  else root.append(emptyState('No news headlines were returned by the provider.'));
  root.append(el('h2', { text: 'Limitations' }));
  root.append(el('ul', {}, d.limitations.map((l) => el('li', { text: l }))));
}

// -------------------------------------------------------------------- risks
const STATUS_TEXT = { flagged: 'Flagged', not_flagged: 'Not flagged', not_assessed: 'Not assessed' };

export async function renderRisks() {
  const root = document.getElementById('risks-root');
  if (needCompany(root)) return;
  const { symbol, financialCurrency, currency } = state.company;
  const token = nextToken('risks');
  clear(root).append(loading('Assessing risk indicators...'));
  let d;
  try { d = await api.risks(symbol); }
  catch (err) { if (isCurrent('risks', token, symbol)) clear(root).append(alertBox('error', err.message, { 'data-testid': 'risks-error' })); return; }
  if (!isCurrent('risks', token, symbol)) return;
  clear(root);
  root.append(alertBox('warn', d.disclaimer, { 'data-testid': 'risk-disclaimer' }));
  root.append(el('p', { class: 'source-line', text: d.methodology_note }));
  root.append(el('p', {}, [`Flagged: ${d.summary.flagged} · Not flagged: ${d.summary.not_flagged} · Not assessed: ${d.summary.not_assessed}. ${d.summary.note}`]));
  const cats = [...new Set(d.indicators.map((i) => i.category))];
  cats.forEach((cat) => {
    root.append(el('h2', { text: cat }));
    d.indicators.filter((i) => i.category === cat).forEach((i) => {
      const details = el('details', { class: 'risk', 'data-testid': `risk-${i.id}` });
      details.append(el('summary', {}, [
        el('span', { class: 'metric-name', text: i.title }),
        el('span', { class: `badge ${i.status}`, text: STATUS_TEXT[i.status] }),
        i.severity ? el('span', { class: `badge sev-${i.severity}`, text: `severity: ${i.severity}` }) : null,
      ]));
      const body = el('dl', { class: 'detail-body' });
      const add = (k, v) => body.append(el('dt', { text: k }), el('dd', { text: v }));
      add('Explanation', i.explanation);
      add('Rule', i.rule);
      add('Reporting period', i.period || NA);
      add('Source', i.source);
      if (i.evidence.length) add('Supporting metrics', i.evidence.map((e) => `${e.label}: ${e.value === null ? NA : fmtValue(e.value, e.unit, financialCurrency || currency)}${e.period ? ` (${e.period})` : ''}`).join('; '));
      if (i.status === 'not_assessed') add('Note', 'Not assessed does not mean no risk - it means this module could not check it.');
      details.append(body);
      root.append(details);
    });
  });
  root.append(metaLine(d.meta));
}
