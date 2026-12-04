// Markdown -> HTML for assistant replies. Written for this app because the CSP only allows our own scripts.
// Safe by construction: ALL text is HTML-escaped first; only the tags produced here ever reach the page, and links are limited to http(s).
// Supports: headings, bold/italic/strikethrough, inline code, fenced code blocks (with a copy button), lists (nested), quotes, tables, rules, links.
const MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => MAP[c]);

/** Inline formatting inside one line of text. */
function inline(src) {
  const codes = [];
  let s = esc(src).replace(/`([^`\n]+)`/g, (_, c) => `\u0000${codes.push(`<code>${c}</code>`) - 1}\u0000`);   // protect code spans from the rules below
  s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?])/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>')
    .replace(/\*\*([^*\n]+?)\*\*|__([^_\n]+?)__/g, (_, a, b) => `<strong>${a ?? b}</strong>`)
    .replace(/(^|[^*\w])\*([^*\s][^*\n]*?)\*(?!\*)/g, '$1<em>$2</em>')
    .replace(/(^|[^_\w])_([^_\s][^_\n]*?)_(?![_\w])/g, '$1<em>$2</em>')
    .replace(/~~([^~\n]+?)~~/g, '<del>$1</del>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => codes[Number(i)]);
}

const cells = (line) => line.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
const isRule = (l) => /^ {0,3}([-*_])( ?\1){2,}\s*$/.test(l);
const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l) && l.includes('-');
const bullet = (l) => /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/.exec(l);

function codeBlock(lang, code) {
  const label = lang ? esc(lang) : 'code';
  return `<div class="md-code"><div class="md-code-bar"><span>${label}</span><button type="button" class="md-copy" data-copy-code aria-label="Copy code">Copy</button></div><pre><code>${esc(code)}</code></pre></div>`;
}

/** Lists: indentation (2+ spaces) nests; a change of marker type at the same level starts a new list. */
function list(lines, i) {
  const first = bullet(lines[i]); const base = first[1].length;
  const ordered = /\d/.test(first[2]); let out = `<${ordered ? 'ol' : 'ul'}>`;
  while (i < lines.length) {
    const m = bullet(lines[i]); if (!m) break;
    const indent = m[1].length;
    if (indent < base || (indent === base && /\d/.test(m[2]) !== ordered)) break;
    if (indent > base) { const [html, next] = list(lines, i); out = out.replace(/<\/li>$/, '') + html + '</li>'; i = next; continue; }
    out += `<li>${inline(m[3])}</li>`; i++;
    // a soft-wrapped continuation line (indented, not a new item) belongs to the item above
    while (i < lines.length && lines[i].trim() && !bullet(lines[i]) && /^\s{2,}\S/.test(lines[i])) { out = out.replace(/<\/li>$/, ' ' + inline(lines[i].trim()) + '</li>'); i++; }
  }
  return [out + `</${ordered ? 'ol' : 'ul'}>`, i];
}

export function markdown(src) {
  const lines = String(src ?? '').replace(/\r\n?/g, '\n').split('\n');
  const out = []; let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const fence = /^\s*(`{3,}|~{3,})\s*([\w+#.-]*)/.exec(line);
    if (fence) {   // fenced code; an unterminated fence (reply cut off by the length limit) runs to the end
      const body = []; i++;
      while (i < lines.length && !new RegExp('^\\s*' + fence[1][0] + '{' + fence[1].length + ',}\\s*$').test(lines[i])) body.push(lines[i++]);
      i++; out.push(codeBlock(fence[2], body.join('\n'))); continue;
    }
    const h = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (h) { const n = Math.min(6, h[1].length + 2); out.push(`<h${n}>${inline(h[2])}</h${n}>`); i++; continue; }   // # -> h3: a reply never out-shouts the page title
    if (isRule(line)) { out.push('<hr>'); i++; continue; }
    if (/^\s*>/.test(line)) {
      const q = []; while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*> ?/, ''));
      out.push(`<blockquote>${markdown(q.join('\n'))}</blockquote>`); continue;
    }
    if (line.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = cells(line), align = cells(lines[i + 1]).map((c) => (/^:-+:$/.test(c) ? 'center' : /-:$/.test(c) ? 'right' : ''));
      const td = (tag, c, k) => `<${tag}${align[k] ? ` style="text-align:${align[k]}"` : ''}>${inline(c ?? '')}</${tag}>`;
      let t = `<div class="md-table"><table><thead><tr>${head.map((c, k) => td('th', c, k)).join('')}</tr></thead><tbody>`; i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) { const r = cells(lines[i++]); t += `<tr>${head.map((_, k) => td('td', r[k], k)).join('')}</tr>`; }
      out.push(t + '</tbody></table></div>'); continue;
    }
    if (bullet(line)) { const [html, next] = list(lines, i); out.push(html); i = next; continue; }
    const p = [line];   // paragraph: consecutive plain lines, joined with <br> so the model's line breaks survive
    i++;
    while (i < lines.length && lines[i].trim() && !/^\s*(`{3,}|~{3,}|#{1,6}\s|>)/.test(lines[i]) && !bullet(lines[i]) && !isRule(lines[i]) && !(lines[i].includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1]))) p.push(lines[i++]);
    out.push(`<p>${p.map((l) => inline(l.trim())).join('<br>')}</p>`);
  }
  return out.join('');
}
