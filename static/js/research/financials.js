// Financial Statements (3 tabs, annual/quarterly, YoY, CSV) and Financial Analysis (ratios + growth charts).
import { api } from './api.js';
import { state, nextToken, isCurrent } from './state.js';
import { createSeriesChart, disposeCharts } from './charts.js';
import {
  el, clear, alertBox, loading, metaLine, emptyState, downloadCsv, fmtScaled, fmtNumber, fmtPercent, fmtValue,
  statementScale, NA, NM,
} from './util.js';

const TABS = [['income', 'Income statement'], ['balance', 'Balance sheet'], ['cashflow', 'Cash flow']];
const view = { statements: { tab: 'income', period: 'annual', yoy: false }, analysis: { period: 'annual' } };

function needCompany(root) {
  if (state.company) return false;
  clear(root).append(emptyState('Search for a company above to see this page.'));
  return true;
}

function segmented(label, options, current, onPick, testid) {
  const wrap = el('div', { class: 'segmented', role: 'group', 'aria-label': label, 'data-testid': testid });
  options.forEach(([value, text]) => wrap.append(el('button', { type: 'button', 'aria-pressed': String(value === current), text, dataset: { value },
    onclick: () => onPick(value) })));
  return wrap;
}

// ---------------------------------------------------------------- statements
// The toolbar (tabs, Annual/Quarterly, YoY, export) lives outside the data area, so it stays
// usable while loading and after an error or an empty result - the user can always switch back.
let stmtData = null;

export async function renderStatements() {
  const root = document.getElementById('statements-root');
  if (needCompany(root)) return;
  const { symbol } = state.company;
  const token = nextToken('statements');
  const v = view.statements;
  stmtData = null;
  clear(root);
  const bar = el('div', { class: 'toolbar' });
  const body = el('div', { 'data-testid': 'statements-body' });
  root.append(bar, body);

  const drawBar = () => {
    clear(bar).append(
      el('div', { class: 'segmented', role: 'tablist', 'aria-label': 'Statement', 'data-testid': 'statement-tabs' },
        TABS.map(([id, text]) => el('button', { type: 'button', role: 'tab', id: `tab-${id}`, 'aria-selected': String(v.tab === id), 'aria-controls': 'statement-panel',
          text, dataset: { tab: id }, onclick: () => { v.tab = id; drawBar(); if (stmtData) draw(body, stmtData); } }))),
      segmented('Period', [['annual', 'Annual'], ['quarterly', 'Quarterly']], v.period, (p) => { v.period = p; renderStatements(); }, 'period-select'),
      el('label', {}, [el('input', { type: 'checkbox', checked: v.yoy || undefined, 'data-testid': 'yoy-toggle', onchange: (e) => { v.yoy = e.target.checked; if (stmtData) draw(body, stmtData); } }), ' Show year-over-year change']),
      el('button', { class: 'btn', type: 'button', text: 'Export CSV', 'data-testid': 'export-csv', disabled: !stmtData || undefined, onclick: () => stmtData && exportCsv(stmtData) }),
    );
  };
  drawBar();
  body.append(loading('Loading financial statements...'));
  try {
    stmtData = await api.financials(symbol, v.period);
  } catch (err) {
    if (!isCurrent('statements', token, symbol)) return;
    clear(body).append(alertBox('error', `${err.message} You can switch the period or try again.`, { 'data-testid': 'statements-error' }),
      el('button', { class: 'btn', type: 'button', text: 'Try again', onclick: () => renderStatements() }));
    return;
  }
  if (!isCurrent('statements', token, symbol)) return;
  drawBar();
  draw(body, stmtData);
}

function draw(body, data) {
  const v = view.statements;
  clear(body);
  const scale = statementScale(data.currency);
  body.append(el('p', { class: 'source-line' }, [`Amounts in ${scale.label}; EPS per share. ${data.units_note}`]));
  if (data.availability !== 'complete') body.append(alertBox('warn', `Statements are incomplete for this company/period (${data.period}). Missing items are left blank, not estimated. Use the Annual / Quarterly buttons above to switch.`, { 'data-testid': 'statements-partial' }));
  data.notes.forEach((n) => body.append(alertBox('info', n)));

  const table = data[v.tab];
  const panel = el('div', { id: 'statement-panel', role: 'tabpanel', 'aria-labelledby': `tab-${v.tab}`, tabindex: '0', 'data-testid': 'statement-panel' });
  if (!table.rows.length) {
    panel.append(emptyState('The data provider returned no figures for this statement and period.'));
  } else {
    const periods = [...table.periods].map((p, i) => ({ p, i })).reverse(); // newest first
    const head = el('tr', {}, [el('th', { scope: 'col', text: 'Line item' }), ...periods.map(({ p }) => el('th', { scope: 'col', text: p }))]);
    const rowsOut = [];
    table.rows.forEach((r) => {
      const fmt = (x) => (x === null || x === undefined ? NA : r.unit === 'percent' ? fmtPercent(x) : r.unit === 'per_share' ? fmtNumber(x, 2) : fmtScaled(x, data.currency));
      const label = el('td', { title: r.formula || '' }, [r.label, r.kind !== 'reported' ? el('span', { class: 'badge', style: 'margin-left:6px', text: r.kind === 'derived' ? 'derived' : 'partly derived', title: r.formula || '' }) : null]);
      rowsOut.push(el('tr', { class: r.kind !== 'reported' ? 'derived' : '' }, [label, ...periods.map(({ i }) => el('td', { text: fmt(r.values[i]), class: r.values[i] === null ? 'na' : '' }))]));
      if (v.yoy && r.yoy) rowsOut.push(el('tr', { class: 'yoy' }, [el('td', { text: `${r.label} - change vs ${data.period === 'quarterly' ? 'year-ago quarter' : 'prior year'}` }),
        ...periods.map(({ i }) => el('td', { text: r.yoy[i] === null || r.yoy[i] === undefined ? NM : fmtPercent(r.yoy[i]) }))]));
    });
    panel.append(el('div', { class: 'table-wrap' }, el('table', { 'data-testid': 'statement-table' }, [el('thead', {}, head), el('tbody', {}, rowsOut)])));
    panel.append(el('p', { class: 'source-line', text: 'N/M = not meaningful (earlier period zero/negative). n/a = not provided by the source. Derived rows show their formula on hover.' }));
  }
  body.append(panel);
  body.append(el('p', { class: 'source-line', text: data.basis_note }));
  body.append(metaLine(data.meta));
}

// CSV mirrors the on-screen table: same scale (INR crore / millions), newest period first, a Unit column
// and a short details block on top. Plain numbers (no thousands separators) so Excel keeps them numeric.
const round = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x) ? '' : Number(x.toFixed(d)));
function exportCsv(data) {
  const v = view.statements, t = data[v.tab], scale = statementScale(data.currency);
  const tabLabel = (TABS.find(([id]) => id === v.tab) || [, v.tab])[1];
  const company = state.company?.name || data.symbol;
  const idx = t.periods.map((p, i) => i).reverse().filter((i) => t.rows.some((r) => r.values[i] !== null && r.values[i] !== undefined)); // newest first, skip periods with no data
  const unitOf = (r) => (r.unit === 'percent' ? '%' : r.unit === 'per_share' ? `${data.currency || ''} per share`.trim() : scale.label.replace(/ \(.*\)$/, ''));
  const val = (r, x) => (r.unit === 'percent' ? round(x * 100) : r.unit === 'per_share' ? round(x) : round(x / scale.div));
  const rows = [
    [`${company} - ${tabLabel} (${v.period === 'quarterly' ? 'Quarterly' : 'Annual'})`],
    ['Symbol', data.symbol], ['Reporting currency', data.currency || ''], ['Amounts in', scale.label.replace(/ \(.*\)$/, '')],
    ['Source', data.meta.source], ['Retrieved', data.meta.retrieved_at],
    [],
    ['Line item', 'Unit', ...idx.map((i) => t.periods[i])],
  ];
  t.rows.forEach((r) => {
    rows.push([r.kind === 'reported' ? r.label : `${r.label} (derived)`, unitOf(r), ...idx.map((i) => (r.values[i] === null || r.values[i] === undefined ? '' : val(r, r.values[i])))]);
    if (v.yoy && r.yoy) rows.push([`${r.label} - change vs ${data.period === 'quarterly' ? 'year-ago quarter' : 'prior year'}`, '%', ...idx.map((i) => (r.yoy[i] === null || r.yoy[i] === undefined ? '' : round(r.yoy[i] * 100)))]);
  });
  rows.push([], ['Notes: blank = not provided by the source (or not meaningful for year-over-year change). Derived rows are calculated from reported figures.']);
  downloadCsv(`${data.symbol}_${v.tab}_${data.period}.csv`, rows);
}

// ------------------------------------------------------------------ analysis
export async function renderAnalysis() {
  const root = document.getElementById('analysis-root');
  disposeCharts(root);
  if (needCompany(root)) return;
  const { symbol } = state.company;
  const token = nextToken('analysis');
  clear(root);
  // Period buttons sit outside the data area so they survive loading, errors and empty results.
  const bar = el('div', { class: 'toolbar' }, [
    segmented('Period', [['annual', 'Annual'], ['quarterly', 'Quarterly']], view.analysis.period, (p) => { view.analysis.period = p; renderAnalysis(); }, 'analysis-period'),
  ]);
  const body = el('div');
  root.append(bar, body);
  body.append(loading('Calculating ratios...'));
  let data;
  try { data = await api.ratios(symbol, view.analysis.period); }
  catch (err) {
    if (!isCurrent('analysis', token, symbol)) return;
    clear(body).append(alertBox('error', `${err.message} You can switch the period or try again.`, { 'data-testid': 'analysis-error' }),
      el('button', { class: 'btn', type: 'button', text: 'Try again', onclick: () => renderAnalysis() }));
    return;
  }
  if (!isCurrent('analysis', token, symbol)) return;
  clear(body);
  data.notes.forEach((n) => body.append(alertBox('info', n)));
  body.append(el('h2', { text: 'Ratios and what they mean' }));
  const currency = (state.company && state.company.financialCurrency) || (state.company && state.company.currency);
  const cats = [...new Set(data.metrics.map((m) => m.category))];
  cats.forEach((cat) => {
    body.append(el('h3', { text: cat }));
    data.metrics.filter((m) => m.category === cat).forEach((m) => body.append(metricDetail(m, currency)));
  });
  body.append(el('h2', { text: 'Growth and profitability trends' }));
  const grid = el('div', { class: 'grid cols-2', 'data-testid': 'analysis-charts' });
  body.append(grid);
  data.analysis.series.forEach((s) => {
    const card = el('div', { class: 'card chart-card' }, [el('h3', { text: s.label })]);
    grid.append(card);
    if (s.points.length < 2) {
      card.append(el('div', { class: 'muted', text: s.points.length ? 'Only one period available - no trend to chart.' : 'No data available for this series.' }));
    } else {
      const box = el('div', { class: 'chart-box small' });
      card.append(box);
      try { createSeriesChart(box, s.points, s.unit, currency); } catch (e) { box.append(alertBox('error', 'Chart could not be drawn.')); }
    }
    card.append(el('p', { class: 'period-note', text: s.period_note }));
  });
  body.append(metaLine(data.meta));
}

function metricDetail(m, currency) {
  const shown = m.status === 'ok' ? fmtValue(m.value, m.unit, currency) : m.status === 'not_meaningful' ? NM : NA;
  const details = el('details', { class: 'metric-detail', 'data-testid': `metric-${m.key}` });
  details.append(el('summary', {}, [
    el('span', { class: 'metric-name', text: m.name }),
    el('span', { class: 'metric-value', text: shown, 'data-testid': 'metric-value' }),
    m.period ? el('span', { class: 'badge', text: m.period }) : null,
  ]));
  const body = el('dl', { class: 'detail-body' });
  const add = (k, v) => { body.append(el('dt', { text: k }), el('dd', { text: v })); };
  if (m.status !== 'ok') add(m.status === 'not_meaningful' ? 'Why N/M' : 'Why unavailable', m.reason || 'Required inputs not provided by the source.');
  add('Formula', m.formula);
  add('What it means', m.explanation);
  add('Limitations', m.limitations);
  if (m.trend && m.trend.length) {
    add('Historical trend', m.trend.map((t) => `${t.period}: ${fmtValue(t.value, m.unit, currency)}`).join('   |   '));
  } else {
    add('Historical trend', 'Not available for this metric.');
  }
  details.append(body);
  return details;
}
