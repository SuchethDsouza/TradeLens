// Sidebar: Dashboard · two expandable market sections (Indian / Crypto) · Account.
// The DOM is built once and then only synced (aria attributes / classes), so the expand/collapse can animate.
import { go } from './router.js';
import { esc } from './ui.js';
import { MARKETS, MARKET_NAV, COMMON_NAV, ACCOUNT_NAV, mpath, getContext } from './market-context.js';

import { ICONS } from './icons.js';
export { ICONS };

const NAV_HUE = { dashboard: 'sky', overview: 'amber', analysis: 'sky', research: 'teal', trade: 'coral', portfolio: 'lime', orders: 'orange', watchlist: 'gold', alerts: 'rose', journal: 'teal', history: 'sky', ai: 'cyan', user: 'cyan', settings: 'slate', inbox: 'orange', megaphone: 'coral', admin: 'rose' };
const link = (sub, label, icon, base = '') => `<a class="nav-link" href="#${base}${sub}" data-path="${base}${sub}"><span class="ni hue-${NAV_HUE[icon] || 'slate'}" aria-hidden="true">${ICONS[icon] || ''}</span><span>${esc(label)}</span></a>`;
const mobile = () => window.matchMedia('(max-width: 820px)').matches;

let nav = null, open = new Set(), prevCtx = null, builtForAdmin = null;

function build(isAdmin) {
  builtForAdmin = isAdmin;
  const section = (k) => {
    const m = MARKETS[k];
    return `<div class="nav-section" data-market="${k}">
      <button type="button" class="nav-market" id="nm-${k}" data-market="${k}" aria-expanded="false" aria-controls="ns-${k}">
        <span class="nm-icon">${ICONS[k]}</span>
        <span class="nm-text"><b>${esc(m.label)}</b><small>${esc(m.tag)} · ${esc(m.currency)}</small></span>
        <span class="nm-chev">${ICONS.chevron}</span>
      </button>
      <div class="nav-sub" id="ns-${k}" role="group" aria-labelledby="nm-${k}" inert><div class="nav-sub-inner">${MARKET_NAV[k].map(([sub, label, icon]) => link(sub, label, icon, '/' + m.slug)).join('')}</div></div>
    </div>`;
  };
  const keys = Object.keys(MARKETS), [first, ...others] = keys;   // the primary market (Indian) sits under "Markets"; the rest under "Other markets"
  nav.innerHTML = `${COMMON_NAV.map(([p, l, i]) => link(p, l, i)).join('')}
    <div class="nav-group">Markets</div>${section(first)}
    <div class="nav-group">Other markets</div>${others.map(section).join('')}
    <div class="nav-group">Account</div>${ACCOUNT_NAV.map(([p, l, i]) => link(p, l, i)).join('')}
    ${isAdmin ? `<div class="nav-group">Administration</div>${link('/admin/dashboard', 'Admin Console', 'admin')}` : ''}`;
  nav.querySelector('a[data-path="/notifications"]')?.insertAdjacentHTML('beforeend', '<span class="nav-badge" id="nav-notif" hidden></span>');
}

function apply(path) {
  nav.querySelectorAll('.nav-section').forEach((sec) => {
    const k = sec.dataset.market, isOpen = open.has(k), active = getContext() === k;
    sec.classList.toggle('open', isOpen); sec.classList.toggle('active', active);
    sec.querySelector('.nav-market').setAttribute('aria-expanded', String(isOpen));
    sec.querySelector('.nav-sub').inert = !isOpen;   // collapsed links must not be reachable by keyboard
  });
  nav.querySelectorAll('.nav-link').forEach((a) => {
    const p = a.dataset.path, here = path === p || path.startsWith(p + '/');
    if (here) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
}

/** Call after every navigation. `market` is 'STOCK' | 'CRYPTO' | undefined (common pages). */
export function syncNav(path, market, isAdmin) {
  nav ||= document.getElementById('nav');
  if (builtForAdmin !== isAdmin) { build(isAdmin); }
  const ctx = market || 'COMMON';
  if (market && ctx !== prevCtx) open = new Set([market]);   // entering a market opens it and folds the other one
  prevCtx = ctx;
  apply(path);
}

/** One delegated listener for the lifetime of the page. */
export function initNav() {
  nav = document.getElementById('nav');
  nav.addEventListener('click', (e) => {
    const btn = e.target.closest('.nav-market'); if (!btn) return;
    const k = btn.dataset.market;
    if (open.has(k)) { open.delete(k); apply(location.hash.slice(1).split('?')[0] || '/'); return; }
    open = new Set([k]); apply(location.hash.slice(1).split('?')[0] || '/');
    // Desktop: opening a market also switches to it. Mobile: just show its pages so one can be picked (the drawer would close on navigation).
    if (!mobile() && getContext() !== k) go(mpath(k, '/overview'));
  });
}
