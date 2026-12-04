// Historical Performance page: Lightweight Charts price chart with range selector.
import { api } from './api.js';
import { state, nextToken, isCurrent } from './state.js';
import { createPriceChart, disposeCharts } from './charts.js';
import { el, clear, alertBox, loading, metaLine, emptyState } from './util.js';

const RANGES = [['1m', '1M'], ['3m', '3M'], ['6m', '6M'], ['1y', '1Y'], ['3y', '3Y'], ['5y', '5Y']];
const view = { range: '1y', type: 'candles' };
let chartHandle = null;

export async function renderHistory() {
  const root = document.getElementById('history-root');
  if (chartHandle) { chartHandle.destroy(); chartHandle = null; }
  disposeCharts(root);
  if (!state.company) { clear(root).append(emptyState('Search for a company above to see this page.')); return; }
  const { symbol } = state.company;
  const token = nextToken('history');
  clear(root);
  // Range and chart-type buttons are built first and stay clickable if loading fails.
  const bar = el('div', { class: 'toolbar' });
  const body = el('div');
  root.append(bar, body);
  const drawBar = (avail) => {
    clear(bar).append(
      el('div', { class: 'segmented', role: 'group', 'aria-label': 'Range', 'data-testid': 'range-select' },
        RANGES.map(([id, text]) => el('button', { type: 'button', text, 'aria-pressed': String(view.range === id),
          disabled: (avail && !avail[id]) || undefined, title: avail && !avail[id] ? 'Not enough price history for this range' : '',
          dataset: { range: id }, onclick: () => { view.range = id; renderHistory(); } }))),
      el('div', { class: 'segmented', role: 'group', 'aria-label': 'Chart type' }, [['candles', 'Candles'], ['line', 'Line']].map(([id, text]) =>
        el('button', { type: 'button', text, 'aria-pressed': String(view.type === id), onclick: () => { view.type = id; renderHistory(); } }))),
    );
  };
  drawBar(null);
  body.append(loading('Loading price history...'));
  let data;
  try { data = await api.history(symbol, view.range); }
  catch (err) {
    if (!isCurrent('history', token, symbol)) return;
    clear(body).append(alertBox('error', `${err.message} You can pick another range or try again.`, { 'data-testid': 'history-error' }),
      el('button', { class: 'btn', type: 'button', text: 'Try again', onclick: () => renderHistory() }));
    return;
  }
  if (!isCurrent('history', token, symbol)) return;
  drawBar(data.available_ranges);
  clear(body);
  data.notes.forEach((n) => body.append(alertBox('warn', n, { 'data-testid': 'history-note' })));
  const box = el('div', { class: 'chart-box', 'data-testid': 'price-chart', role: 'img', 'aria-label': `Price chart for ${state.company.name}, ${view.range}` });
  body.append(box);
  if (!data.bars.length) {
    box.append(el('div', { class: 'chart-overlay', text: 'No price data available.' }));
  } else {
    try { chartHandle = createPriceChart(box, data.bars, view.type, data.currency || ''); box.dataset.rendered = 'true'; }
    catch (e) { box.append(el('div', { class: 'chart-overlay', text: 'The chart could not be drawn.' })); }
  }
  body.append(el('p', { class: 'source-line', text: `Daily bars, unadjusted for dividends, ${data.bars.length} trading days shown. First available date: ${data.first_available_date || 'n/a'}. Prices are in ${data.currency || 'the listing currency'}.` }));
  body.append(metaLine(data.meta));
}

export function destroyHistory() {
  if (chartHandle) { chartHandle.destroy(); chartHandle = null; }
}
