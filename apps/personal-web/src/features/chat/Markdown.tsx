import { createElement, Fragment, useState, type ReactNode } from 'react'
import { type MarkedToken, type Token, type Tokens } from 'marked'
import { FileCard, InlineImage, media } from './Files'
import { lexMarkdown } from './lexMarkdown'
import { MathFormula } from './Math'
import { fileRawUrl } from '../../hermes-client/rest'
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
const bareUrl = /\b(?:https?:\/\/|www\.)[^\s<>"{}|\\^`[\]]+/gi
const trailingPunct = /[.,;:!?)\]）】。，；：、》」”’]+$/

function splitTrailing(raw: string): [string, string] {
  const match = raw.match(trailingPunct)
  if (!match) return [raw, '']
  let url = raw.slice(0, -match[0].length)
  let tail = match[0]
  // Preserve balanced closing parenthesis in URLs like Wikipedia links.
  while (tail.startsWith(')') && (url.match(/\(/g)?.length ?? 0) > (url.match(/\)/g)?.length ?? 0)) {
    url += ')'
    tail = tail.slice(1)
  }
  return [url, tail]
}

function linkifyText(text: string): ReactNode {
  if (!text.includes('http://') && !text.includes('https://') && !text.includes('www.')) return text
  const parts: ReactNode[] = []
  let last = 0
  for (const match of text.matchAll(bareUrl)) {
    const start = match.index ?? 0
    if (start > last) parts.push(text.slice(last, start))
    const [clean, tail] = splitTrailing(match[0])
    const href = /^https?:\/\//i.test(clean) ? clean : 'https://' + clean
    if (clean && URL.canParse(href)) {
      parts.push(
        <a key={start} href={href} target="_blank" rel="noopener noreferrer">
          {clean}
        </a>
      )
      if (tail) parts.push(tail)
    } else {
      parts.push(match[0])
    }
    last = start + match[0].length
  }
  if (!parts.length) return text
  if (last < text.length) parts.push(text.slice(last))
  return parts
}

function files(text: string, profile: string, inLink?: boolean) {
  const renderPlain = (s: string) => (inLink ? s : linkifyText(s))
  if (!text.includes('MEDIA:')) return renderPlain(text)
  return text
    .split(cards)
    .map((part, i) => (i % 2 ? <FileCard inline key={i} profile={profile} token={part} /> : <Fragment key={i}>{renderPlain(part)}</Fragment>))
}

export interface RenderOptions {
  basePath?: string
  inLink?: boolean
}

function isSafeRelativeAsset(href: string) {
  const value = href.trim()
  return !!value && !/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(value)
}

// Only consume lexer tokens. HTML stays text and chat images never initiate remote requests.
export function renderTokens(tokens: Token[], profile: string, options?: RenderOptions): ReactNode {
  const children = (rows: Token[]) => renderTokens(rows, profile, options)
  return tokens.map((value, key) => {
    const token = value as MarkedToken | { type: 'mathBlock' | 'mathInline'; text: string }
    switch (token.type) {
      case 'mathBlock':
        return <MathFormula key={key} expr={token.text} display />
      case 'mathInline':
        return <MathFormula key={key} expr={token.text} />
      case 'def':
      case 'space':
        return null
      case 'text':
        return token.tokens ? children(token.tokens) : files(token.text, profile, options?.inLink)
      case 'escape':
      case 'html':
        return token.text
      case 'image': {
        if (options?.basePath && isSafeRelativeAsset(token.href)) {
          const src = fileRawUrl(profile, token.href, options.basePath, true)
          const full = fileRawUrl(profile, token.href, options.basePath, false)
          const name = token.href.split('/').pop() || '图片'
          return <InlineImage key={key} url={src} fullUrl={full} name={name} caption={token.text} lazy />
        }
        return token.text
      }
      case 'br':
      case 'hr':
        return createElement(token.type, { key })
      case 'paragraph':
        return <p key={key}>{children(token.tokens)}</p>
      case 'heading': {
        const id = 'headingIndex' in token ? `doc-heading-${token.headingIndex}` : undefined
        return createElement('h' + token.depth, { key, id }, children(token.tokens))
      }
      case 'strong':
      case 'del':
      case 'em':
      case 'blockquote':
        return createElement(token.type, { key }, children(token.tokens))
      case 'codespan':
        return <code key={key}>{token.text}</code>
      case 'code':
        return <CodeBlock key={key} token={token} />
      case 'link': {
        const [cleanHref, tail] = splitTrailing(token.href)
        const normalized = /^www\./i.test(cleanHref) ? 'https://' + cleanHref : cleanHref
        if (/^https?:\/\//i.test(normalized) && URL.canParse(normalized)) {
          const rawLabel = token.tokens.length === 1 && token.tokens[0].type === 'text' ? token.tokens[0].text : null
          const label = rawLabel && tail && rawLabel.endsWith(tail) ? rawLabel.slice(0, -tail.length) : null
          const linkChildren = (rows: Token[]) => renderTokens(rows, profile, { ...options, inLink: true })
          return (
            <Fragment key={key}>
              <a href={normalized} target="_blank" rel="noopener noreferrer">
                {label ?? linkChildren(token.tokens)}
              </a>
              {label ? tail : null}
            </Fragment>
          )
        }
        return token.text
      }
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

export function Markdown({ text, profile, basePath }: { text: string; profile: string; basePath?: string }) {
  // Keep the composer's numbered annotations verbatim so quoted passages retain their source formatting.
  if (text.startsWith(annotationHeading + '\n')) return <p>{files(text, profile)}</p>
  try {
    const tokens = lexMarkdown(text)
    if (
      !basePath &&
      tokens.length === 1 &&
      tokens[0].type === 'paragraph' &&
      tokens[0].tokens?.length === 1 &&
      tokens[0].tokens[0].type === 'text'
    )
      return files(tokens[0].tokens[0].text, profile)
    return renderTokens(tokens, profile, basePath ? { basePath } : undefined)
  } catch {
    // Excessive nesting in a single message must not take down the conversation.
    return files(text, profile)
  }
}
