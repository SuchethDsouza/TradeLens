// Chart overlays computed in the browser from the candles the server returned (display only).
export function sma(candles, period) {
  const out = []; let sum = 0;
  candles.forEach((c, i) => { sum += c.close; if (i >= period) sum -= candles[i - period].close; if (i >= period - 1) out.push({ time: c.time, value: sum / period }); });
  return out;
}
export function ema(candles, period) {
  const out = []; if (candles.length < period) return out; const k = 2 / (period + 1);
  let e = candles.slice(0, period).reduce((a, c) => a + c.close, 0) / period; out.push({ time: candles[period - 1].time, value: e });
  for (let i = period; i < candles.length; i++) { e = candles[i].close * k + e * (1 - k); out.push({ time: candles[i].time, value: e }); }
  return out;
}
export function bollinger(candles, period = 20, mult = 2) {
  const upper = [], middle = [], lower = [];
  for (let i = period - 1; i < candles.length; i++) {
    const w = candles.slice(i - period + 1, i + 1).map((c) => c.close); const m = w.reduce((a, b) => a + b, 0) / period;
    const sd = Math.sqrt(w.reduce((a, b) => a + (b - m) ** 2, 0) / period); const t = candles[i].time;
    upper.push({ time: t, value: m + mult * sd }); middle.push({ time: t, value: m }); lower.push({ time: t, value: m - mult * sd });
  }
  return { upper, middle, lower };
}
export function rsi(candles, period = 14) {
  const out = []; if (candles.length <= period) return out; let g = 0, l = 0;
  for (let i = 1; i <= period; i++) { const d = candles[i].close - candles[i - 1].close; g += Math.max(d, 0); l += Math.max(-d, 0); }
  let ag = g / period, al = l / period; out.push({ time: candles[period].time, value: al === 0 ? 100 : 100 - 100 / (1 + ag / al) });
  for (let i = period + 1; i < candles.length; i++) {
    const d = candles[i].close - candles[i - 1].close; ag = (ag * (period - 1) + Math.max(d, 0)) / period; al = (al * (period - 1) + Math.max(-d, 0)) / period;
    out.push({ time: candles[i].time, value: al === 0 ? 100 : 100 - 100 / (1 + ag / al) });
  }
  return out;
}
