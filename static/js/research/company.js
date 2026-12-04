// Company Research home: load a company, render its overview dashboard, recently viewed chips.
import { api } from './api.js';
import { logoNode } from '../logos.js';
import { state, setCompany, nextToken, isCurrent } from './state.js';
import { renderReportPanel } from './panels.js';
import {
  el, clear, alertBox, loading, metaLine, externalLink, fmtMoney, fmtPrice, fmtNumber, fmtPctPoints, fmtPercent,
  NA, signClass,
} from './util.js';

const overviewBox = () => document.getElementById('overview');

export async function loadCompany(raw) {
  const box = overviewBox();
  const token = nextToken('overview');
  clear(box).append(loading('Loading company overview...'));
  clear(document.getElementById('report-panel'));
  let data;
  try {
    data = await api.overview(raw);
  } catch (err) {
    if (!isCurrent('overview', token)) return;
    setCompany(null);
    clear(box).append(alertBox('error', err.message, { 'data-testid': 'overview-error' }));
    return;
  }
  if (!isCurrent('overview', token)) return; // a newer selection superseded this one
  setCompany({ symbol: data.symbol, name: data.name || data.symbol, exchange: data.exchange, currency: data.currency,
               financialCurrency: data.financial_currency, isFinancial: data.is_financial_company });
  clear(box).append(renderOverview(data));
  renderReportPanel(document.getElementById('report-panel'));
  refreshRecent();
}

function metric(label, value, sub, cls = '') {
  return el('div', { class: 'metric' }, [
    el('div', { class: 'label', text: label }),
    el('div', { class: `value ${cls}`, text: value }),
    sub ? el('div', { class: 'sub', text: sub }) : null,
  ]);
}

export function renderOverview(d) {
  const root = el('div', { 'data-testid': 'overview-loaded' });
  const watchStatus = el('span', { class: 'muted', role: 'status', 'data-testid': 'watch-status' });
  const watchBtn = el('button', { class: 'btn', type: 'button', 'data-testid': 'add-watchlist', text: 'Add to watchlist', onclick: async () => {
    watchBtn.disabled = true;
    try {
      await api.addWatchlist({ symbol: d.symbol, name: d.name, exchange: d.exchange });
      watchStatus.textContent = 'Added to your TradeLens watchlist.';
    } catch (err) {
      if (err.status === 409) watchStatus.textContent = 'Already on your watchlist.';
      else { watchStatus.textContent = err.message; watchBtn.disabled = false; }
    }
  } });
  root.append(el('div', { class: 'company-head' }, [
    el('div', {}, [
      el('h2', { class: 'sym-h1', 'data-testid': 'company-name' }, [logoNode(d.symbol, d.name, d.website, 40), d.name || d.symbol]),
      el('div', { class: 'tags' }, [
        el('span', { class: 'badge', text: d.symbol }), ' ',
        d.exchange ? el('span', { class: 'badge', text: d.exchange }) : null, ' ',
        [d.sector, d.industry].filter(Boolean).join(' · ') || 'Sector/industry not provided',
      ]),
    ]),
    el('div', { class: 'btn-row' }, [
      watchBtn, watchStatus,
      // Hand-offs into the rest of TradeLens (research itself never trades, journals or alerts).
      ...[['Chart', '#/india/analysis/'], ['Trade (paper)', '#/india/trade/'], ['Journal plan', '#/india/journal?new='], ['Price alert', '#/india/alerts?symbol=']].map(([label, base]) =>
        el('a', { class: 'btn small ghost', href: base + encodeURIComponent(d.symbol), text: label, 'data-testid': 'link-' + label.split(' ')[0].toLowerCase() })),
    ]),
  ]));

  const change = d.day_change_pct;
  root.append(el('div', { class: 'grid cols-4' }, [
    metric('Latest available price', fmtPrice(d.price, d.currency),
      change === null || change === undefined ? null : `${fmtPctPoints(change)} vs previous close`, signClass(change)),
    metric('Previous close', fmtPrice(d.previous_close, d.currency)),
    metric('Market cap', fmtMoney(d.market_cap, d.currency)),
    metric('52-week high / low', `${fmtPrice(d.fifty_two_week_high, d.currency)} / ${fmtPrice(d.fifty_two_week_low, d.currency)}`),
    metric('Volume', d.volume === null || d.volume === undefined ? NA : fmtNumber(d.volume, 0),
      d.average_volume ? `Avg ${fmtNumber(d.average_volume, 0)}` : null),
    metric('Dividends (last 12 months)', d.trailing_12m_dividends === null || d.trailing_12m_dividends === undefined ? NA : fmtPrice(d.trailing_12m_dividends, d.currency),
      d.last_dividend_date ? `Last recorded ${d.last_dividend_date}` : (d.trailing_12m_dividends === 0 ? 'None recorded by provider' : null)),
    metric('Currency', d.currency || NA, d.financial_currency && d.financial_currency !== d.currency ? `Reports in ${d.financial_currency}` : null),
  ]));
  root.append(el('p', { class: 'source-line', 'data-testid': 'price-label' },
    [`${d.price_label}${d.last_bar_date ? ` Last price bar: ${d.last_bar_date}.` : ''}`]));

  if (d.performance && d.performance.length) {
    root.append(el('h2', { text: 'Price performance' }));
    root.append(el('div', { class: 'grid cols-4' }, d.performance.map((p) =>
      metric(p.label, p.change_pct === null || p.change_pct === undefined ? NA : fmtPctPoints(p.change_pct, 1), p.note, signClass(p.change_pct)))));
  }

  root.append(el('h2', { text: 'About the business' }));
  root.append(el('div', { class: 'panel' }, [
    el('p', { text: d.summary || 'The data provider did not return a business description for this company.' }),
    el('p', { class: 'muted' }, [
      'Website: ', d.website ? externalLink(d.website, d.website) : NA,
      d.country ? ` · Country: ${d.country}` : '',
    ]),
  ]));
  if (d.is_financial_company) {
    root.append(alertBox('info', 'This is a bank or other financial company. Several manufacturing-style ratios are marked N/M for it and sector-specific measures are not available from this provider.'));
  }
  if (d.missing_fields && d.missing_fields.length) {
    root.append(alertBox('warn', `Not provided by the data source: ${d.missing_fields.join(', ').replace(/_/g, ' ')}. These are shown as n/a rather than estimated.`, { 'data-testid': 'missing-fields' }));
  }
  root.append(metaLine(d.meta));
  return root;
}

export async function refreshRecent() {
  const box = document.getElementById('recent');
  if (!box) return; // the research page was left while this request was in flight
  try {
    const items = await api.recent();
    clear(box);
    if (items.length) box.append(el('span', { class: 'muted', text: 'Recently viewed:' }));
    items.forEach((it) => box.append(el('button', { class: 'chip', type: 'button', text: it.name ? `${it.name}` : it.symbol, title: it.symbol,
      onclick: () => loadCompany(it.symbol) })));
  } catch { clear(box); /* recent list is optional */ }
}
