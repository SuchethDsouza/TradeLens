// Company logos shown before names. A logo is a small favicon-style image fetched from Google's public favicon service for the
// company's website domain. Domains come from the company profile (research) or from the table below for well-known listings.
// If a domain is unknown, offline, or the image fails, a lettered tile is shown instead, so nothing ever looks broken.
// Logos are the property of their companies; they are used here only to identify them.
import { raw } from './ui.js';

const D = {
  // NSE
  TCS: 'tcs.com', INFY: 'infosys.com', RELIANCE: 'ril.com', HDFCBANK: 'hdfcbank.com', ICICIBANK: 'icicibank.com', SBIN: 'sbi.co.in', ITC: 'itcportal.com',
  LT: 'larsentoubro.com', AXISBANK: 'axisbank.com', KOTAKBANK: 'kotak.com', BHARTIARTL: 'airtel.in', HINDUNILVR: 'hul.co.in', WIPRO: 'wipro.com',
  HCLTECH: 'hcltech.com', TECHM: 'techmahindra.com', MARUTI: 'marutisuzuki.com', TITAN: 'titancompany.in', NTPC: 'ntpc.co.in', POWERGRID: 'powergrid.in',
  ONGC: 'ongcindia.com', COALINDIA: 'coalindia.in', TATASTEEL: 'tatasteel.com', TATAMOTORS: 'tatamotors.com', JSWSTEEL: 'jsw.in', ASIANPAINT: 'asianpaints.com',
  NESTLEIND: 'nestle.in', BAJFINANCE: 'bajajfinance.in', BAJAJFINSV: 'bajajfinserv.in', SUNPHARMA: 'sunpharma.com', DRREDDY: 'drreddys.com', CIPLA: 'cipla.com',
  ADANIENT: 'adani.com', ADANIPORTS: 'adaniports.com', ULTRACEMCO: 'ultratechcement.com', GRASIM: 'grasim.com', HINDALCO: 'hindalco.com', INDUSINDBK: 'indusind.com',
  'M&M': 'mahindra.com', EICHERMOT: 'eicher.in', HEROMOTOCO: 'heromotocorp.com', BPCL: 'bharatpetroleum.in', IOC: 'iocl.com', DIVISLAB: 'divislabs.com',
  APOLLOHOSP: 'apollohospitals.com', BRITANNIA: 'britannia.co.in', SBILIFE: 'sbilife.co.in', HDFCLIFE: 'hdfclife.com', TATACONSUM: 'tataconsumer.com',
  INDHOTEL: 'ihcltata.com', TATACOMM: 'tatacommunications.com', NHPC: 'nhpcindia.com', JKTYRE: 'jktyre.com', BAJAJ_AUTO: 'bajajauto.com',
  // US
  AAPL: 'apple.com', MSFT: 'microsoft.com', NVDA: 'nvidia.com', GOOGL: 'google.com', GOOG: 'google.com', AMZN: 'amazon.com', META: 'meta.com', TSLA: 'tesla.com',
  NFLX: 'netflix.com', AMD: 'amd.com', INTC: 'intel.com', JPM: 'jpmorganchase.com', V: 'visa.com', MA: 'mastercard.com', WMT: 'walmart.com', DIS: 'disney.com',
  KO: 'coca-colacompany.com', PEP: 'pepsico.com', BA: 'boeing.com', ORCL: 'oracle.com', CRM: 'salesforce.com', ADBE: 'adobe.com', PYPL: 'paypal.com', UBER: 'uber.com',
};
const base = (s) => String(s || '').toUpperCase().replace(/\.(NS|BO|US)$/, '');
const host = (w) => { try { return new URL(/^https?:/i.test(w) ? w : 'https://' + w).hostname.replace(/^www\./, ''); } catch { return ''; } };
const hue = (s) => { let h = 0; for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };

/** HTML (raw) for a logo tile. `website` is optional; `size` in px. */
export function logo(symbol, name = '', website = '', size = 26) {
  const b = base(symbol);
  if (!b || b.startsWith('^')) return raw('');
  const d = host(website) || D[b] || '';
  const letter = (b.endsWith('USDT') ? b.slice(0, -4) : b).replace(/[^A-Z0-9]/g, '').charAt(0) || '•';
  const img = d ? `<img alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" src="https://t2.gstatic.com/faviconV2?client=SOCIAL&amp;type=FAVICON&amp;fallback_opts=TYPE,SIZE,URL&amp;url=https://${d}&amp;size=64">` : '';
  return raw(`<span class="co-logo" style="--s:${size}px;--lh:${hue(b)}" data-l="${letter}" aria-hidden="true">${img}</span>`);
}

/** DOM node version for code that builds elements directly (Company Research). */
export function logoNode(symbol, name = '', website = '', size = 34) {
  const t = document.createElement('template');
  t.innerHTML = logo(symbol, name, website, size).s ?? String(logo(symbol, name, website, size));
  return t.content.firstElementChild || document.createComment('');
}

// Image events do not bubble, so listen in the capture phase once for the whole app (inline handlers are blocked by the CSP).
if (!window.__tlLogoWired) {
  window.__tlLogoWired = true;
  document.addEventListener('load', (e) => { if (e.target.matches?.('.co-logo img')) e.target.classList.add('ok'); }, true);
  document.addEventListener('error', (e) => { if (e.target.matches?.('.co-logo img')) e.target.remove(); }, true);
}
