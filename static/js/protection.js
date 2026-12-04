// Shared by the Paper Trading page and the chart: dialog to set / change / clear a position's stop-loss and take-profit,
// plus small helpers for projecting the result of a level.
import { api } from './api.js';
import { html, qs, modal, num, money, signed, toast, symLabel, setBusy } from './ui.js';

// Estimated net result if `qty` bought at `entry` is sold at `exit` (fees on both legs, same formula as the server's ledger).
export function projectPnl(qty, entry, exit, feeRate = 0, short = false) {
  const gross = (short ? entry - exit : exit - entry) * qty;
  return gross - (qty * entry + qty * exit) * feeRate;
}
export const levelLabel = (kind) => (kind === 'sl' ? 'Stop-loss' : 'Take-profit');

export function protectionDialog(p, { onSaved } = {}) {
  const cur = p.currency, qty = Number(p.quantity), avg = Number(p.avgEntryPrice), last = Number(p.currentPrice) || avg, short = p.side === 'SHORT';
  modal(html`<h2>Stop-loss &amp; take-profit · ${symLabel(p.symbol)} ${short ? html`<span class="badge neg">SHORT</span>` : ''}</h2>
    <p class="muted">Applies to your whole ${short ? 'short' : 'long'} position of ${num(p.quantity, 8)} (average entry ${num(p.avgEntryPrice, 8)}, now ${num(last, 8)}).
      ${short ? 'Stop-loss goes above the price and take-profit below it.' : ''} When the server price reaches either level the position is closed automatically and the other level is cancelled.</p>
    <form id="pr-form" novalidate>
      <div class="form-grid">
        <div class="field"><label for="pr-sl">Stop-loss price (${cur})</label><input id="pr-sl" inputmode="decimal" autocomplete="off" value="${p.stopLoss ?? ''}" placeholder="${short ? 'above' : 'below'} ${num(last, 8)}"><div class="hint" id="pr-slh"></div></div>
        <div class="field"><label for="pr-tp">Take-profit price (${cur})</label><input id="pr-tp" inputmode="decimal" autocomplete="off" value="${p.takeProfit ?? ''}" placeholder="${short ? 'below' : 'above'} ${num(last, 8)}"><div class="hint" id="pr-tph"></div></div>
      </div>
      <div id="pr-err" class="alert warn" role="alert" hidden></div>
      <p class="hint">Polling simulation: the server checks every few seconds, so a fast spike through a level can be missed and a gap can fill worse than the level.</p>
      <div class="actions"><button type="button" class="btn btn-ghost" data-close>Cancel</button>
        ${p.stopLoss || p.takeProfit ? html`<button type="button" class="btn btn-ghost" id="pr-clear">Remove both</button>` : ''}<button class="btn" type="submit">Save</button></div>
    </form>`, {
    onMount: (d) => {
      const sl = qs('#pr-sl', d), tp = qs('#pr-tp', d), err = qs('#pr-err', d);
      const hint = (input, out) => {
        const v = Number(input.value); if (!(v > 0)) { out.textContent = ''; return; }
        const r = projectPnl(qty, avg, v, 0, short);
        out.innerHTML = `At this level: <b class="${r >= 0 ? 'pos' : 'neg'}">${signed(r.toFixed(6), cur)}</b> vs entry`;
      };
      const upd = () => { hint(sl, qs('#pr-slh', d)); hint(tp, qs('#pr-tph', d)); };
      sl.addEventListener('input', upd); tp.addEventListener('input', upd); upd();
      const save = async (slv, tpv, btn) => {
        err.hidden = true; setBusy(btn, true, 'Saving…');
        try {
          await api.put(`/trading/positions/${encodeURIComponent(p.symbol)}/protection`, { stop_loss: slv || null, take_profit: tpv || null });
          d.close(); toast(slv || tpv ? 'Stop-loss / take-profit saved' : 'Levels removed', 'success'); window.dispatchEvent(new Event('tl:orders')); onSaved?.();
        } catch (e) { err.textContent = e.message; err.hidden = false; setBusy(btn, false); }
      };
      qs('#pr-form', d).addEventListener('submit', (e) => {
        e.preventDefault(); const s = sl.value.trim(), t = tp.value.trim();
        if ((s && !(Number(s) > 0)) || (t && !(Number(t) > 0))) { err.textContent = 'Enter prices greater than zero, or leave a field empty.'; err.hidden = false; return; }
        save(s, t, qs('button[type=submit]', d));
      });
      qs('#pr-clear', d)?.addEventListener('click', (e) => save('', '', e.currentTarget));
    },
  });
}
