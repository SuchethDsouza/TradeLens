// Icons + wording for the chart patterns the detector can report (DOUBLE_TOP, DOUBLE_BOTTOM, HEAD_AND_SHOULDERS, INVERSE_HEAD_AND_SHOULDERS).
// Pure data/markup: used by the "Trend & pattern" panel (badge icon) and by the chart overlay (labels, colours, arrow).
import { html, raw } from './ui.js';

const poly = (pts, extra = '') => `<polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>${extra}`;
const neck = (y, x1 = 8, x2 = 32) => `<line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}" stroke="currentColor" stroke-width="1" stroke-dasharray="2.5 2.5" opacity=".75"/>`;

export const PATTERNS = {
  DOUBLE_TOP: { label: 'Double top', bias: 'bearish', glyph: poly('4,26 12,9 20,19 28,9 36,26') + neck(19, 12, 28) },
  DOUBLE_BOTTOM: { label: 'Double bottom', bias: 'bullish', glyph: poly('4,10 12,27 20,17 28,27 36,10') + neck(17, 12, 28) },
  HEAD_AND_SHOULDERS: { label: 'Head and shoulders', bias: 'bearish', glyph: poly('2,27 8,17 13,23 20,7 27,23 32,17 38,27') + neck(23, 13, 27) },
  INVERSE_HEAD_AND_SHOULDERS: { label: 'Inverse head and shoulders', bias: 'bullish', glyph: poly('2,9 8,19 13,13 20,29 27,13 32,19 38,9') + neck(13, 13, 27) },
  NO_PATTERN: { label: 'No pattern', bias: 'neutral', glyph: `<line x1="5" y1="18" x2="35" y2="18" stroke="currentColor" stroke-width="2" stroke-dasharray="3 4" stroke-linecap="round"/>` },
  INSUFFICIENT_DATA: { label: 'Not enough data', bias: 'neutral', glyph: `<circle cx="12" cy="18" r="2" fill="currentColor"/><circle cx="20" cy="18" r="2" fill="currentColor"/><circle cx="28" cy="18" r="2" fill="currentColor"/>` },
};
export const BIAS_WORD = { bearish: 'Bearish shape', bullish: 'Bullish shape', neutral: '' };
export const BIAS_ARROW = { bearish: '▼', bullish: '▲', neutral: '' };
export const info = (key) => PATTERNS[key] || PATTERNS.NO_PATTERN;

/** Inline SVG icon (40x36 viewBox) coloured through CSS `color`. */
export const patternIcon = (key, size = 22) => raw(`<svg class="pat-ic" viewBox="0 0 40 36" width="${size}" height="${Math.round(size * 0.9)}" aria-hidden="true">${info(key).glyph}</svg>`);

const POINT_LABEL = { PEAK_1: 'Top 1', PEAK_2: 'Top 2', TROUGH_1: 'Bottom 1', TROUGH_2: 'Bottom 2', LEFT_SHOULDER: 'Left shoulder', HEAD: 'Head', RIGHT_SHOULDER: 'Right shoulder',
  LEFT_TROUGH: 'Left trough', RIGHT_TROUGH: 'Right trough', LEFT_PEAK: 'Left peak', RIGHT_PEAK: 'Right peak', TROUGH: 'Trough', PEAK: 'Peak' };
export const pointLabel = (l) => POINT_LABEL[l] || String(l || '').replaceAll('_', ' ').toLowerCase();

/** Server pattern -> what the chart needs: times in seconds (the API uses milliseconds), plus the neckline. null when there is nothing to draw. */
export function toChartPattern(p) {
  if (!p || !p.supporting_points?.length || !PATTERNS[p.pattern] || PATTERNS[p.pattern].bias === 'neutral') return null;
  const s = (ms) => Math.floor(ms / 1000);
  return { pattern: p.pattern, status: p.status || 'FORMING', quality: p.match_quality || null, bias: PATTERNS[p.pattern].bias,
    points: p.supporting_points.map((x) => ({ label: x.label, time: s(x.timestamp), price: x.price })),
    neckline: p.neckline ? { t1: s(p.neckline.start_time), p1: p.neckline.start_price, t2: s(p.neckline.end_time), p2: p.neckline.end_price } : null };
}

/** Pattern badge for the side panel: icon + name, coloured by bias. */
export const patternBadge = (key) => { const i = info(key); return html`<span class="badge pat ${i.bias}">${patternIcon(key, 20)} ${i.label}</span>`; };
