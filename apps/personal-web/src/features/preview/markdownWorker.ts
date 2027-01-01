import { walkTokens, type MarkedToken, type Token } from 'marked'
import { lexMarkdown } from '../chat/lexMarkdown'

export interface ParsedDocument {
  chunks: Token[][]
  toc: { depth: number; text: string; index: number }[]
}

export interface WorkerResponse extends ParsedDocument {
  id: number
}

const MAX_BLOCKS_PER_CHUNK = 10

function headingText(tokens: Token[]): string {
  return tokens.map((token): string => {
    if (token.type === 'br') return ' '
    if ('tokens' in token && token.tokens) return headingText(token.tokens)
    return 'text' in token ? token.text : ''
  }).join('')
}

export function lexToChunks(text: string): ParsedDocument {
  const tokens = lexMarkdown(text)
  const chunks: Token[][] = []
  const toc: ParsedDocument['toc'] = []
  for (const token of tokens) {
    if (token.type === 'space') continue
    const last = chunks.at(-1)
    if (!last || last.length >= MAX_BLOCKS_PER_CHUNK || token.type === 'heading') chunks.push([token])
    else last.push(token)
  }

  // Assign the anchor on the token itself, including headings nested in lists and quotes.
  for (const chunk of chunks) {
    walkTokens(chunk, (value) => {
      const token = value as MarkedToken
      if (token.type !== 'heading') return
      const index = toc.length
      Object.assign(token, { headingIndex: index })
      toc.push({ depth: token.depth, text: headingText(token.tokens).trim() || '无标题', index })
    })
  }
  return { chunks, toc }
}

if (typeof self !== 'undefined' && 'postMessage' in self && typeof window === 'undefined') {
  self.onmessage = (event: MessageEvent<{ id: number; text: string }>) => {
    const { id, text } = event.data
    self.postMessage({ id, ...lexToChunks(text) } satisfies WorkerResponse)
  }
}
