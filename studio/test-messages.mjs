import test from 'node:test'
import assert from 'node:assert/strict'
import {createElement} from 'react'
import {renderToStaticMarkup} from 'react-dom/server'
import {MessageBody, preview} from './src/messages.ts'

const render = text => renderToStaticMarkup(createElement(MessageBody, {text}))

test('keeps inline spacing, paragraphs and soft and hard line breaks', () => {
  const text = '## Resumo\n\n**Feito**: *ok*.\r\nSegunda  \nTerceira\n\nFim.'
  assert.equal(render(text), '<div class="message-body"><h2>Resumo</h2>' +
    '<p><strong>Feito</strong>: <em>ok</em>.<br/>Segunda<br/>Terceira</p><p>Fim.</p></div>')
  assert.equal(preview(text, 100), 'Resumo Feito: ok. Segunda Terceira Fim.')
})

test('walks nested list items including inline formatting and multiple paragraphs', () => {
  const text = '3. **Abrir**\n   - um\n   - `dois`\n4. Fechar'
  assert.equal(render(text), '<div class="message-body"><ol start="3">' +
    '<li><strong>Abrir</strong><ul><li>um</li><li><code>dois</code></li></ul></li>' +
    '<li>Fechar</li></ol></div>')
  assert.equal(preview(text, 100), 'Abrir um dois Fechar')
  const loose = '- primeiro\n\n  mais *texto*\n\n- último'
  assert.match(render(loose), /<li><p>primeiro<\/p><p>mais <em>texto<\/em><\/p><\/li>/)
  assert.equal(preview(loose, 100), 'primeiro mais texto último')
})

test('renders code literally without interpreting tags, markdown or fence metadata', () => {
  const text = 'Use `a < b && c`\n\n```html onclick="bad()"\n<script>\n  **literal**\n</script>\n```'
  assert.equal(render(text), '<div class="message-body"><p>Use <code>a &lt; b &amp;&amp; c</code></p>' +
    '<pre><code>&lt;script&gt;\n  **literal**\n&lt;/script&gt;</code></pre></div>')
  assert.equal(preview(text, 100), 'Use a < b && c <script> **literal** </script>')
})

test('drops raw HTML and renders only inert labels for links, images and autolinks', () => {
  const text = '<script>alert(1)</script>\n\n<img src="https://bad.invalid/pixel">\n\n' +
    'Leia <b onclick="bad()">aqui</b> [**guia**](javascript:alert(1)) ' +
    '![ícone](https://bad.invalid/image) [site][ref] <https://example.org>\n\n' +
    '[ref]: https://bad.invalid/target'
  assert.equal(render(text), '<div class="message-body"><p>Leia aqui <strong>guia</strong> ' +
    'ícone site https://example.org</p></div>')
  assert.equal(preview(text, 100), 'Leia aqui guia ícone site https://example.org')
})

test('a leading HTML tag cannot hide the verdict, list or redaction that follows', () => {
  for (const tag of ['<br>', '<img src=x onerror="bad()">', '<script>bad()</script>']) {
    const text = tag + '\n**FAIL**\n- Corrigir teste\n[…]'
    const html = render(text)
    assert.match(html, /<strong>FAIL<\/strong><\/p><ul><li>Corrigir teste<br\/>\[…\]<\/li><\/ul>/)
    assert.doesNotMatch(html, /<script|<img|onerror|bad\(/i)
    assert.equal(preview(text, 100), 'FAIL Corrigir teste […]')
  }
})

test('preserves bracketed status lines and masks that resemble link definitions', () => {
  for (const text of ['[QA]: FAIL', '[QA]: […]']) {
    assert.equal(render(text), `<div class="message-body"><p>${text}</p></div>`)
    assert.equal(preview(text, 100), text)
  }
  const text = '[QA]: FAIL\n- Revisar'
  assert.equal(render(text), '<div class="message-body"><p>[QA]: FAIL</p><ul><li>Revisar</li></ul></div>')
  assert.equal(preview(text, 100), '[QA]: FAIL Revisar')
})

test('repeated QA labels cannot turn verdicts or redactions into references', () => {
  for (const verdict of ['PASS', 'FAIL', 'BLOCKED', '[…]']) {
    const line = `[QA]: ${verdict}`
    const text = line + '\n\n[QA]'
    assert.equal(render(text), `<div class="message-body"><p>${line}</p><p>[QA]</p></div>`)
    assert.equal(preview(text, 100), line + ' [QA]')
  }
  const text = '[QA]: FAIL\n- [QA] Corrigir teste'
  assert.equal(render(text), '<div class="message-body"><p>[QA]: FAIL</p><ul><li>[QA] Corrigir teste</li></ul></div>')
  assert.equal(preview(text, 100), '[QA]: FAIL [QA] Corrigir teste')
})

test('a mask anywhere in a reference definition keeps it visible', () => {
  for (const line of ['[…]: /guia', '[ref]: https://example.org/[…]/guia', '[ref]: ./guia "[…]"']) {
    const text = line + '\n\n[ref]'
    assert.ok(render(text).includes('[…]'))
    assert.equal(preview(text, 100), line + ' [ref]')
  }
})

test('recognizes explicit URL, path and fragment references without active links', () => {
  for (const href of ['https://example.org', 'http://example.org', '/guia', './guia', '../guia', '#guia']) {
    const text = `[ref]: ${href}\n\n[Guia][ref]`
    assert.equal(render(text), '<div class="message-body"><p>Guia</p></div>')
    assert.equal(preview(text, 100), 'Guia')
  }
})

test('distinguishes a status line from an adjacent referenced destination', () => {
  const text = '[QA]: FAIL\n[ref]: https://example.org\n\n[Guia][REF]'
  assert.equal(render(text), '<div class="message-body"><p>[QA]: FAIL</p><p>Guia</p></div>')
  assert.equal(preview(text, 100), '[QA]: FAIL Guia')
})

test('keeps redactions intact in text, code, link labels and truncated previews', () => {
  const text = '[…] **[…]** `[…]` […](https://example.org)'
  assert.equal(render(text), '<div class="message-body"><p>[…] <strong>[…]</strong> ' +
    '<code>[…]</code> […]</p></div>')
  assert.equal(preview(text, 100), '[…] […] […] […]')
  assert.equal(render('[…]: ok'), '<div class="message-body"><p>[…]: ok</p></div>')
  assert.equal(preview('[…]: ok', 100), '[…]: ok')
  assert.equal(preview('OK […] depois', 6), 'OK…')
  assert.equal(preview('OK […] depois', 7), 'OK […]…')
})

test('parses the full message before fitting the preview, including the ellipsis', () => {
  const text = '**[resultado completo](https://example.org)**'
  assert.equal(preview(text, 10), 'resultado…')
  assert.equal(preview(text, 18), 'resultado completo')
  assert.equal(preview('a👩‍💻 depois', 4), 'a…')
  assert.equal(preview('texto', 1), '…')
  assert.equal(preview('texto', 0), '')
  assert.equal(preview('  \n\n ', 10), '')
})

test('keeps table cells separate and links inert in both views', () => {
  const text = 'Item | Estado\n--- | ---\n[Guia](https://example.org) | **OK**'
  assert.match(render(text), /<td>Guia<\/td><td><strong>OK<\/strong><\/td>/)
  assert.equal(preview(text, 100), 'Item Estado Guia OK')
})

test('excessive nesting falls back to escaped text without breaking rendering', () => {
  const text = '- '.repeat(100) + '<img src=x>'
  assert.ok(render(text).includes('&lt;img src=x&gt;'))
  assert.equal(preview(text, 10).length, 10)
})
