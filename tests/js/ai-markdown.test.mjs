// The chat renders model output as Markdown, so this must be both useful and unable to inject markup.
import assert from 'node:assert/strict';
import { markdown } from '../../static/js/ai-markdown.js';

const has = (src, frag, msg) => assert.ok(markdown(src).includes(frag), `${msg || src} -> ${markdown(src)}`);
const lacks = (src, frag, msg) => assert.ok(!markdown(src).includes(frag), `${msg || src} -> ${markdown(src)}`);

// ---- safety
lacks('<script>alert(1)</script>', '<script', 'raw html is escaped'); has('<script>alert(1)</script>', '&lt;script&gt;');
lacks('<img src=x onerror=alert(1)>', '<img'); lacks('[x](javascript:alert(1))', '<a ', 'javascript: links are not links');
lacks('[x](data:text/html;base64,AAAA)', '<a '); has('[ok](https://example.com/a?b=1&c=2)', 'href="https://example.com/a?b=1&amp;c=2"');
has('[ok](https://example.com)', 'rel="noopener noreferrer"'); has('[ok](https://example.com)', 'target="_blank"');
lacks('**<b onmouseover=1>x</b>**', '<b ', 'tags inside emphasis stay escaped');
lacks('[a" onclick="x](https://e.com)', 'onclick="x"', 'quotes cannot break out of the href/text');
has('`<b>`', '<code>&lt;b&gt;</code>', 'code spans are escaped');
has('```html\n<div onclick="x">\n```', '&lt;div onclick=&quot;x&quot;&gt;', 'code blocks are escaped');

// ---- formatting
has('**bold** and *italic* and ~~gone~~', '<strong>bold</strong>'); has('**bold** and *italic* and ~~gone~~', '<em>italic</em>'); has('**bold** and *italic* and ~~gone~~', '<del>gone</del>');
has('use `RSI(14)` here', '<code>RSI(14)</code>'); lacks('`a*b*c`', '<em>', 'markers inside code are left alone');
has('snake_case_name stays', 'snake_case_name', 'underscores inside words are not emphasis'); lacks('snake_case_name', '<em>');
has('2 * 3 * 4', '2 * 3 * 4'); lacks('2 * 3 * 4', '<em>', 'spaced asterisks are maths, not emphasis');
has('see https://example.com/x.', 'href="https://example.com/x"', 'bare links drop trailing punctuation');
has('# Title', '<h3>Title</h3>'); has('### Sub', '<h5>Sub</h5>'); has('---', '<hr>');
has('line one\nline two', 'line one<br>line two'); has('a\n\nb', '<p>a</p><p>b</p>');
has('> quoted *text*', '<blockquote><p>quoted <em>text</em></p></blockquote>');

// ---- lists
assert.equal(markdown('- a\n- b'), '<ul><li>a</li><li>b</li></ul>');
assert.equal(markdown('1. one\n2. two'), '<ol><li>one</li><li>two</li></ol>');
assert.equal(markdown('- a\n  - a1\n  - a2\n- b'), '<ul><li>a<ul><li>a1</li><li>a2</li></ul></li><li>b</li></ul>');
assert.equal(markdown('- a\n  continued\n- b'), '<ul><li>a continued</li><li>b</li></ul>');
has('Intro:\n- a\n- b', '<p>Intro:</p><ul>');

// ---- code blocks
const code = markdown('```python\nprint("hi")\n```');
assert.ok(code.includes('class="md-code"') && code.includes('<span>python</span>') && code.includes('data-copy-code') && code.includes('print(&quot;hi&quot;)'), code);
has('```\nplain\n```', '<span>code</span>', 'no language -> generic label');
has('```js\nlet x = 1;', 'let x = 1;', 'an unterminated fence (cut-off reply) still renders its code');
has('```\n- not a list\n# not a heading\n```', '- not a list\n# not a heading', 'nothing inside a fence is formatted');

// ---- tables
const tbl = markdown('| Level | Meaning |\n|:--|--:|\n| 30 | Oversold |\n| 70 | Overbought |');
assert.ok(tbl.includes('<th style="text-align:right">Meaning</th>') && tbl.includes('<td style="text-align:right">Oversold</td>') && tbl.includes('<td>30</td>') && tbl.includes('class="md-table"'), tbl);
lacks('a | b', '<table', 'a pipe alone is not a table');

// ---- robustness
assert.equal(markdown(''), ''); assert.equal(markdown(null), ''); assert.equal(markdown(undefined), '');
assert.doesNotThrow(() => markdown('|'.repeat(5000) + '\n' + '*'.repeat(5000) + '\n' + '`'.repeat(5000)));
const t0 = Date.now(); markdown(('word '.repeat(200) + '\n').repeat(200)); assert.ok(Date.now() - t0 < 1000, 'large replies render quickly');
console.log('ai-markdown OK');
