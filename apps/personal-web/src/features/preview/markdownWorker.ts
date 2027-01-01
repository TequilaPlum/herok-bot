import { Lexer, type Token } from 'marked'

export interface ParsedChunk {
  tokens: Token[]
  headingStart: number
}

export interface WorkerResponse {
  id: number
  chunks: ParsedChunk[]
}

const MAX_BLOCKS_PER_CHUNK = 10

export function lexToChunks(text: string): ParsedChunk[] {
  const tokens = Lexer.lex(text, { gfm: true, breaks: true })
  const chunks: ParsedChunk[] = []
  let buffer: Token[] = []
  let headingCount = 0
  let chunkHeadingStart = 0

  for (const token of tokens) {
    if (token.type === 'space') continue
    if (token.type === 'heading' && buffer.length > 0) {
      chunks.push({ tokens: buffer, headingStart: chunkHeadingStart })
      buffer = []
      chunkHeadingStart = headingCount
    }
    if (token.type === 'heading' && token.depth <= 4) headingCount++
    buffer.push(token)
    if (buffer.length >= MAX_BLOCKS_PER_CHUNK) {
      chunks.push({ tokens: buffer, headingStart: chunkHeadingStart })
      buffer = []
      chunkHeadingStart = headingCount
    }
  }
  if (buffer.length > 0) {
    chunks.push({ tokens: buffer, headingStart: chunkHeadingStart })
  }
  return chunks
}

if (typeof self !== 'undefined' && 'postMessage' in self && typeof window === 'undefined') {
  self.onmessage = (event: MessageEvent<{ id: number; text: string }>) => {
    const { id, text } = event.data
    const chunks = lexToChunks(text)
    self.postMessage({ id, chunks } satisfies WorkerResponse)
  }
}
