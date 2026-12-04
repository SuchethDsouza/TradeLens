// Trading analytics: journal performance and paper-account performance (kept separate).
import { api } from './api.js';
import { html, render, qs, on, section, empty, money, num, cls, signed, when, symLabel } from './ui.js';
import { pageHead, stat, tabs } from './components.js';
import { lineChart } from './charts.js';
import { MARKETS, mpath, marketRoutes } from './market-context.js';

const dash = (v, f = (x) => x) => (v == null ? '—' : f(v));
function table(rows, label) {
  return rows.length ? html`<div class="table-wrap"><table><thead><tr><th>${label}</th><th class="num">Trades</th><th class="num">Win rate</th><th class="num">Net P&L</th><th class="num">Avg R:R</th></tr></thead><tbody>${rows.map((r) => html`<tr><td>${r.label.replaceAll('_', ' ')}</td><td class="num">${r.tradeCount}</td><td class="num">${dash(r.winRate, (x) => x + '%')}</td><td class="num ${cls(r.netPnl)}">${r.netPnl}</td><td class="num">${dash(r.averageRiskReward)}</td></tr>`)}</tbody></table></div>` : empty('No data yet');
}
function heatmap(cal) {
  if (!cal.length) return empty('No completed trades yet');
  const max = Math.max(...cal.map((c) => Math.abs(Number(c.netPnl)))) || 1;
  return html`<div class="heat" role="img" aria-label="Daily P&L heatmap">${cal.map((c) => { const v = Number(c.netPnl), a = (0.25 + 0.75 * Math.abs(v) / max).toFixed(2); const col = v > 0 ? `color-mix(in srgb,var(--pos) ${Math.round(a * 100)}%,transparent)` : v < 0 ? `color-mix(in srgb,var(--neg) ${Math.round(a * 100)}%,transparent)` : 'var(--card2)';
    return html`<div class="cell" style="background:${col}" title="${c.date}: ${num(c.netPnl, 2, 2)} (${c.tradeCount} trade${c.tradeCount === 1 ? '' : 's'})"></div>`; })}</div><p class="hint">Each square is a trading day; darker = larger gain (green) or loss (red). Hover for details.</p>`;
}
function overviewCards(o, cur) {
  return html`${o.sampleWarning ? html`<div class="alert warn">${o.sampleWarning}</div>` : ''}<div class="grid an-kpis">${stat('Completed trades', String(o.totalTrades), `${o.winningTrades} wins · ${o.losingTrades} losses · ${o.breakevenTrades} breakeven`)}${stat('Win rate', dash(o.winRate, (x) => x + '%'), `Loss rate ${dash(o.lossRate, (x) => x + '%')}`)}${stat('Net P&L', signed(o.netPnl, cur), '', cls(o.netPnl))}${stat('Profit factor', dash(o.profitFactor), o.profitFactorNote || 'gross profit ÷ gross loss')}${stat('Average win', dash(o.averageWin, (x) => signed(x, cur)), '', 'pos')}${stat('Average loss', dash(o.averageLoss, (x) => signed(x, cur)), '', 'neg')}${stat('Largest win / loss', `${dash(o.largestWin)} / ${dash(o.largestLoss)}`)}${stat('Max drawdown', money(o.maxDrawdown, cur), 'peak-to-trough of cumulative P&L')}${stat('Average planned R:R', dash(o.averageRiskReward), 'reward ÷ risk')}</div>`;
}

function analyticsView({ el, market }) {
  const tab = 'account'; let ch = null; const M = MARKETS[market];   // paper-trading account only; journal analytics was removed from the UI
  render(el, html`${pageHead('Analytics', `${M.label}: every figure comes from your simulated ${M.short} paper-trading account, in ${M.currency} — nothing is estimated or filled in.`)}<div id="an-body"></div>`);
  const draw = () => {
    ch?.destroy(); ch = null;
    const mk = market; const cur = M.currency;
    section(qs('#an-body', el), () => (tab === 'journal' ? api.get('/analytics/journal?market=' + market) : api.get('/analytics/account/' + mk)), (d) => {
      const curve = tab === 'journal' ? d.equityCurve.map((p) => ({ x: p.date, y: Number(p.cumulativePnl) })) : d.equityCurve.map((p) => ({ x: new Date(p.date).toLocaleDateString(), y: Number(p.realizedPnl) }));
      draw.curve = curve;
      return html`${overviewCards(d.overview, cur)}
        <div class="split mt"><div class="card"><div class="card-head"><h2>${tab === 'journal' ? 'Equity curve (cumulative net P&L)' : 'Realized P&L over time'}</h2></div>${curve.length ? html`<div class="small-chart" style="height:230px"><canvas id="eq" role="img" aria-label="Equity curve"></canvas></div>` : empty('No data yet', tab === 'journal' ? 'Complete a journal trade to start your curve.' : 'Close a position to start your curve.')}</div>
        <div class="card"><div class="card-head"><h2>Daily performance</h2></div>${heatmap(d.calendar)}</div></div>
        ${tab === 'journal' ? html`<div class="grid g2 mt"><div class="card"><div class="card-head"><h2>By strategy</h2></div>${table(d.byStrategy, 'Strategy')}</div><div class="card"><div class="card-head"><h2>By market condition</h2></div>${table(d.byMarketCondition, 'Condition')}</div></div>
          <div class="card mt"><div class="card-head"><h2>Behavioral analysis</h2></div>${d.behavioral.hasSufficientData ? html`<div class="grid g2"><div><h3>By motivation</h3>${table(d.behavioral.byMotivation, 'Motivation')}</div><div><h3>By plan adherence</h3>${table(d.behavioral.byPlanAdherence, 'Followed plan?')}</div></div>
            <div class="row mt"><span class="badge">Plan followed: ${dash(d.behavioral.planAdherenceRate, (x) => x + '%')}</span><span class="badge">Full checklist on ${dash(d.behavioral.fullChecklistShare, (x) => x + '%')} of trades</span></div>` : html`<div class="alert info">Behavioral patterns need at least ${d.behavioral.minTradesRequired} completed trades to mean anything (you have ${d.behavioral.totalCompletedTrades}). Keep journaling!</div>`}</div>
          <div class="card mt"><div class="card-head"><h2>Recent activity</h2></div>${d.recent.length ? html`<div class="table-wrap"><table><tbody>${d.recent.map((r) => html`<tr><td><a href="#${mpath(market, '/journal/' + r.id)}">${symLabel(r.symbol)}</a></td><td>${r.direction}</td><td class="num ${cls(r.netPnl)}">${r.netPnl}</td><td>${r.result}</td><td class="muted">${when(r.completedAt)}</td></tr>`)}</tbody></table></div>` : empty('No completed trades yet')}</div>`
          : html`<div class="card mt"><p class="muted">${d.note}</p><p class="muted">Total fees paid in this wallet: ${money(d.totalFees, cur)}</p></div>`}`;
    }).then(() => { const c = qs('#eq', el); if (c && draw.curve?.length) ch = lineChart(c, draw.curve.map((p) => p.x), draw.curve.map((p) => p.y), 'P&L'); });
  };
  draw();
  return () => ch?.destroy();
}
export function registerAnalyticsRoutes(route) { marketRoutes(route, '/analytics', { title: 'Analytics', view: analyticsView }); }
