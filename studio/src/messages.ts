import {marked, Tokenizer, type Token, type Tokens} from 'marked'
import {createElement as h, type ReactNode} from 'react'

const mask = '[…]'
const graphemes = new Intl.Segmenter()

class MessageTokenizer extends Tokenizer {
  override html(src: string) {
    // Ordinary tags belong to the inline lexer. A block can swallow the rest of the message.
    if (!/^ {0,3}<(script|style)\b/i.test(src)) return
    const token = super.html(src)
    return token && /<\/(script|style)>\s*$/i.test(token.raw) ? token : undefined
  }

  override def(src: string) {
    const token = super.def(src)
    if (!token || token.raw.includes(mask)) return
    if (/^(?:https?:\/\/|\/|\.\.?\/|#)/i.test(token.href)) return token
  }
}

function format(text: string, plain: boolean) {
  const tokenizer = new MessageTokenizer()

  function walk(tokens: Token[], depth = 0): ReactNode {
    // Bound the tree React will have to render, even if the lexer accepts deeper input.
    if (depth > 64) throw new RangeError('Message nesting too deep')

    const parts = tokens.map((token, key): ReactNode => {
      const children = (items: Token[] = []) => walk(items, depth + 1)
      const block = (tag: string, body: ReactNode, start?: number) =>
        plain ? ` ${body} ` : h(tag, {key, start}, body)

      switch (token.type) {
        case 'status':
        case 'paragraph':
          return token.tokens?.every(t => t.type === 'html') ? null : block('p', children(token.tokens))
        case 'heading': return block(`h${token.depth}`, children(token.tokens))
        case 'blockquote': return block('blockquote', children(token.tokens))
        case 'list':
          return token.ordered
            ? block('ol', children(token.items), token.start === 1 ? undefined : token.start)
            : block('ul', children(token.items))
        case 'list_item': return block('li', children(token.tokens))
        case 'checkbox': return token.checked ? '☑ ' : '☐ '
        case 'br':
        case 'hr': return plain ? ' ' : h(token.type, {key})
        case 'code': return plain ? ` ${token.text} ` : block('pre', h('code', null, token.text))
        case 'codespan': return plain ? token.text : h('code', {key}, token.text)
        case 'strong':
        case 'em':
        case 'del': return plain ? children(token.tokens) : h(token.type, {key}, children(token.tokens))
        case 'link':
        case 'image':
          // Only the label is visible. Markdown can consume a redaction's brackets.
          return token.text === '…' ? mask : children(token.tokens)
        case 'text': return token.tokens ? children(token.tokens) : token.text
        case 'escape': return token.text
        case 'table': {
          const row = (cells: Tokens.TableCell[], index: number) => {
            const values = cells.map(cell => children(cell.tokens))
            return plain ? values.join(' ') : h('tr', {key: index},
              values.map((value, i) => h(cells[i].header ? 'th' : 'td', {key: i}, value)))
          }
          const head = row(token.header, 0)
          const rows = token.rows.map(row)
          return plain ? ` ${head} ${rows.join(' ')} ` : h('table', {key},
            h('thead', null, head), h('tbody', null, rows))
        }
        // HTML and unknown tokens never become elements.
        default: return null
      }
    })
    return plain ? parts.join('') : parts
  }

  try {
    // A separate block prevents a status line from absorbing a real definition below it.
    return walk(marked.lexer(text, {gfm: true, breaks: true, tokenizer, extensions: {
      renderers: {}, childTokens: {},
      block: [function(src) {
        const raw = tokenizer.rules.block.def.exec(src)?.[0]
        if (!raw || tokenizer.def(src)) return
        return {type: 'status', raw, tokens: this.lexer.inline(raw.trim())}
      }]
    }}))
  } catch (error) {
    if (!(error instanceof RangeError)) throw error
    return plain ? text : h('pre', null, text)
  }
}

export function MessageBody({text}: {text: string}) {
  return h('div', {className: 'message-body'}, format(text, false))
}

export function preview(text: string, limit: number): string {
  if (!(limit >= 1)) return ''
  const line = String(format(text, true)).replace(/\s+/gu, ' ').trim()
  if (line.length <= limit) return line

  // Reserve room for the ellipsis without splitting an emoji or a redaction.
  let end = 0
  for (const {segment} of graphemes.segment(line)) {
    if (end + segment.length > limit - 1) break
    end += segment.length
  }
  const lastMask = line.lastIndexOf(mask, end)
  if (lastMask >= 0 && lastMask + mask.length > end) end = lastMask
  return line.slice(0, end).trimEnd() + '…'
}
