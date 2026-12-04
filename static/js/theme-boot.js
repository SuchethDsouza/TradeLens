// Applies the saved theme before the first paint (no dark→light flash on reload). Classic script on purpose: CSP is script-src 'self'.
// The authoritative save/restore lives in auth.js (applyTheme / toggleTheme: localStorage 'tl-theme' + the user's profile).
// The public homepage (#/welcome) is its own dark design, so it is always painted dark whatever the in-app theme is.
try {
  var t = localStorage.getItem('tl-theme');
  if (t === 'light' || t === 'dark') document.documentElement.setAttribute('data-theme', /^#\/welcome/.test(location.hash) ? 'dark' : t);
} catch (e) { /* storage unavailable: stay on the default */ }
