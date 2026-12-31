import { createElement, useState, type ReactNode } from 'react'
import { Lexer, type MarkedToken, type Token, type Tokens } from 'marked'
import { FileCard, media } from './Files'
import { annotationHeading } from '../../state/composer'

function CodeBlock({ token }: { token: Tokens.Code }) {
  const [status, setStatus] = useState('复制')
  async function copy() {
    try {
      await navigator.clipboard.writeText(token.text)
      setStatus('已复制')
    } catch {
      setStatus('请手动复制')
    }
  }
  return (
    <div className="code-block">
      <div className="code-actions">
        <span>{token.lang?.split(/\s+/)[0]}</span>
        <button onClick={() => void copy()} onBlur={() => setStatus('复制')}>
          {status}
        </button>
      </div>
      <pre>
        <code>{token.text}</code>
      </pre>
    </div>
  )
}

const cards = new RegExp('(' + media.source + ')', 'g')
function files(text: string, profile: string) {
  if (!text.includes('MEDIA:')) return text
  return text.split(cards).map((part, i) => (i % 2 ? <FileCard inline key={i} profile={profile} token={part} /> : part))
}

// Only consume lexer tokens. HTML stays text and images never initiate remote requests.
function render(tokens: Token[], profile: string): ReactNode {
  const children = (rows: Token[]) => render(rows, profile)
  return tokens.map((value, key) => {
    const token = value as MarkedToken
    switch (token.type) {
      case 'def':
      case 'space':
        return null
      case 'text':
        return token.tokens ? children(token.tokens) : files(token.text, profile)
      case 'escape':
      case 'html':
      case 'image':
        return token.text
      case 'br':
      case 'hr':
        return createElement(token.type, { key })
      case 'paragraph':
        return <p key={key}>{children(token.tokens)}</p>
      case 'heading':
        return createElement('h' + token.depth, { key }, children(token.tokens))
      case 'strong':
      case 'del':
      case 'em':
      case 'blockquote':
        return createElement(token.type, { key }, children(token.tokens))
      case 'codespan':
        return <code key={key}>{token.text}</code>
      case 'code':
        return <CodeBlock key={key} token={token} />
      case 'link':
        return /^https?:\/\//i.test(token.href) && URL.canParse(token.href) ? (
          <a key={key} href={token.href} target="_blank" rel="noopener noreferrer">
            {children(token.tokens)}
          </a>
        ) : (
          token.text
        )
      case 'list':
        return token.ordered ? (
          <ol key={key} start={token.start || 1}>
            {children(token.items)}
          </ol>
        ) : (
          <ul key={key}>{children(token.items)}</ul>
        )
      case 'list_item':
        return <li key={key}>{children(token.tokens)}</li>
      case 'checkbox':
        return token.checked ? '☑ ' : '☐ '
      case 'table': {
        const cells = (row: Tokens.TableCell[]) =>
          row.map((cell, i) =>
            createElement(
              cell.header ? 'th' : 'td',
              { key: i, style: { textAlign: cell.align ?? 'left' } },
              children(cell.tokens)
            )
          )
        return (
          <div className="table-scroll" key={key}>
            <table>
              <thead>
                <tr>{cells(token.header)}</tr>
              </thead>
              <tbody>
                {token.rows.map((row, i) => (
                  <tr key={i}>{cells(row)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      }
    }
  })
}

export function Markdown({ text, profile }: { text: string; profile: string }) {
  // Keep the composer's numbered annotations verbatim so quoted passages retain their source formatting.
  if (text.startsWith(annotationHeading + '\n')) return <p>{files(text, profile)}</p>
  try {
    const tokens = Lexer.lex(text, { gfm: true, breaks: true })
    if (
      tokens.length === 1 &&
      tokens[0].type === 'paragraph' &&
      tokens[0].tokens?.length === 1 &&
      tokens[0].tokens[0].type === 'text'
    )
      return files(tokens[0].tokens[0].text, profile)
    return render(tokens, profile)
  } catch {
    // Excessive nesting in a single message must not take down the conversation.
    return files(text, profile)
  }
}
