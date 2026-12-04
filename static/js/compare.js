// "Compare…" dialog shared by Stock Analysis and Paper Trading: type a name, pick suggestions from the list, see % performance lines.
import { api, qstr } from './api.js';
import { html, qs, qsa, modal, symLabel, esc } from './ui.js';
import { instrumentSearch } from './components.js';
import { compareChart } from './charts.js';
import { MARKETS } from './market-context.js';

const MAX_OTHERS = 3;   // the base instrument + up to 3 more (the server draws at most 4 lines)

/** Opens the dialog. Returns nothing; the chart is disposed when the dialog closes. */
export function openCompareDialog({ symbol, market }) {
  const M = MARKETS[market];
  let chart = null, ctf = '1D', picked = [], seq = 0;
  const dispose = () => { chart?.remove(); chart = null; };

  modal(html`<h2>Compare ${symLabel(symbol)} with…</h2>
    <p class="muted">Percentage change since the first shared candle. Search ${M.noun} (and indices) by name or symbol, pick up to ${MAX_OTHERS}.</p>
    <div class="field"><label>Add an instrument</label><div id="cmp-search"></div></div>
    <div class="row" id="cmp-chips" style="gap:6px;flex-wrap:wrap;margin:4px 0 10px"></div>
    <div class="row"><div class="seg">${['1D', '1W', '1h'].map((t) => html`<button type="button" data-ctf="${t}" aria-pressed="${t === '1D'}">${t}</button>`)}</div></div>
    <div id="cmp-box" style="height:320px;margin-top:12px"></div><div id="cmp-msg" class="hint"></div>
    <div class="actions"><button class="btn btn-ghost" data-close>Close</button></div>`, {
    onMount: (d) => {
      const msg = (t) => { qs('#cmp-msg', d).textContent = t || ''; };
      const drawChips = () => {
        qs('#cmp-chips', d).innerHTML = picked.map((s, i) => `<span class="chip">${esc(s.display)}<button type="button" data-rm="${i}" aria-label="Remove ${esc(s.display)}" style="background:none;border:0;color:inherit;cursor:pointer;margin-left:6px">✕</button></span>`).join('');
      };
      const run = async () => {
        const mine = ++seq;
        if (!picked.length) { dispose(); qs('#cmp-box', d).innerHTML = ''; msg('Pick at least one instrument to compare.'); return; }
        msg('Loading…');
        try {
          const r = await api.get('/market/compare' + qstr({ symbols: [symbol, ...picked.map((p) => p.symbol)].join(','), timeframe: ctf }));
          if (mine !== seq) return;   // a newer request replaced this one
          dispose();
          if (!r.series.length) { qs('#cmp-box', d).innerHTML = ''; msg(r.note || 'No data to compare.'); return; }
          chart = compareChart(qs('#cmp-box', d), r.series);
          msg([r.note, ...Object.entries(r.errors || {}).map(([k, v]) => `${k}: ${v}`)].filter(Boolean).join(' · '));
        } catch (e) { if (mine === seq) msg(e.message); }
      };
      instrumentSearch(qs('#cmp-search', d), {
        market, clearOnSelect: true, placeholder: `Type a name or symbol (${M.example.replace(/^e\.g\. /, '')})…`, label: 'Instrument to compare',
        onSelect: (i) => {
          if (i.symbol === symbol || picked.some((p) => p.symbol === i.symbol)) { msg(`${i.display || i.symbol} is already in the comparison.`); return; }
          if (picked.length >= MAX_OTHERS) { msg(`You can compare up to ${MAX_OTHERS} other instruments — remove one first.`); return; }
          picked.push({ symbol: i.symbol, display: i.display || i.symbol }); drawChips(); run();
        },
      }).focus();
      d.addEventListener('click', (e) => {
        const b = e.target.closest('[data-ctf]'); if (b) { ctf = b.dataset.ctf; qsa('[data-ctf]', d).forEach((x) => x.setAttribute('aria-pressed', String(x === b))); run(); return; }
        const rm = e.target.closest('[data-rm]'); if (rm) { picked.splice(Number(rm.dataset.rm), 1); drawChips(); run(); }
      });
      msg('Start typing a stock name to see suggestions.');
    },
    onClose: () => { seq++; dispose(); },
  });
}
